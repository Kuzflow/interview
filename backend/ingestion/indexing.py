import json
import math

from config import EMBEDDING_DIMS


def inputs_for_row(row):
    result = []
    original = {}
    original["kind"] = "content"
    original["text"] = row["content"]
    result.append(original)

    summary = {}
    summary["kind"] = "summary"
    summary["text"] = row["summary"]
    result.append(summary)

    keywords = {}
    keywords["kind"] = "keywords"
    keywords["text"] = row["keywords"]
    result.append(keywords)

    metadata = row["metadata"]
    questions = {}
    questions["kind"] = "question"
    questions["text"] = "\n".join(metadata["questions"])
    result.append(questions)

    heading = metadata["heading_path"]
    lines = []
    for name in heading:
        if name.strip():
            lines.append(name)
    lines.append(metadata["focus"])
    lines.append(metadata["context"])
    context = {}
    context["kind"] = "context"
    context["text"] = "\n".join(lines)
    result.append(context)
    return result


def as_floats(raw):
    if not isinstance(raw, (tuple, list)):
        raise RuntimeError("向量格式错误")
    if len(raw) != EMBEDDING_DIMS:
        raise RuntimeError("向量维数不符")
    numbers = []
    for number in raw:
        if isinstance(number, bool):
            raise RuntimeError("向量元素无效")
        try:
            value = float(number)
        except (TypeError, ValueError, OverflowError) as error:
            raise RuntimeError("向量元素无效") from error
        numbers.append(value)
    return numbers


def vector_length(numbers):
    squares = []
    for number in numbers:
        squares.append(number * number)
    total = 0.0
    for square in squares:
        total += square
    return math.sqrt(total)


def check_vector(raw):
    numbers = as_floats(raw)
    for number in numbers:
        if not math.isfinite(number):
            raise RuntimeError("向量包含非有限值")
    for number in numbers:
        if abs(number) > 3.4e38:
            raise RuntimeError("向量元素过大")
    norm = vector_length(numbers)
    if norm == 0:
        raise RuntimeError("无法使用零向量")
    packed = json.dumps(numbers, allow_nan=False)
    return json.loads(packed)


def compare_values(before, after):
    left = check_vector(before)
    right = check_vector(after)
    absolute = []
    for index, old in enumerate(left):
        difference = abs(old - right[index])
        absolute.append(difference)
    max_difference = max(absolute)
    for index, value in enumerate(left):
        if not math.isclose(value, right[index], rel_tol=5e-6, abs_tol=1e-7):
            raise RuntimeError("写入向量的数值不一致")
    return max_difference


def save_chunk_row(repo, document_id, chunk, run):
    metadata = json.loads(json.dumps(chunk["metadata"], ensure_ascii=False))
    chunk_id = repo.save_chunk(
        document_id,
        chunk["index"],
        chunk["content"],
        chunk["summary"],
        chunk["keywords"],
        metadata,
    )
    run.tool("写入片段", f'文档 {document_id} 第 {chunk["index"]} 段', f"编号 {chunk_id}")
    row = repo.get_chunk(chunk_id)
    if row is None:
        raise RuntimeError("无法回读片段")
    if row["id"] != chunk_id or row["document_id"] != document_id:
        raise RuntimeError("片段编号核对失败")
    if row["chunk_index"] != chunk["index"]:
        raise RuntimeError("片段顺序不一致")
    if row["content"] != chunk["content"]:
        raise RuntimeError("原文核对失败")
    if row["summary"] != chunk["summary"]:
        raise RuntimeError("摘要核对失败")
    if row["keywords"] != chunk["keywords"]:
        raise RuntimeError("检索词核对失败")
    if row["metadata"] != metadata:
        raise RuntimeError("片段附属资料核对失败")
    run.tool("回读片段", f"编号 {chunk_id}", f'{len(row["content"])} 字符')
    return chunk_id


def fetch_input(repo, chunk_id, kind, run):
    row = repo.get_chunk(chunk_id)
    if row is None:
        raise RuntimeError("找不到向量对应片段")
    items = inputs_for_row(row)
    selected = None
    for item in items:
        if item["kind"] == kind:
            selected = item["text"]
    if selected is None:
        raise RuntimeError("缺少索引类型")
    run.tool("读取索引内容", f"片段 {chunk_id} {kind}", f"{len(selected)} 字符")
    return selected


