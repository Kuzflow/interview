import re

from .evidence import evidence_fields, valid_references
from .lexical import dense_text
from .planning import chat_record, chat_text, clean_line


def _materials(evidence, repo, run):
    copied = []
    for item in evidence:
        original = repo.get_chunk(item["id"])
        if not original:
            continue
        if original["document_id"] != item["document_id"]:
            continue
        if original["chunk_index"] != item["chunk_index"]:
            continue
        if item["content"] not in original["content"]:
            continue
        copy = dict(item)
        copy["filename"] = original["filename"]
        copied.append(copy)
    run.tool("问答材料校验", f"候选={len(evidence)}", f"有效={len(copied)}")
    if not copied:
        raise ValueError("原文已变更，请重新提问")
    return copied


def _passage_data(evidence):
    results = []
    for item in evidence:
        row = evidence_fields(item)
        confirmed = []
        for quote in item["quotes"]:
            if quote and quote in item["content"]:
                confirmed.append(quote)
        if confirmed:
            row["摘录"] = confirmed
        results.append(row)
    return results


def _compose(plan, evidence, ai, run):
    original = plan["original"]
    checks = plan["checklist"]
    references = _passage_data(evidence)
    payload = {
        "原问题": original,
        "核对项": checks,
        "资料": references,
    }
    draft = chat_text(ai, run, "query_synthesis", payload, 1400)
    run.tool("组织答案", f"选用原文={len(references)}", f"草稿字数={len(draft)}")
    return draft


def _check_draft(plan, evidence, draft, ai, run):
    payload = {
        "原问题": plan["original"],
        "资料": _passage_data(evidence),
        "核对项": plan["checklist"],
        "草稿": draft,
    }
    reply = chat_record(ai, run, "query_review", payload, 850)
    allowed = []
    for row in evidence:
        allowed.append(row["number"])
    referenced = valid_references(reply.get("依据"), allowed)
    raw_opinions = reply.get("修订意见")
    if isinstance(raw_opinions, str):
        raw_opinions = [raw_opinions]
    opinions = []
    if isinstance(raw_opinions, list):
        for raw in raw_opinions[:8]:
            suggestion = clean_line(raw, 360)
            if not suggestion:
                continue
            if suggestion not in opinions:
                opinions.append(suggestion)
    run.tool(
        "核对答案",
        f"原文编号数={len(allowed)}",
        f"引用={len(referenced)}，修订项={len(opinions)}",
    )
    return {"修订意见": opinions, "依据": referenced}


def _finish(plan, evidence, draft, review, ai, run):
    payload = {
        "原问题": plan["original"],
        "资料": _passage_data(evidence),
        "草稿": draft,
        "核查": review,
    }
    result = chat_text(ai, run, "query_answer", payload, 1900)
    if not result and draft and not review["修订意见"]:
        run.warn("正式回答未返回，采用未提出修订的草稿")
        result = draft
    if not result:
        raise RuntimeError("回答生成失败，请重试")
    return result.replace("\x00", "").strip()


def write_answer(plan, evidence, ai, repo, run, progress):
    checked = _materials(evidence, repo, run)
    progress(85)
    draft = _compose(plan, checked, ai, run)
    progress(89)
    feedback = _check_draft(plan, checked, draft, ai, run)
    progress(93)
    answer = _finish(plan, checked, draft, feedback, ai, run)
    progress(97)
    if not answer:
        raise RuntimeError("回答为空，请重试")
    run.info(f"生成答案字数={len(answer)}")
    return answer, feedback, checked


def _find_phrases(text, width):
    clean = dense_text(text)
    terms = set()
    if not clean:
        return terms
    if len(clean) <= width:
        terms.add(clean)
    else:
        for i in range(len(clean) - width + 1):
            terms.add(clean[i:i + width])
    return terms


def _answer_overlap(sentence, answer):
    words = _find_phrases(sentence, 2)
    answer_words = _find_phrases(answer, 2)
    same_words = words.intersection(answer_words)
    phrases = _find_phrases(sentence, 4)
    answer_phrases = _find_phrases(answer, 4)
    same_phrases = phrases.intersection(answer_phrases)
    short = len(same_words) / max(1, len(words))
    long = len(same_phrases) / max(1, len(phrases))
    return short * 0.4 + long * 0.6


