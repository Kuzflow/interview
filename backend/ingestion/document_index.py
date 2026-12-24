import math
import re

from .catalog import ask, remove_bullet


CALLS_PER_ROUND = 4
PERSPECTIVES = ("主题与对象", "结论和适用条件", "名称和编号", "方法和过程", "数值与限制")


def relative_position(number):
    if number == 0:
        return 0.0
    if number == 1:
        return 1.0
    level = 1
    slot = number - 2
    width = 1
    while slot >= width:
        slot -= width
        level += 1
        width *= 2
    return (2 * slot + 1) / (2 ** level)


def observe(text, number):
    sizes = (440, 380, 540, 320, 480)
    width = min(len(text), sizes[number % len(sizes)])
    start = round((len(text) - width) * relative_position(number))
    return {
        "start": start,
        "end": start + width,
        "excerpt": text[start:start + width],
        "perspective": PERSPECTIVES[number % len(PERSPECTIVES)],
    }


def ballot_words(reply, excerpt):
    selected = []
    for line in reply.splitlines():
        candidate = remove_bullet(line)
        if not candidate:
            continue
        if candidate in excerpt:
            entries = [candidate]
        else:
            entries = re.split(r"[、，,;；|]", candidate)
        for entry in entries:
            value = remove_bullet(entry)
            if not value or len(value) > 32:
                continue
            if value not in excerpt or value in selected:
                continue
            if not any(ch.isalnum() for ch in value):
                continue
            selected.append(value)
            if len(selected) == 3:
                return selected
    return selected


def collect_ballot(ai, run, tick, role, context, view):
    payload = context[:400] + "\n摘录\n" + view["excerpt"]
    answer = ask(ai, run, role, payload, 96, "")
    tick()
    return ballot_words(answer, view["excerpt"])


def deduplicate(ballots):
    terms = []
    for group in ballots:
        for word in group:
            if word not in terms:
                terms.append(word)
    return terms


def review_window(catalog, view, ai, run, tick):
    headings = [title[:42] for title in catalog["topics"][:3]]
    descriptor = "观察角度\n" + view["perspective"] + "\n目录\n" + "\n".join(headings)
    themes = collect_ballot(ai, run, tick, "document_subject", descriptor, view)
    available = []
    for term in catalog["terms"][:18]:
        if term in view["excerpt"] and len(term) <= 32:
            available.append(term)
    descriptor = "已有名称\n" + "\n".join(available[:5])
    entities = collect_ballot(ai, run, tick, "document_entities", descriptor, view)
    descriptor = "主题和实体\n" + "\n".join(deduplicate([themes, entities]))
    reverse = collect_ballot(ai, run, tick, "document_reverse", descriptor, view)
    candidates = deduplicate([themes, entities, reverse])
    if not candidates:
        candidates = available[:3]
    descriptor = "候选\n" + "\n".join(candidates)
    review = collect_ballot(ai, run, tick, "document_verify", descriptor, view)
    verified = [word for word in review if word in candidates]
    return {
        "theme": themes,
        "entity": entities,
        "reverse": reverse,
        "verified": verified,
        "candidates": candidates,
    }


def reverse_catalog(text, view, ballots, number):
    entries = []
    for word in ballots["candidates"]:
        offset = view["excerpt"].rfind(word)
        if offset < 0:
            continue
        start = view["start"] + offset
        end = start + len(word)
        if start < view["start"] or end > view["end"]:
            continue
        if text[start:end] != word:
            continue
        positions = {}
        for field in ("theme", "entity", "reverse", "verified"):
            if word in ballots[field]:
                positions[field] = ballots[field].index(word) + 1
        entry = {}
        entry["term"] = word
        entry["start"] = start
        entry["end"] = end
        entry["round"] = number
        entry["positions"] = positions
        entries.append(entry)
    return entries


def combine_votes(entries):
    nodes = {}
    for entry in entries:
        word = entry["term"]
        if word not in nodes:
            nodes[word] = {
                "term": word,
                "hits": [],
                "rounds": set(),
                "votes": 0,
                "verified": 0,
                "weight": 0.0,
            }
        node = nodes[word]
        node["hits"].append(entry)
        node["rounds"].add(entry["round"])
        for name, rank in entry["positions"].items():
            node["votes"] += 1
            if name == "verified":
                node["verified"] += 1
                node["weight"] += 2.0 / rank
            elif name == "theme":
                node["weight"] += 1.3 / rank
            else:
                node["weight"] += 1.0 / rank
    for node in nodes.values():
        node["weight"] += 0.5 * len(node["rounds"])
    ordered = sorted(nodes.values(), key=lambda item: -item["weight"])
    return ordered[:36]


