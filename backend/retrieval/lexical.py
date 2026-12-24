import math
import re

from .planning import comparison_key
from .vectors import unit_interval


def dense_text(value):
    value = comparison_key(value or "")
    return re.sub(r"[\W_]", "", value)


def _substrings(text, size):
    parts = []
    stripped = dense_text(text)
    if not stripped:
        return parts
    if len(stripped) < size:
        parts.append(stripped)
    else:
        for start in range(len(stripped) - size + 1):
            piece = stripped[start:start + size]
            parts.append(piece)
    return parts


def _window_coverage(left, right, size):
    first = _substrings(left, size)
    second = _substrings(right, size)
    if not first or not second:
        return 0.0
    found = 0
    for token in first:
        if token in second:
            found = found + 1
    return found / len(first)


def _character_score(words, text):
    score_1 = _window_coverage(words, text, 1)
    score_2 = _window_coverage(words, text, 2)
    score_3 = _window_coverage(words, text, 3)
    score_4 = _window_coverage(words, text, 4)
    overall = score_1 * 0.08 + score_2 * 0.46
    overall += score_3 * 0.29 + score_4 * 0.17
    return overall


def _exact_terms(terms, sentence):
    found = []
    clean = dense_text(sentence)
    for term in terms:
        word = dense_text(term)
        if not word:
            continue
        if word in clean:
            found.append(term)
    return found


def _hit_fraction(terms, text):
    if not terms:
        return 0.0
    matched = _exact_terms(terms, text)
    return len(matched) / len(terms)


def _positions(term, sentence):
    text = dense_text(sentence)
    needle = dense_text(term)
    results = []
    if not text or not needle:
        return results
    index = text.find(needle)
    while index != -1:
        results.append(index)
        index = text.find(needle, index + len(needle))
    return results


def _nearby(terms, sentence):
    relevant = _exact_terms(terms, sentence)
    if len(relevant) <= 1:
        return 0.0
    pairs = []
    for index in range(1, len(relevant)):
        first = _positions(relevant[index - 1], sentence)
        second = _positions(relevant[index], sentence)
        closest = None
        for a in first:
            for b in second:
                gap = abs(a - b)
                if closest is None or closest > gap:
                    closest = gap
        if closest is not None:
            pairs.append(20 / (20 + closest))
    if not pairs:
        return 0.0
    return sum(pairs) / len(pairs)


def _number_match(numbers, text):
    haystack = comparison_key(text)
    found = []
    for number in numbers:
        pattern = r"(?<!\d)" + re.escape(comparison_key(number)) + r"(?!\d)"
        if re.search(pattern, haystack):
            found.append(number)
    if not numbers:
        return 0.0
    return len(found) / len(numbers)


def _outline_match(filename, plan):
    title = filename.rsplit(".", 1)[0]
    title_key = dense_text(title)
    original = dense_text(plan["question"])
    explicit = 0.0
    if len(title_key) > 1 and title_key in original:
        explicit = 1.0
    title_hit = _hit_fraction(plan["terms"], title)
    names_hit = _hit_fraction(plan["names"], title)
    overlap = _window_coverage(plan["title"], title, 2)
    return max(explicit, title_hit, names_hit, overlap)


def _sentence_score(text, plan):
    sentences = re.split(r"(?<=[？。；！!?\n])", text)
    results = []
    for sentence in sentences:
        sentence = sentence.strip()
        if not sentence:
            continue
        main = _hit_fraction(plan["important"], sentence)
        loose = _hit_fraction(plan["terms"], sentence)
        overlap = _window_coverage(plan["question"], sentence, 2)
        total = main * 0.28 + loose * 0.34 + overlap * 0.38
        results.append({"text": sentence, "score": total})
    if not results:
        return {"text": "", "score": 0}
    best = results[0]
    for row in results:
        if best["score"] < row["score"]:
            best = row
    return best


