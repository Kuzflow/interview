import json

from .sentences import split_sentences


TARGET = 780
MINIMUM = 190
MAXIMUM = 1050
PREFIX_LIMIT = 120
NEARBY = 320


def make_chunks(source, run):
    parts = split_sentences(source, run)
    sections = group_sections(parts)
    run.tool("归并章节", f"{len(parts)} 个单元", f"{len(sections)} 节")
    windows = []
    for section in sections:
        grouped = size_section(section)
        for group in grouped:
            windows.append(group)
    run.tool("计算章节窗口", f"{len(sections)} 节", f"{len(windows)} 个窗口")
    check_windows(windows, source["text"])

    combined = merge_neighbours(windows)
    run.tool("衔接前后段落", f"{len(windows)} 个窗口", f"{len(combined)} 个片段")
    check_windows(combined, source["text"])
    adjusted = balance_ends(combined)
    run.tool("调整段尾", f"{len(combined)} 段", f"{len(adjusted)} 段")
    check_windows(adjusted, source["text"])

    spans = make_spans(adjusted)
    spans = add_prefixes(spans, parts, source["text"])
    slices = attach_content(spans, source)
    chunks = attach_metadata(slices, source)
    check_chunks(chunks, source)
    run.tool("校验片段原文", f'{len(source["text"])} 字符', f"{len(chunks)} 段")
    return chunks


def group_sections(parts):
    result = []
    current = []
    for part in parts:
        if part["new_section"] and current:
            result.append(current)
            current = []
        current.append(dict(part))
    if current:
        result.append(current)
    return result


def window_length(window):
    length = 0
    for part in window:
        length += part["length"]
    return length


def size_section(section):
    result = []
    first = 0
    while first < len(section):
        remaining = section[-1]["end"] - section[first]["start"]
        if remaining <= MAXIMUM:
            result.append(section[first:])
            break
        candidates = []
        length = 0
        for index in range(first, len(section)):
            part = section[index]
            length += part["length"]
            if length > MAXIMUM:
                break
            if length < MINIMUM:
                continue
            candidate = {}
            candidate["position"] = index + 1
            candidate["distance"] = abs(TARGET - length)
            candidate["priority"] = part["priority"]
            candidate["tail"] = remaining - length
            candidates.append(candidate)
        next_position = choose_window_end(candidates, first)
        if next_position <= first:
            raise RuntimeError("无法确定段落边界")
        selected = section[first:next_position]
        result.append(selected)
        first = next_position
    return result


def choose_window_end(candidates, first):
    position = first + 1
    best = None
    for candidate in candidates:
        score = candidate["priority"] * 40 - candidate["distance"]
        if candidate["tail"] < MINIMUM:
            score -= MINIMUM - candidate["tail"]
        if candidate["priority"] == 0:
            score -= 210
        if best is None or score > best:
            best = score
            position = candidate["position"]
    return position


def merge_neighbours(windows):
    result = []
    pending = []
    for window in windows:
        if not pending:
            pending.extend(window)
            continue
        previous_size = window_length(pending)
        current_size = window_length(window)
        total = previous_size + current_size
        should_join = False
        if total <= TARGET:
            should_join = True
        if window[0]["new_heading"] and previous_size >= MINIMUM:
            should_join = False
        if previous_size < MINIMUM or current_size < MINIMUM:
            should_join = True
        if pending[-1]["kind"] in ("heading", "label"):
            should_join = True
        if total > MAXIMUM:
            should_join = False

        if should_join:
            for item in window:
                pending.append(item)
        else:
            result.append(pending)
            pending = []
            pending.extend(window)
    if pending:
        result.append(pending)
    return result


def balance_ends(windows):
    result = []
    for window in windows:
        if not result:
            result.append(list(window))
            continue
        previous = result[-1]
        if window_length(window) >= MINIMUM and window_length(previous) >= MINIMUM:
            result.append(list(window))
            continue
        all_parts = previous + window
        if window_length(all_parts) <= MAXIMUM:
            result[-1] = all_parts
            continue
        position = find_balanced_position(all_parts, len(previous))
        result[-1] = all_parts[:position]
        result.append(all_parts[position:])
    return result


def find_balanced_position(parts, default):
    selected = default
    best = None
    for split in range(1, len(parts)):
        left = window_length(parts[:split])
        right = window_length(parts[split:])
        if left > MAXIMUM or right > MAXIMUM:
            continue
        if left < MINIMUM or right < MINIMUM:
            continue
        grade = parts[split - 1]["priority"]
        distance = abs(left - right)
        cost = distance - 25 * grade
        if best is None or cost < best:
            selected = split
            best = cost
    return selected


def check_windows(windows, text):
    if not windows:
        raise ValueError("文档缺少正文")
    number = 0
    offset = 0
    for window in windows:
        if not window:
            raise RuntimeError("出现空段落")
        if window_length(window) > MAXIMUM:
            raise RuntimeError("段落超过长度限制")
        for part in window:
            number += 1
            if number != part["number"]:
                raise RuntimeError("句子顺序不一致")
            if part["start"] != offset:
                raise RuntimeError("段落原文不连续")
            offset = part["end"]
    if offset != len(text):
        raise RuntimeError("段落原文不完整")