def _number_overlap(sentence, answer):
    expression = r"\d+(?:[.:-]\d+)*(?:%|元|天|年|月|日|次|万)?"
    numbers = re.findall(expression, answer)
    tokens = re.findall(expression, sentence)
    hits = 0
    for token in numbers:
        if token in tokens:
            hits += 1
    if not numbers:
        return 0.0
    return hits / len(numbers)


def _choose_anchor(record, answer):
    options = []
    for quoted in record["quotes"]:
        if quoted in record["content"]:
            options.append({"text": quoted, "priority": 0.30})
    anchor = record["anchor"]
    if anchor and anchor in record["content"]:
        options.append({"text": anchor, "priority": 0.08})
    sentences = re.split(r"(?<=[。！；？!?\n])", record["content"])
    for part in sentences:
        fragment = part.strip()
        if not fragment:
            continue
        if len(fragment) > 180:
            units = re.split(r"(?<=[，,：:、\t])", fragment)
            for unit in units:
                unit = unit.strip()
                if unit:
                    options.append({"text": unit, "priority": 0.02})
        else:
            options.append({"text": fragment, "priority": 0.05})

    best = None
    for candidate in options:
        text = candidate["text"]
        matched = 0
        for word in record["matched"]:
            if word and word in text:
                matched += 1
        proportion = matched / max(1, len(record["matched"]))
        overlap = _answer_overlap(text, answer)
        quantity = _number_overlap(text, answer)
        score = candidate["priority"]
        score += 0.50 * overlap
        score += 0.12 * proportion
        score += 0.18 * quantity
        candidate["score"] = score
        if not best or score > best["score"]:
            best = candidate
    if best is None:
        return record["content"][:160]
    return best["text"]


def _excerpt(content, anchor):
    length = 180
    if len(content) <= length:
        return content.strip()
    start = content.find(anchor)
    if start == -1:
        return content[:length].strip()
    if len(anchor) >= length:
        return content[start:start + length].strip()
    center = start + len(anchor) // 2
    left = max(0, center - length // 2)
    right = left + length
    if right > len(content):
        right = len(content)
        left = right - length
    delimiters = "！？!?\n。；"
    for i in range(left, start):
        if content[i] in delimiters:
            left = i + 1
            break
    for i in range(right - 1, start + len(anchor) - 1, -1):
        if content[i] in delimiters:
            right = i + 1
            break
    snippet = content[left:right].strip()
    if not snippet:
        return anchor[:length].strip()
    return snippet


def _source_rows(answer, feedback, checked):
    preferred = feedback["依据"]
    ordered = []
    for number in preferred:
        for record in checked:
            if record["number"] == number:
                ordered.append(record)
                break
    for record in checked:
        if record["number"] in preferred:
            continue
        if record["level"] in (2, 3) and record["quotes"]:
            ordered.append(record)
    if not ordered:
        for record in checked:
            if record["level"] != 0 or record["preference"] is not None:
                ordered.append(record)
    if not ordered:
        ordered = list(checked[:1])
    if dense_text(answer) == dense_text("当前文档中未找到足够依据。"):
        return []
    return ordered


def build_sources(answer, feedback, checked, repo, run):
    ordered = _source_rows(answer, feedback, checked)
    sources = []
    seen = []
    for record in ordered:
        chunk = repo.get_chunk(record["id"])
        if not chunk:
            continue
        if chunk["document_id"] != record["document_id"]:
            continue
        if chunk["chunk_index"] != record["chunk_index"]:
            continue
        anchor = _choose_anchor(record, answer)
        excerpt = _excerpt(record["content"], anchor)
        if not excerpt or excerpt not in chunk["content"]:
            continue
        pair = (chunk["document_id"], chunk["chunk_index"])
        if pair in seen:
            continue
        seen.append(pair)
        source = {
            "document_id": chunk["document_id"],
            "filename": chunk["filename"],
            "chunk_index": chunk["chunk_index"],
            "excerpt": excerpt,
        }
        sources.append(source)
    run.tool("核对引用", f"引用候选={len(ordered)}", f"文档摘录={len(sources)}")
    return sources
