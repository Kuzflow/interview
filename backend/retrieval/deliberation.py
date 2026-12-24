import math
from collections import defaultdict

from .evidence import valid_references
from .lexical import dense_text
from .planning import chat_record, chat_text, clean_line


_VIEWS = (
    "研究对象与直接结论",
    "方法、条件与对照组",
    "数据、单位和统计口径",
    "适用边界与相反证据",
    "不同章节之间的因果关系",
    "术语定义与关联概念",
    "原问题中的未决条件",
)


def _view(plan, index, votes):
    checks = plan["checklist"]
    counts = [0] * len(checks)
    for ballot in votes:
        if ballot["support"] & ballot["confirmed"]:
            counts[ballot["check"]] += 1
    check = index % len(checks)
    for offset in range(len(checks)):
        candidate = (index + offset) % len(checks)
        if counts[candidate] < counts[check]:
            check = candidate
    return {
        "index": index,
        "check": check,
        "topic": _VIEWS[index % len(_VIEWS)],
        "condition": clean_line(checks[check]["要求"], 100),
        "part": clean_line(plan["parts"][index % len(plan["parts"])], 120),
    }


def _probe(view, question, ai, run):
    payload = {
        "原问题": clean_line(question, 280),
        "视角": view["topic"],
        "子问题": view["part"],
        "核对项": view["condition"],
    }
    phrase = chat_text(ai, run, "query_probe", payload, 88)
    phrase = clean_line(phrase, 100)
    if not dense_text(phrase):
        phrase = view["part"] or view["condition"] or clean_line(question, 140)
    return phrase


def _layer_distances(rows, allowed):
    samples = defaultdict(list)
    for row in rows:
        if row["chunk_id"] not in allowed:
            continue
        distance = row.get("distance")
        if not isinstance(distance, (int, float)) or not math.isfinite(distance):
            continue
        samples[row["chunk_id"]].append(float(distance))
    if not samples:
        return {}
    distances = {}
    for key, group in samples.items():
        group.sort()
        first = group[0]
        average = sum(group[:3]) / len(group[:3])
        distances[key] = 0.72 * first + 0.28 * average
    ranking = sorted(distances, key=distances.get)
    values = {}
    for index, key in enumerate(ranking):
        cosine = max(0, min(1, 1.0 - distances[key] / 2))
        position = 4.0 / (4 + index)
        values[key] = 0.64 * cosine + 0.36 * position
    return values


def _neighbors(selected, ranking, candidates):
    nodes = {}
    for row in selected:
        nodes[row["id"]] = row
    for key in list(ranking)[:6]:
        if key not in nodes:
            nodes[key] = candidates[key]
    positions = {}
    for key, row in candidates.items():
        positions[(row["document_id"], row["chunk_index"])] = key
    for leader in list(ranking)[:3]:
        row = candidates[leader]
        for delta in (-1, 1):
            key = positions.get((row["document_id"], row["chunk_index"] + delta))
            if key is not None and key not in nodes:
                nodes[key] = candidates[key]
    return nodes


def _edge(first, second):
    weight = 0.0
    if first["document_id"] == second["document_id"]:
        gap = abs(first["chunk_index"] - second["chunk_index"])
        if gap == 1:
            weight += 0.48
        elif gap <= 3:
            weight += 0.12
    a = set(first["language"]["matched"])
    b = set(second["language"]["matched"])
    if a | b:
        weight += 0.28 * len(a & b) / len(a | b)
    if b - a and a & b:
        weight += 0.09
    for part in ("part1", "part2"):
        primary = first["values"].get(part, 0)
        secondary = second["values"].get(part, 0)
        weight += 0.09 * min(primary, secondary)
    if first["fingerprint"] == second["fingerprint"]:
        weight *= 0.2
    return max(0.0, weight)


