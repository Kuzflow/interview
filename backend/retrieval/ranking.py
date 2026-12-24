from .lexical import dense_text, score_text
from .vectors import combine_vectors, unit_interval


def make_candidates(catalog, plan, rankings, frequency, repo, run):
    candidates = []
    for entry in catalog:
        semantic = combine_vectors(entry["chunk_id"], rankings)
        if semantic is None:
            continue
        part = repo.get_chunk(entry["chunk_id"])
        if not part or part["document_id"] != entry["document_id"]:
            continue
        language = score_text(part, plan, frequency)
        record = {}
        record["id"] = entry["chunk_id"]
        record["document_id"] = entry["document_id"]
        record["chunk_index"] = entry["chunk_index"]
        record["filename"] = entry["filename"]
        record["fingerprint"] = dense_text(part["content"])
        record["semantic"] = semantic
        record["language"] = language
        record["ranks"] = {}
        record["values"] = {}
        candidates.append(record)
    run.tool("登记检索结果", f"原文段={len(catalog)}", f"可排序段落={len(candidates)}")
    if not candidates:
        raise ValueError("没有可用的原文片段")
    return candidates


def _calculate_fields(candidate):
    semantic = candidate["semantic"]
    language = candidate["language"]
    columns = {}
    columns["question"] = semantic["question"]
    columns["average"] = semantic["weighted"]
    columns["maximum"] = semantic["highest"]
    columns["coverage"] = semantic["coverage"]
    columns["semantic"] = semantic["total"]
    columns["literal"] = language["literal"]
    columns["frequency"] = language["frequency"]
    columns["terms"] = language["terms"]
    columns["headline"] = language["title"]
    columns["language"] = language["total"]
    sub = []
    for key in semantic["channels"]:
        if key.startswith("part"):
            item = semantic["channels"][key]
            sub.append(item["score"])
            columns[key] = item["score"]
    if len(sub) > 0:
        columns["parts"] = max(sub)
    else:
        columns["parts"] = semantic["question"]
    return columns


def _rank_field(candidates, key):
    entries = []
    for row in candidates:
        detail = {
            "id": row["id"],
            "value": row["values"].get(key, 0.0),
        }
        entries.append(detail)
    for end in range(len(entries) - 1, 0, -1):
        changed = False
        for index in range(0, end):
            if entries[index]["value"] < entries[index + 1]["value"]:
                current = entries[index]
                entries[index] = entries[index + 1]
                entries[index + 1] = current
                changed = True
        if not changed:
            break
    last_value = None
    previous_position = 0
    positions = []
    for i in range(len(entries)):
        item = entries[i]
        if last_value != item["value"]:
            last_value = item["value"]
            previous_position = i + 1
        positions.append({
            "id": item["id"],
            "rank": previous_position,
        })
    for row in candidates:
        for position in positions:
            if row["id"] == position["id"]:
                row["ranks"][key] = position["rank"]
                break


def _relative_position(candidate, candidates, key):
    minimum = None
    maximum = None
    values = []
    for row in candidates:
        value = row["values"].get(key, 0.0)
        values.append(value)
    for value in values:
        if minimum is None or value < minimum:
            minimum = value
        if maximum is None or value > maximum:
            maximum = value
    raw = candidate["values"].get(key, 0.0)
    if minimum == maximum:
        return raw
    scaled = (raw - minimum) / (maximum - minimum)
    n = candidate["ranks"][key]
    reciprocal = 6.0 / (5.0 + n)
    fractions = (len(candidates) - n) / max(1, len(candidates) - 1)
    return scaled * 0.46 + reciprocal * 0.36 + fractions * 0.18


def _field_weights(plan):
    result = {
        "question": 18,
        "average": 12,
        "maximum": 4,
        "coverage": 5,
        "semantic": 16,
        "literal": 6,
        "frequency": 7,
        "terms": 5,
        "headline": 3,
        "language": 15,
        "parts": 9,
    }
    if plan["type"] == "比较":
        result["parts"] = 20
        result["terms"] = 8
        result["literal"] = 5
    elif plan["type"] == "列举":
        result["parts"] = 16
        result["coverage"] = 9
    elif plan["type"] == "时间":
        result["frequency"] = 10
        result["language"] = 19
    elif plan["type"] == "数量":
        result["terms"] = 9
        result["language"] = 17
    elif plan["type"] == "解释":
        result["average"] = 18
        result["semantic"] = 20
    elif plan["type"] == "概览":
        result["headline"] = 9
        result["coverage"] = 8
    if not plan["terms"]:
        result["terms"] = 0
        result["frequency"] = 0
    return result


def grade_candidates(candidates, plan, run):
    fields = []
    for row in candidates:
        row["values"] = _calculate_fields(row)
        for field in row["values"]:
            if field not in fields:
                fields.append(field)
    for key in fields:
        _rank_field(candidates, key)
    weights = _field_weights(plan)
    for row in candidates:
        absolute = 0.0
        relative = 0.0
        weight_total = 0
        for key in weights:
            weight_total += weights[key]
            absolute += row["values"][key] * weights[key]
            contribution = _relative_position(row, candidates, key)
            relative += contribution * weights[key]
        absolute = absolute / weight_total
        relative = relative / weight_total
        row["absolute"] = absolute
        row["relative"] = relative
        row["initial"] = unit_interval(absolute * 0.56 + relative * 0.44)
    run.tool("片段综合排序", f"原文段={len(candidates)}", f"排序列={len(fields)}")


def _order(records, key):
    arranged = []
    for record in records:
        inserted = False
        for index, current in enumerate(arranged):
            if record[key] > current[key]:
                arranged.insert(index, record)
                inserted = True
                break
        if not inserted:
            arranged.append(record)
    return arranged


