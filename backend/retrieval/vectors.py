import math


def unit_interval(number):
    if not math.isfinite(number):
        return 0.0
    if number < 0:
        return 0.0
    if number > 1:
        return 1.0
    return number


def _cosine(left, right):
    left_squares = []
    for value in left:
        left_squares.append(value * value)
    left_norm = math.sqrt(sum(left_squares))
    right_squares = []
    for value in right:
        right_squares.append(value * value)
    right_norm = math.sqrt(sum(right_squares))
    products = []
    for i in range(len(left)):
        products.append(left[i] * right[i])
    denominator = left_norm * right_norm
    if denominator <= 0:
        return 0.0
    return sum(products) / denominator


def _centered_cosine(left, right):
    average_left = sum(left) / len(left)
    centered_left = []
    for value in left:
        centered_left.append(value - average_left)
    average_right = sum(right) / len(right)
    centered_right = []
    for value in right:
        centered_right.append(value - average_right)
    value = _cosine(centered_left, centered_right)
    return unit_interval((value + 1) / 2)


def _unit_vector(values):
    square_sum = 0
    for item in values:
        square_sum = square_sum + item ** 2
    result = []
    divisor = math.sqrt(square_sum)
    if divisor <= 0:
        return result
    for item in values:
        result.append(item / divisor)
    return result


def _euclidean_similarity(left, right):
    first = _unit_vector(left)
    second = _unit_vector(right)
    if not first or not second:
        return 0.0
    differences = []
    for position in range(len(first)):
        differences.append(first[position] - second[position])
    squares = []
    for difference in differences:
        squares.append(difference * difference)
    distance = math.sqrt(sum(squares))
    return unit_interval(1.0 - distance / 2)


def _absolute_similarity(left, right):
    first = _unit_vector(left)
    second = _unit_vector(right)
    if not first or not second:
        return 0.0
    upper_left = 0
    for coordinate in first:
        upper_left += abs(coordinate)
    upper_right = 0
    for coordinate in second:
        upper_right += abs(coordinate)
    gaps = []
    for i in range(len(first)):
        gaps.append(abs(first[i] - second[i]))
    limit = upper_left + upper_right
    if limit == 0:
        return 0.0
    return unit_interval(1 - sum(gaps) / limit)


def _direction_similarity(left, right):
    signs_first = []
    signs_second = []
    for coordinate in left:
        if coordinate > 0:
            signs_first.append(1)
        elif coordinate < 0:
            signs_first.append(-1)
        else:
            signs_first.append(0)
    for coordinate in right:
        if coordinate > 0:
            signs_second.append(1)
        elif coordinate < 0:
            signs_second.append(-1)
        else:
            signs_second.append(0)
    count = 0
    same = 0
    for index in range(len(signs_first)):
        if signs_first[index] == 0 and signs_second[index] == 0:
            continue
        count += 1
        if signs_first[index] == signs_second[index]:
            same += 1
    if count == 0:
        return 0.0
    return same / count