def _propagate(nodes, ranking, view):
    edges = {}
    seeds = {}
    for key, row in nodes.items():
        outgoing = {}
        for target, neighbor in nodes.items():
            if target == key:
                continue
            amount = _edge(row, neighbor)
            if amount > 0:
                outgoing[target] = amount
        total = sum(outgoing.values())
        if total > 0:
            for target in outgoing:
                outgoing[target] /= total
        edges[key] = outgoing
        term_hits = 0
        for term in row["language"]["matched"]:
            if term in view["condition"]:
                term_hits += 1
        seeds[key] = 0.62 * ranking.get(key, 0) + 0.30 * row["relevance"]
        seeds[key] += min(term_hits, 2) * 0.04 + 0.001
    total = sum(seeds.values())
    for key in seeds:
        seeds[key] /= total

    scores = dict(seeds)
    for _ in range(14):
        residual = sum(scores[key] for key in edges if not edges[key])
        distribution = {}
        for key in seeds:
            distribution[key] = (0.31 + 0.69 * residual) * seeds[key]
        for start in edges:
            for target, fraction in edges[start].items():
                distribution[target] += 0.69 * scores[start] * fraction
        change = sum(abs(distribution[key] - scores[key]) for key in scores)
        scores = distribution
        if change < 1e-7:
            break
    scale = max(scores.values())
    return {key: value / scale for key, value in scores.items()}


def _nominees(selected, ranking, graph, view):
    nominees = [selected[view["index"] % len(selected)]["id"]]
    ordered = sorted(graph, key=graph.get, reverse=True)
    for key in list(ranking)[:1] + ordered:
        if key not in nominees:
            nominees.append(key)
        if len(nominees) == 4:
            break
    return nominees