def collect_frequency(catalog, plan, repo, run):
    all_lengths = []
    for row in catalog:
        part = repo.get_chunk(row["chunk_id"])
        if not part:
            continue
        size = len(dense_text(part["content"]))
        if size > 0:
            all_lengths.append(size)
    if all_lengths:
        typical_length = sum(all_lengths) / len(all_lengths)
    else:
        typical_length = 1.0
    frequencies = []
    for term in plan["terms"]:
        counts = []
        segments = 0
        total = 0
        for item in catalog:
            part = repo.get_chunk(item["chunk_id"])
            if not part:
                continue
            found = _positions(term, part["content"])
            if len(found) > 0:
                segments += 1
                total += len(found)
                counts.append({
                    "chunk_id": item["chunk_id"],
                    "occurrences": len(found),
                    "length": len(dense_text(part["content"])),
                })
        rare = math.log(1 + (len(catalog) - segments + 0.5) / (segments + 0.5))
        frequencies.append({
            "term": term,
            "segments": segments,
            "occurrences": total,
            "weight": rare,
            "details": counts,
        })
        run.tool(
            "词频统计",
            f"词序={len(frequencies)}，原文段={len(catalog)}",
            f"命中段落={segments}，总次数={total}",
        )
    return {
        "average_length": typical_length,
        "records": frequencies,
    }


def _relative_frequency(chunk_id, frequency):
    values = []
    possible = []
    for statistic in frequency["records"]:
        if statistic["segments"] == 0:
            continue
        weight = statistic["weight"]
        possible.append(weight)
        details = None
        for row in statistic["details"]:
            if row["chunk_id"] == chunk_id:
                details = row
                break
        if details is None:
            continue
        ratio = details["length"] / frequency["average_length"]
        adjusted_length = 0.25 + 0.75 * ratio
        count = details["occurrences"]
        component = count * 2.2 / (count + 1.2 * adjusted_length)
        values.append(weight * component)
    if len(possible) == 0 or sum(possible) == 0:
        return 0.0
    return unit_interval(sum(values) / sum(possible))


def _auxiliary_terms(chunk, plan):
    summary = chunk.get("summary") or ""
    keywords = chunk.get("keywords") or ""
    summary_score = _hit_fraction(plan["terms"], summary)
    keyword_score = _hit_fraction(plan["terms"], keywords)
    summary_overlap = _window_coverage(plan["question"], summary, 2)
    keyword_overlap = _window_coverage(plan["title"], keywords, 2)
    first = summary_score * 0.65 + summary_overlap * 0.35
    second = keyword_score * 0.75 + keyword_overlap * 0.25
    return max(first, second)


def score_text(chunk, plan, frequency):
    content = chunk["content"]
    question = plan["question"]
    scores = {}
    scores["main"] = _hit_fraction(plan["important"], content)
    scores["terms"] = _hit_fraction(plan["terms"], content)
    scores["named"] = _hit_fraction(plan["names"], content)
    scores["number"] = _number_match(plan["numbers"], content)
    scores["adjacent"] = _nearby(plan["terms"], content)
    scores["title"] = _outline_match(chunk["filename"], plan)
    scores["aux"] = _auxiliary_terms(chunk, plan)
    scores["frequency"] = _relative_frequency(chunk["id"], frequency)
    scores["literal"] = _character_score(question, content)
    scores["focus"] = _character_score(plan["focus"], content)
    scores["sentence"] = _sentence_score(content, plan)
    scores["matched"] = _exact_terms(plan["terms"], content)

    denominator = 0.0
    total = 0.0
    if plan["important"]:
        total += scores["main"] * 15
        denominator += 15
    if plan["terms"]:
        total += scores["terms"] * 12
        total += scores["adjacent"] * 4
        total += scores["frequency"] * 12
        denominator += 28
    if plan["names"]:
        total += scores["named"] * 8
        denominator += 8
    if plan["numbers"]:
        total += scores["number"] * 10
        denominator += 10

    total += scores["literal"] * 17
    total += scores["focus"] * 7
    total += scores["sentence"]["score"] * 10
    total += scores["title"] * 6
    total += scores["aux"] * 5
    denominator += 45
    scores["total"] = unit_interval(total / denominator)
    return scores
