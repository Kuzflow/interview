import re

from .lexical import dense_text
from .planning import chat_record


def _positive_number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        if value > 0:
            return value
        return None
    if isinstance(value, str):
        string = value.strip()
        if re.fullmatch(r"[0-9]{1,5}", string):
            number = int(string)
            if number > 0:
                return number
    return None


def valid_references(values, allowed):
    result = []
    if not isinstance(values, list):
        return result
    for value in values:
        number = _positive_number(value)
        if number is None:
            continue
        if number not in allowed:
            continue
        if number not in result:
            result.append(number)
    return result


def _level(value):
    if value is None or isinstance(value, bool):
        return None
    for score in range(4):
        if value == score or str(value) == str(score):
            return score
    return None


def _exact_quotes(content, proposed):
    selected = []
    if isinstance(proposed, str):
        proposed = [proposed]
    if not isinstance(proposed, list):
        return selected
    for item in proposed:
        if not isinstance(item, str):
            continue
        quote = item.strip()
        if not quote:
            continue
        if quote not in content:
            without_quotes = quote.strip('“”"「」')
            if without_quotes and without_quotes in content:
                quote = without_quotes
            else:
                continue
        if quote in selected:
            continue
        selected.append(quote)
        if len(selected) >= 2:
            break
    return selected


def _original_window(content, anchor):
    if len(content) <= 3600:
        return content
    if anchor:
        offset = content.find(anchor)
    else:
        offset = -1
    if offset < 0:
        return content[:3600]
    start = max(0, offset - 1300)
    if start + 3600 > len(content):
        start = len(content) - 3600
    return content[start:start + 3600]


def read_passages(selected, repo, run):
    data = []
    for choice in selected:
        row = repo.get_chunk(choice["id"])
        if row is None:
            run.warn(f"原文段 {choice['id']} 不存在")
            continue
        if row["document_id"] != choice["document_id"]:
            run.warn("文档标识不一致")
            continue
        if row["chunk_index"] != choice["chunk_index"]:
            run.warn("片段序号不一致")
            continue
        content = row.get("content") or ""
        if not content.strip():
            continue
        line = choice["language"]["sentence"]["text"]
        original = _original_window(content, line)
        record = {
            "number": len(data) + 1,
            "id": row["id"],
            "document_id": row["document_id"],
            "chunk_index": row["chunk_index"],
            "filename": row["filename"],
            "content": original,
            "matched": choice["language"]["matched"],
            "anchor": line,
            "relevance": choice["relevance"],
        }
        data.append(record)
    run.tool("核对原文位置", f"候选={len(selected)}", f"确认={len(data)}")
    if not data:
        raise ValueError("未读取到相关文档")
    return data


def evidence_fields(record):
    return {
        "编号": record["number"],
        "文件": record["filename"],
        "片段序号": record["chunk_index"],
        "原文": record["content"],
    }


def inspect_evidence(passages, plan, ai, run, progress):
    allowed = []
    for check in plan["checklist"]:
        allowed.append(check["编号"])
    direct = 0
    partial = 0
    uncertain = 0
    for i, passage in enumerate(passages, 1):
        payload = {
            "原问题": plan["original"],
            "核对项": plan["checklist"],
            "资料": evidence_fields(passage),
        }
        assessment = chat_record(ai, run, "query_assess", payload, 640)
        level = _level(assessment.get("支持度"))
        quotes = _exact_quotes(passage["content"], assessment.get("原句"))
        check_ids = valid_references(assessment.get("满足"), allowed)
        if level == 0:
            quotes = []
            check_ids = []
        if level is None:
            uncertain += 1
        elif level == 3:
            direct += 1
        elif level == 2:
            partial += 1
        passage["level"] = level
        passage["quotes"] = quotes
        passage["checks"] = check_ids
        run.tool(
            "逐段核实",
            f"编号={i}，原文段={passage['id']}",
            f"支持度={level}，原句={len(quotes)}，命中核对项={len(check_ids)}",
        )
        progress(66 + int(i * 14 / len(passages)))
    run.info(f"直接支持={direct}，部分支持={partial}，待定={uncertain}")


def collect_preference(passages, plan, ai, run):
    instructions = []
    available = []
    for passage in passages:
        instructions.append(evidence_fields(passage))
        available.append(passage["number"])
    ballot = chat_record(
        ai,
        run,
        "query_vote",
        {
            "原问题": plan["original"],
            "子问题": plan["parts"],
            "核对项": plan["checklist"],
            "资料": instructions,
        },
        220,
    )
    order = valid_references(ballot.get("编号"), available)
    for passage in passages:
        number = passage["number"]
        if number in order:
            passage["preference"] = order.index(number) + 1
        else:
            passage["preference"] = None
    run.tool("文档证据比对", f"原文={len(passages)}", f"推荐={len(order)}")
    return order


def _base_support(row, plan):
    if row["level"] is None:
        confidence = row["relevance"] * 0.7
    else:
        confidence = row["level"] / 3
    details = len(row["checks"]) / max(1, len(plan["checklist"]))
    if row["preference"] is None:
        importance = 0.0
    else:
        importance = 3 / (2 + row["preference"])
    if row["quotes"]:
        quoted = 1.0
    else:
        quoted = 0.0
    score = row["relevance"] * 0.26
    score += confidence * 0.32
    score += details * 0.12
    score += importance * 0.21
    score += quoted * 0.09
    return score


def _overlapping_quote(passage, chosen):
    if not passage["quotes"]:
        return 0
    already = 0
    for quote in passage["quotes"]:
        short = dense_text(quote)
        if len(short) < 6:
            continue
        for other in chosen:
            if short in dense_text(other["content"]):
                already += 1
                break
    return already / len(passage["quotes"])


def _additional_evidence(row, chosen, plan):
    satisfied = []
    files = []
    for item in chosen:
        if item["document_id"] not in files:
            files.append(item["document_id"])
        for check_id in item["checks"]:
            if check_id not in satisfied:
                satisfied.append(check_id)
    new_checks = 0
    for check_id in row["checks"]:
        if check_id not in satisfied:
            new_checks += 1
    file_weight = 0.0
    if plan["type"] in ("比较", "列举", "概览"):
        if row["document_id"] not in files:
            file_weight = 0.04
    bonus = 0.09 * new_checks / max(1, len(plan["checklist"]))
    penalty = 0.1 * _overlapping_quote(row, chosen)
    return row["base_support"] + bonus + file_weight - penalty


def choose_evidence(passages, plan, run):
    choices = []
    for row in passages:
        row["base_support"] = _base_support(row, plan)
        if row["level"] == 0 and row["preference"] is None:
            continue
        choices.append(row)
    if not choices:
        choices = list(passages[:2])
    final = []
    while choices and len(final) < 5:
        best = None
        for row in choices:
            row["support"] = _additional_evidence(row, final, plan)
            if best is None or row["support"] > best["support"]:
                best = row
        final.append(best)
        choices.remove(best)
    covered = []
    for candidate in final:
        for check_id in candidate["checks"]:
            if check_id not in covered:
                covered.append(check_id)
    run.tool(
        "证据整理",
        f"待选原文={len(passages)}，核对项={len(plan['checklist'])}",
        f"采用={len(final)}，覆盖={len(covered)}",
    )
    return final