def _window(part, row, phrase):
    content = part["content"]
    if len(content) <= 220:
        return content
    offsets = []
    for word in row["language"]["matched"]:
        if word and word in phrase:
            start = content.find(word)
            if start >= 0:
                offsets.append(start)
    if offsets:
        center = offsets[len(offsets) // 2]
    else:
        sentence = row["language"]["sentence"]["text"]
        center = max(0, content.find(sentence))
    left = max(0, min(len(content) - 220, center - 85))
    return content[left:left + 220]


def _materials(nominees, nodes, phrase, repo):
    excerpts = []
    numbers = {}
    for key in nominees:
        row = nodes[key]
        part = repo.get_chunk(key)
        if not part or part["id"] != key or not part["content"].strip():
            continue
        if part["document_id"] != row["document_id"] or part["chunk_index"] != row["chunk_index"]:
            continue
        number = len(excerpts) + 1
        numbers[number] = key
        excerpts.append({
            "编号": number,
            "文件": clean_line(part["filename"], 48),
            "段": part["chunk_index"],
            "原文": _window(part, row, phrase),
        })
    return excerpts, numbers


def _ballot(question, view, excerpts, numbers, ai, run):
    proposal = chat_record(
        ai, run, "query_support_vote",
        {
            "原问题": clean_line(question, 280),
            "核对项": view["condition"],
            "视角": view["topic"],
            "候选": excerpts,
        },
        96,
    )
    direct = valid_references(proposal.get("支持"), numbers)
    related = valid_references(proposal.get("补充"), numbers)
    audit = chat_record(
        ai, run, "query_counter_vote",
        {
            "原问题": clean_line(question, 280),
            "核对项": view["condition"],
            "初选": direct,
            "补充": related,
            "候选": list(reversed(excerpts)),
        },
        96,
    )
    retained = valid_references(audit.get("保留"), numbers)
    contrasting = valid_references(audit.get("对照"), numbers)
    return {
        "check": view["check"],
        "support": {numbers[n] for n in direct},
        "related": {numbers[n] for n in related if n not in direct},
        "confirmed": {numbers[n] for n in retained},
        "counter": {numbers[n] for n in contrasting},
        "present": set(numbers.values()),
    }


def _lower_bound(wins, opportunities):
    if not opportunities:
        return 0.0
    z = 1.645
    probability = wins / opportunities
    adjustment = z * z / opportunities
    mean = probability + adjustment / 2
    variance = probability * (1 - probability) / opportunities
    radius = z * math.sqrt(variance + adjustment / (4 * opportunities))
    return max(0.0, (mean - radius) / (1.0 + adjustment))


def _confidence(key, votes):
    appearances = 0
    agreements = 0
    contribution = 0.0
    supporting = set()
    for vote in votes:
        if key not in vote["present"]:
            continue
        appearances += 1
        if key in vote["support"] and key in vote["confirmed"]:
            agreements += 1
            supporting.add(vote["check"])
        elif key in vote["related"] and key in vote["confirmed"]:
            supporting.add(vote["check"])
        if key in vote["support"]:
            contribution += 0.35
        elif key in vote["related"]:
            contribution += 0.24
        if key in vote["confirmed"]:
            contribution += 0.33
        if key in vote["counter"]:
            contribution += 0.15
        contribution += 0.17 * vote["graph"][key]
    evidence = contribution / max(1, appearances)
    stability = _lower_bound(agreements, appearances)
    return 0.72 * evidence + 0.28 * stability, supporting, agreements


def _reconcile(selected, candidates, votes):
    current = {item["id"]: item for item in selected}
    pool = set(current)
    for vote in votes:
        pool.update(vote["confirmed"])
    nominated = []
    covered = set()
    voted = []
    for key in sorted(pool):
        strength, checks, confirmed = _confidence(key, votes)
        if key not in current and confirmed < 2:
            continue
        source = current.get(key, candidates[key])
        row = dict(source)
        row["relevance"] = 0.80 * source["relevance"] + 0.20 * strength
        if key in current:
            covered.update(checks)
            nominated.append(row)
        else:
            voted.append((row, checks))

    nominated.sort(key=lambda row: row["relevance"], reverse=True)
    voted.sort(key=lambda item: item[0]["relevance"], reverse=True)
    for row, checks in voted:
        if len(nominated) < 4 or not checks - covered:
            continue
        if any(original["fingerprint"] == row["fingerprint"] for original in nominated):
            continue
        if row["relevance"] + 0.05 >= nominated[-1]["relevance"]:
            nominated[-1] = row
            break
    nominated.sort(key=lambda row: row["relevance"], reverse=True)
    return nominated


def examine_views(selected, ordered, plan, ai, repo, run, progress, rounds):
    if not selected or rounds <= 0:
        return selected
    candidates = {item["id"]: item for item in ordered}
    votes = []
    for index in range(rounds):
        try:
            view = _view(plan, index, votes)
            phrase = _probe(view, plan["original"], ai, run)
            vector = ai.embed(phrase)
            rows = repo.rank_vectors(vector)
            ranking = _layer_distances(rows, candidates)
            nodes = _neighbors(selected, ranking, candidates)
            graph = _propagate(nodes, ranking, view)
            proposals = _nominees(selected, ranking, graph, view)
            excerpts, numbers = _materials(proposals, nodes, phrase, repo)
            if not numbers:
                run.warn(f"分项 {index + 1} 未取得原文")
                continue
            response = _ballot(plan["original"], view, excerpts, numbers, ai, run)
            response["graph"] = graph
            run.tool(
                "分项检索与原文核对",
                f"轮次={index + 1}，关联节点={len(nodes)}，原文={len(numbers)}",
                f"推荐={len(response['support'])}，确认={len(response['confirmed'])}",
            )
            if response["confirmed"] or response["counter"] or response["support"]:
                votes.append(response)
        except Exception as exc:
            run.warn(f"分项 {index + 1} 未完成，{type(exc).__name__}")
        finally:
            progress(62 + int(4 * (index + 1) / rounds))
    if not votes:
        return selected
    return _reconcile(selected, candidates, votes)