def adjacent_pairs(word):
    value = word.casefold()
    if len(value) <= 1:
        return {value}
    pairs = set()
    for i in range(len(value) - 1):
        pairs.add(value[i:i + 2])
    return pairs


def connection(left, right):
    first = adjacent_pairs(left["term"])
    second = adjacent_pairs(right["term"])
    lexical = len(first & second) / max(1, len(first | second))
    shared = len(left["rounds"] & right["rounds"])
    union = len(left["rounds"] | right["rounds"])
    together = shared / max(1, union)
    smallest = math.inf
    for a in left["hits"]:
        for b in right["hits"]:
            smallest = min(smallest, abs(a["start"] - b["start"]))
    locality = 0
    for radius in (24, 120, 480):
        if smallest <= radius:
            locality += 1 / 3
    return lexical * 0.35 + together * 0.35 + locality * 0.30


def build_graph(nodes):
    links = []
    for i, left in enumerate(nodes):
        row = []
        for j, right in enumerate(nodes):
            if i == j:
                row.append(1.0)
            else:
                row.append(connection(left, right))
        links.append(row)
    return links


def propagate(nodes, links):
    weights = [node["weight"] for node in nodes]
    base = [value / sum(weights) for value in weights]
    scores = list(base)
    for _ in range(6):
        incoming = [0.0] * len(nodes)
        for i, row in enumerate(links):
            for j, value in enumerate(row):
                incoming[j] += scores[i] * value / sum(row)
        scores = []
        for j, original in enumerate(base):
            scores.append(0.32 * original + 0.68 * incoming[j])
    return scores


def normalized(vector):
    length = math.sqrt(sum(value * value for value in vector))
    if length < 1e-10:
        return [0.0] * len(vector)
    return [value / length for value in vector]


def topic_direction(links):
    degrees = [math.sqrt(sum(row)) for row in links]
    principal = normalized(degrees)
    matrix = []
    for i, row in enumerate(links):
        matrix.append([value / (degrees[i] * degrees[j]) for j, value in enumerate(row)])
    direction = [i - (len(links) - 1) / 2 for i in range(len(links))]
    for _ in range(8):
        next_values = []
        for i, row in enumerate(matrix):
            signal = sum(value * direction[j] for j, value in enumerate(row))
            next_values.append((signal + direction[i]) / 2)
        component = sum(x * y for x, y in zip(next_values, principal))
        residual = [x - component * y for x, y in zip(next_values, principal)]
        direction = normalized(residual)
    return direction


def resolve_anchor(node, chunks):
    secondary = None
    for hit in node["hits"]:
        for chunk in chunks:
            span = chunk["metadata"]["offsets"]
            if hit["start"] < span["start"] or hit["end"] > span["end"]:
                continue
            start = hit["start"] - span["start"]
            end = hit["end"] - span["start"]
            if chunk["content"][start:end] != node["term"]:
                continue
            match = {"start": hit["start"], "chunk_index": chunk["index"]}
            if hit["start"] >= span["core_start"]:
                return match
            secondary = match
    return secondary


def representatives(nodes, scores, direction, chunks):
    ranking = sorted(range(len(nodes)), key=lambda i: -scores[i])
    groups = {}
    for index in ranking:
        group = 1 if direction[index] >= 0 else 2
        groups.setdefault(group, []).append(index)
    preferred = [members[0] for members in groups.values()]
    for index in ranking:
        if index not in preferred:
            preferred.append(index)

    result = []
    for index in preferred:
        node = nodes[index]
        reference = resolve_anchor(node, chunks)
        if reference is None:
            continue
        reference["term"] = node["term"]
        reference["group"] = 1 if direction[index] >= 0 else 2
        reference["score"] = round(scores[index], 5)
        reference["votes"] = node["votes"]
        reference["verified"] = node["verified"]
        result.append(reference)
        if len(result) == 5:
            break
    return result


def build_document_index(source, catalog, chunks, rounds, ai, run, tick):
    entries = []
    for number in range(rounds):
        view = observe(source["text"], number)
        ballots = review_window(catalog, view, ai, run, tick)
        checked = reverse_catalog(source["text"], view, ballots, number)
        entries.extend(checked)
        run.tool("复核编目意见", f"第 {number + 1} 轮", f"{len(checked)} 个原词")
    nodes = combine_votes(entries)
    if not nodes:
        return []
    links = build_graph(nodes)
    scores = propagate(nodes, links)
    direction = topic_direction(links)
    result = representatives(nodes, scores, direction, chunks)
    run.tool("归并文档主题", f"{len(nodes)} 个候选", f"{len(result)} 条目录索引")
    return result