def make_spans(windows):
    result = []
    for index, window in enumerate(windows, start=1):
        span = {}
        span["index"] = index
        span["core_start"] = window[0]["start"]
        span["end"] = window[-1]["end"]
        span["row_start"] = window[0]["row"]
        span["row_end"] = window[-1]["row"]
        span["section_start"] = window[0]["section"]
        span["section_end"] = window[-1]["section"]
        span["sentence_start"] = window[0]["sentence"]
        span["sentence_end"] = window[-1]["sentence"]
        span["piece_count"] = len(window)
        span["heading"] = window[0]["new_heading"]
        result.append(span)
    return result


def add_prefixes(spans, parts, text):
    result = []
    for old in spans:
        item = dict(old)
        core = item["core_start"]
        prefix = core
        if core and not item["heading"]:
            lower = max(0, core - PREFIX_LIMIT)
            beginnings = []
            for part in parts:
                if part["start"] < lower:
                    continue
                if part["start"] >= core:
                    break
                if part["first_in_row"] or part["piece"] == 1:
                    beginnings.append(part["start"])
            if beginnings:
                prefix = beginnings[0]
            else:
                prefix = lower
                for offset in range(lower, core):
                    if text[offset] in "，、：,:\t ":
                        if offset + 1 <= core - 40:
                            prefix = offset + 1
                        break
        item["start"] = prefix
        item["overlap"] = core - prefix
        result.append(item)
    return result


def attach_content(spans, source):
    text = source["text"]
    result = []
    for span in spans:
        item = {}
        item["index"] = span["index"]
        item["content"] = text[span["start"]:span["end"]]
        item["previous"] = text[max(0, span["start"] - NEARBY):span["start"]]
        item["following"] = text[span["end"]:span["end"] + NEARBY]
        item["span"] = dict(span)
        result.append(item)
    return result


def matching_rows(rows, start, end):
    result = []
    for row in rows:
        if row["end"] <= start:
            continue
        if row["start"] >= end:
            break
        result.append(row)
    return result


def collect_pages(rows):
    values = []
    for row in rows:
        value = row["page"]
        if value is not None and value not in values:
            values.append(value)
    return values


def collect_tables(rows):
    values = []
    for row in rows:
        if row["table"] is None:
            continue
        entry = {"table": row["table"], "row": row["table_row"]}
        if entry not in values:
            values.append(entry)
    return values


def collect_headings(rows, first_row):
    main = []
    names = []
    for row in rows:
        if row["number"] == first_row:
            main = row["path"]
        if row["number"] >= first_row and row["type"] == "heading":
            name = row["search"][:120]
            if name not in names:
                names.append(name)
    return main, names


def attach_metadata(slices, source):
    result = []
    for old in slices:
        span = old["span"]
        found = matching_rows(source["rows"], span["start"], span["end"])
        if not found:
            raise RuntimeError("片段缺少来源")
        pages = collect_pages(found)
        tables = collect_tables(found)
        path, names = collect_headings(found, span["row_start"])
        metadata = {}
        metadata["format"] = source["format"]
        metadata["title"] = source["title"]
        metadata["pages"] = pages
        metadata["page_start"] = pages[0] if pages else None
        metadata["page_end"] = pages[-1] if pages else None
        metadata["tables"] = tables
        metadata["heading_path"] = path
        metadata["headings"] = names
        metadata["block_start"] = found[0]["block"]
        metadata["block_end"] = found[-1]["block"]
        metadata["line_start"] = found[0]["line"]
        metadata["line_end"] = found[-1]["line"]
        metadata["offsets"] = dict(span)
        metadata["characters"] = len(old["content"])
        metadata["total_chunks"] = len(slices)
        item = dict(old)
        item["metadata"] = json.loads(json.dumps(metadata, ensure_ascii=False))
        result.append(item)
    return result


def check_chunks(chunks, source):
    rebuilt = []
    for number, chunk in enumerate(chunks, start=1):
        metadata = chunk["metadata"]
        span = metadata["offsets"]
        if chunk["index"] != number or span["index"] != number:
            raise RuntimeError("片段编号无效")
        if not chunk["content"].strip():
            raise RuntimeError("片段缺少文字")
        if len(chunk["content"]) > MAXIMUM + PREFIX_LIMIT:
            raise RuntimeError("片段长度无效")
        if not 0 <= span["overlap"] <= PREFIX_LIMIT:
            raise RuntimeError("片段重叠范围无效")
        if chunk["content"] != source["text"][span["start"]:span["end"]]:
            raise RuntimeError("原文内容不一致")
        rebuilt.append(chunk["content"][span["overlap"]:])
    if "".join(rebuilt) != source["text"]:
        raise RuntimeError("片段原文缺失")
