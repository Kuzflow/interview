import re
from itertools import combinations

from .lexical import dense_text
from .planning import comparison_key


def _records(locator, name):
    rows = locator.get(name)
    if not isinstance(rows, list):
        return []
    return [row for row in rows if isinstance(row, dict)]


def _catalog(locator):
    cards = []
    for record in _records(locator, "catalog"):
        path = record.get("path")
        levels = []
        if isinstance(path, list):
            for part in path:
                if isinstance(part, str) and part.strip():
                    levels.append(dense_text(part))
        heading = record.get("heading")
        if isinstance(heading, str):
            heading = dense_text(heading)
            if heading and heading not in levels:
                levels.append(heading)
        section = record.get("section")
        if type(section) is not int:
            section = None
        if levels or section is not None:
            cards.append({"section": section, "levels": levels})
    return cards


def _locate(content, locator):
    verified = []
    for category in ("terms", "numbers", "units", "dates"):
        for row in _records(locator, category):
            word = row.get("text")
            left = row.get("local_start")
            right = row.get("local_end")
            if not isinstance(word, str) or not word.strip():
                continue
            if type(left) is not int or type(right) is not int:
                continue
            if not 0 <= left < right <= len(content):
                continue
            if content[left:right] != word:
                continue
            verified.append({
                "category": category,
                "text": word,
                "start": left,
                "end": right,
                "section": row.get("section"),
                "overlap": row.get("overlap") is True,
            })
    return verified


def _question_words(plan):
    result = {}
    for item in plan["terms"]:
        word = dense_text(item)
        if word:
            result[word] = 1
    for item in plan["important"] + plan["names"]:
        word = dense_text(item)
        if word:
            result[word] = 2
    return result


def _match_words(words, content, anchors):
    normal = dense_text(content)
    found = set()
    positions = set()
    fresh = set()
    for word in words:
        if word in normal:
            found.add(word)
    for anchor in anchors:
        if anchor["category"] != "terms":
            continue
        key = dense_text(anchor["text"])
        for word in found:
            if word and (word == key or len(word) >= 2 and word in key):
                positions.add(word)
                if not anchor["overlap"]:
                    fresh.add(word)
    total = sum(words.values())
    weight = sum(words[word] for word in found)
    coverage = weight / max(1, total)
    if positions:
        originality = len(fresh) / len(positions)
    else:
        originality = None
    return found, coverage, originality


def _heading_score(cards, query, words, anchors):
    strongest = 0.0
    for card in cards:
        path = card["levels"]
        title_value = 0.0
        for i, part in enumerate(path, 1):
            if not part:
                continue
            collected = 0
            for key in words:
                if key in part:
                    collected += words[key]
            share = collected / max(1, sum(words.values()))
            if len(part) >= 2 and part in query:
                share = max(share, 1.0)
            depth = i / len(path)
            title_value = max(title_value, share * (0.65 + depth * 0.35))
        confirmed = False
        if card["section"] is not None:
            for anchor in anchors:
                if anchor["section"] != card["section"]:
                    continue
                if dense_text(anchor["text"]) in words:
                    confirmed = True
                    break
        if confirmed:
            title_value = min(1.0, title_value * 1.15)
        strongest = max(strongest, title_value)
    return strongest


def _numerals(text):
    expression = r"(?<!\d)[+-]?\d+(?:[./:-]\d+)*(?:%|年|月|日|万|元|天|次|件|个|小时)?"
    return re.findall(expression, comparison_key(text))


def _number_value(value):
    return re.sub(r"(?:%|年|月|日|万|元|天|次|件|个|小时)$", "", value)