def _leading_components(values):
    coordinates = []
    for i in range(len(values)):
        coordinates.append({
            "index": i,
            "size": abs(values[i]),
            "positive": values[i] > 0,
        })
    coordinates.sort(key=lambda row: row["size"], reverse=True)
    count = min(32, max(1, len(coordinates) // 10))
    result = []
    for row in coordinates[:count]:
        if row["size"] > 0:
            result.append(row)
    return result


def _head_similarity(left, right):
    first = _leading_components(left)
    second = _leading_components(right)
    if not first or not second:
        return 0.0
    matches = 0
    for a in first:
        for b in second:
            if a["index"] == b["index"]:
                if a["positive"] == b["positive"]:
                    matches += 1
                break
    count = len(first) + len(second) - matches
    if count <= 0:
        return 0.0
    return matches / count


def _sections(left, right):
    width = max(1, math.ceil(len(left) / 8))
    sections = []
    for position in range(0, len(left), width):
        first = left[position:position + width]
        second = right[position:position + width]
        score = _cosine(first, second)
        score = unit_interval((score + 1) / 2)
        sections.append(score)
    sections.sort()
    middle = len(sections) // 2
    if len(sections) % 2 == 1:
        return sections[middle]
    return (sections[middle - 1] + sections[middle]) / 2


def _evaluate_dimensions(left, right):
    scores = {}
    scores["cosine"] = unit_interval((1 + _cosine(left, right)) / 2)
    scores["correlation"] = _centered_cosine(left, right)
    scores["euclidean"] = _euclidean_similarity(left, right)
    scores["absolute"] = _absolute_similarity(left, right)
    scores["sign"] = _direction_similarity(left, right)
    scores["head"] = _head_similarity(left, right)
    scores["local"] = _sections(left, right)
    total = 0.0
    total += scores["cosine"] * 0.38
    total += scores["correlation"] * 0.14
    total += scores["euclidean"] * 0.13
    total += scores["absolute"] * 0.09
    total += scores["sign"] * 0.09
    total += scores["head"] * 0.06
    total += scores["local"] * 0.11
    scores["total"] = unit_interval(total)
    return scores


def _kind_weight(kind, channel):
    if kind == "content":
        if channel in ("body", "passage"):
            return 1.00
        return 0.97
    if kind == "keywords":
        if channel == "terms" or channel == "title":
            return 0.99
        return 0.78
    if kind == "summary":
        if channel in ("title", "body", "passage"):
            return 0.98
        return 0.90
    if kind == "question":
        if channel == "question" or channel.startswith("part"):
            return 1.00
        if channel == "focus":
            return 0.98
        return 0.84
    if kind == "context":
        if channel in ("body", "passage"):
            return 0.97
        return 0.85
    return 0.80


def _build_entry(repo, search, row, ordinal):
    vector_id = row["id"]
    vector = repo.get_vector(vector_id)
    if not vector:
        return None
    if vector["chunk_id"] != row["chunk_id"]:
        return None
    left = search["vector"]
    right = vector["embedding"]
    if right is None or len(left) != len(right):
        return None
    if any(not math.isfinite(coordinate) for coordinate in right):
        return None
    if not any(right):
        return None
    primary_distance = row["distance"]
    checked_distance = repo.vector_distance(vector_id, left)
    if primary_distance is None or checked_distance is None:
        return None
    if not math.isfinite(primary_distance) or not math.isfinite(checked_distance):
        return None

    main_score = unit_interval(1 - float(primary_distance) / 2)
    checked_score = unit_interval(1 - float(checked_distance) / 2)
    metrics = _evaluate_dimensions(left, right)
    deviation = abs(metrics["cosine"] - checked_score)
    if deviation < 0.0001:
        agreement = 1.0
    else:
        agreement = unit_interval(1.0 - deviation)

    position_score = 6 / (5 + ordinal)
    importance = _kind_weight(vector["kind"], search["channel"])
    combined = 0.26 * main_score + 0.22 * checked_score
    combined += metrics["total"] * 0.40 + position_score * 0.12
    combined = combined * importance * agreement

    entry = {
        "id": vector_id,
        "chunk_id": row["chunk_id"],
        "kind": vector["kind"],
        "channel": search["channel"],
        "channel_weight": search["weight"],
        "ordinal": ordinal,
        "distance": float(checked_distance),
        "db_score": main_score,
        "metrics": metrics,
        "kind_weight": importance,
        "score": combined,
    }
    return entry


def _sort_by_score(entries):
    pending = list(entries)
    ranked = []
    while pending:
        winner = 0
        for index in range(1, len(pending)):
            current = pending[index]
            old = pending[winner]
            if current["score"] > old["score"]:
                winner = index
            elif current["score"] == old["score"]:
                if current["distance"] < old["distance"]:
                    winner = index
                elif current["distance"] == old["distance"] and current["id"] < old["id"]:
                    winner = index
        row = pending.pop(winner)
        row["local_rank"] = len(ranked) + 1
        ranked.append(row)
    return ranked


def catalog_documents(documents, repo, run):
    catalog = []
    for document in documents:
        chunks = repo.document_chunks(document["id"])
        count = 0
        for chunk in chunks:
            if chunk["document_id"] != document["id"]:
                continue
            if not chunk.get("content", "").strip():
                continue
            vectors = repo.chunk_vectors(chunk["id"])
            vector_ids = []
            for vector in vectors:
                if vector["chunk_id"] == chunk["id"]:
                    vector_ids.append(vector["id"])
            if not vector_ids:
                continue
            entry = {}
            entry["document_id"] = document["id"]
            entry["filename"] = document["filename"]
            entry["chunk_id"] = chunk["id"]
            entry["chunk_index"] = chunk["chunk_index"]
            entry["vector_ids"] = vector_ids
            entry["chunk_count"] = document["chunk_count"]
            catalog.append(entry)
            count += 1
        run.tool("文档向量目录", f"文档={document['id']}", f"可用原文段={count}")
    if not catalog:
        raise ValueError("文档中没有可用的内容")
    return catalog


def query_distances(searches, catalog, repo, run, progress):
    vectors = {}
    for chunk in catalog:
        for vector_id in chunk["vector_ids"]:
            vectors[vector_id] = chunk["chunk_id"]

    rankings = []
    for index, search in enumerate(searches):
        returned = repo.rank_vectors(search["vector"])
        accepted = []
        for item in returned:
            if item["id"] not in vectors:
                continue
            if vectors[item["id"]] != item["chunk_id"]:
                continue
            accepted.append(item)
        run.tool(
            "文档向量匹配",
            f"查询={index + 1}，维度={len(search['vector'])}",
            f"返回={len(returned)}，范围内={len(accepted)}",
        )
        entries = []
        last_progress = -1
        for position, row in enumerate(accepted, 1):
            detail = _build_entry(repo, search, row, position)
            if detail:
                entries.append(detail)
            fraction = (index + position / len(accepted)) / len(searches)
            current = 26 + int(30 * fraction)
            if current > last_progress:
                progress(current)
                last_progress = current
        if not entries:
            run.warn(f"查询 {index + 1} 没有匹配项")
            continue

        sorted_entries = _sort_by_score(entries)
        ranking = {
            "channel": search["channel"],
            "weight": search["weight"],
            "entries": sorted_entries,
        }
        rankings.append(ranking)
        run.tool(
            "原文向量评分",
            f"查询={index + 1}，输入={len(accepted)}",
            f"有效={len(sorted_entries)}",
        )
    if not rankings:
        raise ValueError("没有找到可用的文档向量")
    return rankings


def _channel_score(entries):
    best_score = 0
    best_database = 0
    best_rank = None
    kind_scores = {}
    for entry in entries:
        if entry["score"] > best_score:
            best_score = entry["score"]
        if best_database < entry["db_score"]:
            best_database = entry["db_score"]
        if best_rank is None or entry["local_rank"] < best_rank:
            best_rank = entry["local_rank"]
        category = entry["kind"]
        if category not in kind_scores:
            kind_scores[category] = entry["score"]
        elif kind_scores[category] < entry["score"]:
            kind_scores[category] = entry["score"]
    mean = sum(kind_scores.values()) / len(kind_scores)
    original = kind_scores.get("content", mean)
    rank_score = 5 / (4 + best_rank)
    component = best_score * 0.45 + mean * 0.20
    component += original * 0.13 + best_database * 0.12 + rank_score * 0.10
    return {
        "score": component,
        "position": best_rank,
        "original": original,
        "strongest": best_score,
        "direct": best_database,
    }


def combine_vectors(chunk_id, rankings):
    channels = {}
    contribution = []
    weights = []
    top_hits = 0
    for ranking in rankings:
        eligible = []
        for row in ranking["entries"]:
            if row["chunk_id"] == chunk_id:
                eligible.append(row)
        if not eligible:
            continue
        detail = _channel_score(eligible)
        if detail["position"] <= 5:
            top_hits += 1
        channels[ranking["channel"]] = detail
        contribution.append(detail["score"] * ranking["weight"])
        weights.append(ranking["weight"])
    if len(channels) == 0:
        return None

    question_score = channels.get("question", {}).get("score", 0)
    average = sum(contribution) / sum(weights)
    highest = max(item["score"] for item in channels.values())
    coverage = top_hits / len(rankings)
    balanced = average * 0.48 + question_score * 0.26
    balanced += highest * 0.18 + coverage * 0.08
    return {
        "channels": channels,
        "weighted": average,
        "question": question_score,
        "highest": highest,
        "coverage": coverage,
        "total": balanced,
    }