def generate_vector(ai, kind, text, run):
    try:
        if not text.strip():
            raise RuntimeError("向量输入内容为空")
        response = ai.embed(text)
        vector = check_vector(response)
        run.tool("片段向量", f"{kind} {len(text)} 字符", f"{len(vector)} 维")
        return vector
    except (RuntimeError, ValueError, TimeoutError) as error:
        if kind == "content":
            raise
        run.warn(f"{kind} 索引不可用 " + type(error).__name__)
        return None


def save_one_vector(repo, chunk_id, kind, text, vector, run):
    identifier = repo.save_vector(chunk_id, kind, text, vector)
    run.tool("写入向量", f"片段 {chunk_id} {kind}", f"编号 {identifier}")
    row = repo.get_vector(identifier)
    if row is None:
        raise RuntimeError("未找到写入的向量")
    if row["id"] != identifier:
        raise RuntimeError("向量编号不一致")
    if row["chunk_id"] != chunk_id:
        raise RuntimeError("向量所属片段不一致")
    if row["kind"] != kind or row["text"] != text:
        raise RuntimeError("向量内容与片段不一致")
    error = compare_values(vector, row["embedding"])
    run.tool("核对向量", f"编号 {identifier}", f"最大舍入差 {error:.3g}")
    return identifier


def save_indices(chunk_id, ai, repo, run, tick):
    result = {}
    for kind in ("content", "summary", "keywords", "question", "context"):
        text = fetch_input(repo, chunk_id, kind, run)
        vector = generate_vector(ai, kind, text, run)
        if vector is not None:
            identifier = save_one_vector(repo, chunk_id, kind, text, vector, run)
            result[kind] = identifier
        tick()
    if "content" not in result:
        raise RuntimeError("缺少原文向量")
    return result


def check_saved_indices(row, identifiers, repo, run):
    seen = []
    for source in inputs_for_row(row):
        kind = source["kind"]
        if kind not in identifiers:
            continue
        identifier = identifiers[kind]
        vector = repo.get_vector(identifier)
        if not vector:
            raise RuntimeError("缺少已登记的索引")
        if vector["chunk_id"] != row["id"]:
            raise RuntimeError("向量与片段关联错误")
        if vector["kind"] != kind:
            raise RuntimeError("索引类型不一致")
        if vector["text"] != source["text"]:
            raise RuntimeError("索引内容发生变化")
        if identifier in seen:
            raise RuntimeError("索引编号冲突")
        check_vector(vector["embedding"])
        seen.append(identifier)
    if not seen or len(seen) != len(identifiers) or "content" not in identifiers:
        raise RuntimeError("索引数量不一致")
    run.tool("检查索引关系", f'片段 {row["id"]}', f"{len(seen)} 条索引")
    return len(seen)


def check_document(repo, document_id, records, source, run):
    rows = repo.document_chunks(document_id)
    if len(rows) != len(records) or not rows:
        raise RuntimeError("文档片段数量不一致")
    total_vectors = 0
    fragments = []
    for index, row in enumerate(rows, start=1):
        if row["document_id"] != document_id:
            raise RuntimeError("片段归属不一致")
        if row["chunk_index"] != index:
            raise RuntimeError("片段编号不连续")

        record = None
        for entry in records:
            if entry["id"] == row["id"]:
                record = entry
                break
        if record is None:
            raise RuntimeError("片段写入清单不完整")
        if record["index"] != index:
            raise RuntimeError("片段清单次序不一致")
        total_vectors += check_saved_indices(row, record["vectors"], repo, run)

        span = row["metadata"]["offsets"]
        if row["content"] != source["text"][span["start"]:span["end"]]:
            raise RuntimeError("片段原文回读失败")
        fragments.append(row["content"][span["overlap"]:])
    if "".join(fragments) != source["text"]:
        raise RuntimeError("文档内容核对失败")
    run.tool("核对文档", f"编号 {document_id}", f"{len(rows)} 个片段，{total_vectors} 条索引")
    return len(rows), total_vectors