def _number_support(text, anchors, words, plan):
    targets = _numerals(plan["question"])
    present = _numerals(text)
    hits = set()
    for token in targets:
        if token in present:
            hits.add(token)
        elif _number_value(token) == token:
            for value in present:
                if token == _number_value(value):
                    hits.add(token)
                    break
    if targets:
        return len(hits) / len(set(targets)), hits

    if plan["type"] not in ("数量", "时间"):
        return None, hits
    values = []
    for row in anchors:
        if row["category"] in ("numbers", "dates", "units"):
            values.append(row)
    if not values:
        for match in re.finditer(r"\d+(?:\.\d+)?(?:%|年|月|日|元|天|次|个|小时)?", text):
            values.append({
                "start": match.start(),
                "end": match.end(),
                "text": match.group(),
                "category": "numbers",
                "overlap": False,
            })

    best = 0.0
    for row in values:
        value = row["text"]
        if not _numerals(value):
            continue
        left = max(0, row["start"] - 40)
        right = min(len(text), row["end"] + 40)
        window = dense_text(text[left:right])
        near = any(key in window for key in words)
        time = row["category"] == "dates" or re.search(r"[年月日时分]|[0-9][/-][0-9]", value)
        score = 0.25
        if near:
            score += 0.35
        if plan["type"] == "时间" and time:
            score += 0.30
        elif plan["type"] == "数量" and not time:
            score += 0.25
        if not row["overlap"]:
            score += 0.10
        hits.add(comparison_key(value))
        best = max(best, score)
    return best, hits


def _shingles(text):
    normal = dense_text(text)
    if not normal:
        return set()
    if len(normal) <= 4:
        return {normal}
    spans = set()
    for i in range(len(normal) - 3):
        spans.add(normal[i:i + 4])
    return spans


def _profile(row, position, plan, repo):
    part = repo.get_chunk(row["id"])
    if not part or part["document_id"] != row["document_id"]:
        return None
    if part["chunk_index"] != row["chunk_index"] or not part["content"].strip():
        return None
    metadata = part.get("metadata")
    locator = metadata.get("locator") if isinstance(metadata, dict) else None
    if not isinstance(locator, dict):
        locator = {}
    content = part["content"]
    anchors = _locate(content, locator)
    cards = _catalog(locator)
    words = _question_words(plan)
    found, coverage, originality = _match_words(words, content, anchors)
    numeric, values = _number_support(content, anchors, words, plan)
    heading = _heading_score(cards, dense_text(plan["question"]), words, anchors)
    return {
        "id": row["id"],
        "document_id": row["document_id"],
        "chunk_index": row["chunk_index"],
        "order": position,
        "row": row,
        "cards": cards,
        "words": found,
        "word_score": coverage,
        "originality": originality,
        "numbers": values,
        "numeric": numeric,
        "heading": heading,
        "spans": _shingles(content),
        "semantic": row["semantic"]["total"],
        "language": row["language"]["total"],
        "base": row["relevance"],
        "continuity": 0.0,
        "agreement": 0.0,
    }


def _common_path(left, right):
    if left["document_id"] != right["document_id"]:
        return 0.0
    best = 0.0
    for first in left["cards"]:
        for second in right["cards"]:
            if first["section"] is not None and first["section"] == second["section"]:
                return 1.0
            common = 0
            for a, b in zip(first["levels"], second["levels"]):
                if a != b:
                    break
                common += 1
            depth = max(1, len(first["levels"]), len(second["levels"]))
            best = max(best, common / depth)
    return best


def _record_links(profiles):
    linked = 0
    similarities = {}
    for left, right in combinations(profiles, 2):
        first = left["spans"]
        second = right["spans"]
        overlap = len(first & second) / max(1, min(len(first), len(second)))
        similarities[left["id"], right["id"]] = overlap
        similarities[right["id"], left["id"]] = overlap
        same_file = left["document_id"] == right["document_id"]
        adjacent = same_file and abs(left["chunk_index"] - right["chunk_index"]) == 1
        common = _common_path(left, right)
        shared = left["words"] & right["words"]
        same_numbers = left["numbers"] & right["numbers"]
        if adjacent:
            linked += 1
        for current, other in ((left, right), (right, left)):
            if adjacent and current["words"]:
                extension = other["words"] - current["words"]
                support = other["base"] * (0.3 + common * 0.35)
                if extension:
                    support += 0.25
                if same_numbers:
                    support += 0.1
                current["continuity"] = max(current["continuity"], support)
            if shared and overlap < 0.75:
                agreement = len(shared) / max(1, len(current["words"] | other["words"]))
                if same_numbers:
                    agreement = min(1.0, agreement + 0.20)
                current["agreement"] = max(current["agreement"], agreement * (1 - overlap))
    return similarities, linked