def _document_summary(records):
    ordered = _order(records, "initial")
    all_scores = []
    main_scores = []
    covered_terms = []
    for index, row in enumerate(ordered, 1):
        row["in_document"] = index
        all_scores.append(row["initial"])
        if index <= 3:
            main_scores.append(row["initial"])
        for term in row["language"]["matched"]:
            if term not in covered_terms:
                covered_terms.append(term)
    highest = ordered[0]["initial"]
    top_mean = sum(main_scores) / len(main_scores)
    overall = sum(all_scores) / len(all_scores)
    summary = {
        "document_id": ordered[0]["document_id"],
        "strongest": ordered[0]["id"],
        "top_score": highest,
        "top_average": top_mean,
        "average": overall,
        "covered": covered_terms,
    }
    summary["score"] = highest * 0.54 + top_mean * 0.31 + overall * 0.15
    return summary


def _neighbor_score(row, document_rows):
    previous = None
    following = None
    for item in document_rows:
        if item["chunk_index"] == row["chunk_index"] - 1:
            previous = item["initial"]
        if item["chunk_index"] == row["chunk_index"] + 1:
            following = item["initial"]
    if previous is None and following is None:
        return row["initial"]
    if previous is None:
        return following
    if following is None:
        return previous
    return (previous + following) / 2


def apply_document_scores(candidates, documents, plan, run):
    summaries = []
    for document in documents:
        records = []
        for row in candidates:
            if row["document_id"] == document["id"]:
                records.append(row)
        if not records:
            continue
        result = _document_summary(records)
        if plan["terms"]:
            percentage = len(result["covered"]) / len(plan["terms"])
            result["score"] = 0.94 * result["score"] + 0.06 * percentage
        summaries.append(result)
        for row in records:
            row["nearby"] = _neighbor_score(row, records)

    ordered = _order(summaries, "score")
    for rank, item in enumerate(ordered, 1):
        for row in candidates:
            if row["document_id"] != item["document_id"]:
                continue
            row["document_rank"] = rank
            row["document_score"] = item["score"]
            row["document_first"] = item["strongest"] == row["id"]
            doc_position = 4 / (rank + 3)
            in_doc_position = 4 / (row["in_document"] + 3)
            relevance = row["initial"] * 0.72
            relevance += row["nearby"] * 0.08
            relevance += row["document_score"] * 0.11
            relevance += in_doc_position * 0.06
            relevance += doc_position * 0.03
            row["relevance"] = unit_interval(relevance)
    run.tool("文件综合排序", f"就绪文档={len(documents)}", f"参与排序={len(ordered)}")
    return _order(candidates, "relevance")


def _similarity(left, right):
    first = left["fingerprint"]
    second = right["fingerprint"]
    if first == second and first:
        return 1.0
    if len(first) < 3 or len(second) < 3:
        return 0.0
    a = set()
    b = set()
    for pos in range(len(first) - 2):
        a.add(first[pos:pos + 3])
    for pos in range(len(second) - 2):
        b.add(second[pos:pos + 3])
    shared = len(a.intersection(b))
    size = len(a.union(b))
    if size == 0:
        return 0.0
    return shared / size


def _part_leaders(records, plan):
    result = []
    for i in range(1, len(plan["parts"]) + 1):
        winner = None
        column = f"part{i}"
        for item in records:
            if column not in item["values"]:
                continue
            if winner is None:
                winner = item
            elif item["values"][column] > winner["values"][column]:
                winner = item
        if winner and winner["id"] not in result:
            result.append(winner["id"])
    return result


def _diversity(row, selected, plan, leaders):
    same_document = 0
    best_overlap = 0.0
    existing_terms = []
    for old in selected:
        if old["document_id"] == row["document_id"]:
            same_document += 1
        overlap = _similarity(old, row)
        if overlap > best_overlap:
            best_overlap = overlap
        for value in old["language"]["matched"]:
            if value not in existing_terms:
                existing_terms.append(value)
    extra = []
    for value in row["language"]["matched"]:
        if value not in existing_terms:
            extra.append(value)
    newly_covered = len(extra) / max(1, len(plan["terms"]))
    if same_document == 0:
        new_file = 1.0
    else:
        new_file = 1.0 / (1 + same_document)
    if plan["type"] in ("比较", "列举", "概览"):
        file_weight = 0.11
    else:
        file_weight = 0.04
    benefit = row["relevance"]
    benefit += file_weight * new_file
    benefit += 0.06 * newly_covered
    benefit -= 0.12 * best_overlap
    if row["id"] in leaders:
        benefit += 0.07
    return benefit


def select_passages(records, plan, run):
    leaders = _part_leaders(records, plan)
    unique = []
    for row in records:
        found = False
        for earlier in unique:
            if earlier["id"] == row["id"]:
                found = True
                break
            if earlier["fingerprint"] and earlier["fingerprint"] == row["fingerprint"]:
                found = True
                break
        if not found:
            unique.append(row)

    selected = []
    pending = list(unique)
    if plan["type"] in ("比较", "列举", "概览"):
        limit = 8
    else:
        limit = 6
    while pending and len(selected) < limit:
        choice = None
        for row in pending:
            row["benefit"] = _diversity(row, selected, plan, leaders)
            if choice is None or row["benefit"] > choice["benefit"]:
                choice = row
        selected.append(choice)
        pending.remove(choice)
    run.tool(
        "原文选取",
        f"候选={len(records)}，不同原文={len(unique)}",
        f"选中={len(selected)}，子问题首选={len(leaders)}",
    )
    return selected