def _coverage_after_selection(row, chosen, similarities):
    covered_words = set()
    covered_numbers = set()
    overlap = 0.0
    for previous in chosen:
        covered_words.update(previous["words"])
        covered_numbers.update(previous["numbers"])
        shared = similarities[row["id"], previous["id"]]
        overlap = max(shared, overlap)
    extra_words = row["words"] - covered_words
    extra_numbers = row["numbers"] - covered_numbers
    addition = len(extra_words) / max(1, len(row["words"]))
    if row["numbers"]:
        addition = addition * 0.75 + 0.25 * len(extra_numbers) / len(row["numbers"])
    return addition, 1.0 - overlap


def _vote(left, right, chosen, similarities):
    factors = [
        ("base", 4, 0.015),
        ("semantic", 3, 0.02),
        ("language", 2, 0.03),
        ("word_score", 3, 0.05),
        ("numeric", 5, 0.10),
        ("heading", 2, 0.10),
        ("continuity", 1, 0.10),
        ("agreement", 1, 0.10),
        ("originality", 1, 0.15),
    ]
    first = 0
    second = 0
    for field, votes, threshold in factors:
        a = left[field]
        b = right[field]
        if a is None or b is None:
            continue
        if a - b > threshold:
            first += votes
        elif b - a > threshold:
            second += votes
    if chosen:
        additional_left, novel_left = _coverage_after_selection(left, chosen, similarities)
        additional_right, novel_right = _coverage_after_selection(right, chosen, similarities)
        if additional_left - additional_right > 0.15:
            first += 3
        elif additional_right - additional_left > 0.15:
            second += 3
        if novel_left - novel_right > 0.20:
            first += 4
        elif novel_right - novel_left > 0.20:
            second += 4
    return first, second


def _round(pending, chosen, similarities):
    ballots = {}
    for row in pending:
        ballots[row["id"]] = {"wins": 0, "net": 0}
    comparisons = 0
    for first, second in combinations(pending, 2):
        a, b = _vote(first, second, chosen, similarities)
        comparisons += 1
        ballots[first["id"]]["net"] += a - b
        ballots[second["id"]]["net"] += b - a
        if a > b:
            ballots[first["id"]]["wins"] += 2
        elif b > a:
            ballots[second["id"]]["wins"] += 2
        else:
            ballots[first["id"]]["wins"] += 1
            ballots[second["id"]]["wins"] += 1
    winner = pending[0]
    for challenger in pending[1:]:
        current = ballots[winner["id"]]
        next_ballot = ballots[challenger["id"]]
        if next_ballot["wins"] > current["wins"]:
            winner = challenger
        elif next_ballot["wins"] == current["wins"] and next_ballot["net"] > current["net"]:
            winner = challenger
    return winner, comparisons


def compare_passages(selected, plan, repo, run):
    if len(selected) < 2:
        return selected
    profiles = []
    for index, row in enumerate(selected[:8]):
        profile = _profile(row, index, plan, repo)
        if profile is not None:
            profiles.append(profile)
    if len(profiles) <= 1:
        return selected
    similarities, linked = _record_links(profiles)
    run.tool(
        "章节与片段对照",
        f"入选={len(profiles)}",
        f"相邻={linked}，对照组={len(similarities) // 2}",
    )

    pending = list(profiles)
    chosen = []
    total = 0
    while pending:
        winner, comparisons = _round(pending, chosen, similarities)
        total += comparisons
        chosen.append(winner)
        pending.remove(winner)
    result = []
    moves = 0
    for index, candidate in enumerate(chosen):
        row = dict(candidate["row"])
        if index != candidate["order"]:
            moves += 1
        position = 1.0 - index / (len(chosen) - 1)
        row["relevance"] = 0.86 * candidate["base"] + 0.14 * position
        result.append(row)
    for row in selected:
        if all(row["id"] != item["id"] for item in chosen):
            result.append(row)
    run.tool(
        "原文候选投票",
        f"轮次={len(chosen)}，比较={total}",
        f"调整位置={moves}",
    )
    return result
