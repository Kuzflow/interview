import re


MAX_PART = 360
MIN_PART = 120
IDEAL_PART = 262


def split_sentences(source, run):
    sentences = []
    for row in source["rows"]:
        marks = gather_marks(row["value"])
        marks = remove_number_marks(marks, row["value"])
        marks = remove_shortcuts(marks, row["value"])
        marks = collect_endings(marks, row["value"])
        spans = make_spans(marks, row)
        sentences.extend(spans)
    run.tool("登记句子边界", f'{len(source["rows"])} 行', f"{len(sentences)} 句")
    check_intervals(sentences, source["text"])

    for number, sentence in enumerate(sentences, start=1):
        sentence["sentence"] = number
    parts = split_long_sentences(sentences, source["text"])
    run.tool("划分长句", f"{len(sentences)} 句", f"{len(parts)} 个单元")
    check_intervals(parts, source["text"])

    numbered = []
    for index, part in enumerate(parts, start=1):
        value = dict(part)
        value["number"] = index
        value["length"] = part["end"] - part["start"]
        numbered.append(value)
    parts = annotate_starts(numbered)
    parts = annotate_endings(parts)
    run.tool("标记分段位置", f"{len(parts)} 个单元", f"{len(parts)} 个位置")
    return parts


def gather_marks(value):
    marks = []
    for index, ch in enumerate(value):
        if ch in ("。", "！", "？", "!", "?", ".", "；", ";", "…", "｡"):
            marks.append(index)
    return marks


def remove_number_marks(marks, value):
    result = []
    for index in marks:
        if value[index] != ".":
            result.append(index)
            continue
        before = value[index - 1] if index > 0 else ""
        after = value[index + 1] if index + 1 < len(value) else ""
        if before.isdigit() and after.isdigit():
            continue
        if before.isascii() and after.isascii() and before.isalnum() and after.isalnum():
            continue
        if index <= 3 and value[:index].isdigit() and after.isspace():
            continue
        result.append(index)
    return result


def remove_shortcuts(marks, value):
    result = []
    for index in marks:
        if value[index] != ".":
            result.append(index)
            continue
        left = value[max(0, index - 10):index].lower()
        if re.search(r"\b(mr|mrs|ms|dr|prof|jr|sr|fig|e\.g|i\.e|no|vs)$", left):
            continue
        if re.search(r"\b[a-z]$", left) and index + 1 < len(value):
            continue
        result.append(index)
    return result


def collect_endings(marks, value):
    closers = "”’》〉」』）)]】\"'…！？!?。.;；"
    result = []
    used = 0
    for index in marks:
        if index < used:
            continue
        offset = index + 1
        while offset < len(value):
            if value[offset] in closers:
                offset += 1
            else:
                break
        while offset < len(value) and value[offset].isspace():
            offset += 1
        result.append(offset)
        used = offset
    if not result or result[-1] < len(value):
        result.append(len(value))
    return result


def make_spans(end_offsets, row):
    result = []
    start = row["prefix_start"]
    for offset in end_offsets:
        end = row["start"] + offset
        if start >= end:
            continue
        part = {}
        part["start"] = start
        part["end"] = end
        part["row"] = row["number"]
        part["page"] = row["page"]
        part["table"] = row["table"]
        part["section"] = row["section"]
        part["kind"] = row["type"]
        part["first_in_row"] = len(result) == 0
        part["last_in_row"] = offset == len(row["value"])
        result.append(part)
        start = end
    return result


def check_intervals(parts, text):
    offset = 0
    for part in parts:
        if part["start"] != offset:
            raise RuntimeError("句子起点不连续")
        if part["end"] <= part["start"]:
            raise RuntimeError("句子长度无效")
        if not text[part["start"]:part["end"]].strip():
            raise RuntimeError("句子缺少有效文本")
        offset = part["end"]
    if offset != len(text):
        raise RuntimeError("句子范围不完整")


def split_long_sentences(sentences, text):
    result = []
    for sentence in sentences:
        size = sentence["end"] - sentence["start"]
        if size <= MAX_PART:
            item = dict(sentence)
            item["piece"] = 1
            item["last_piece"] = True
            result.append(item)
            continue

        start = sentence["start"]
        stop = sentence["end"]
        count = 0
        while stop - start > MAX_PART:
            selection = find_break(text, start, stop)
            if selection <= start or selection >= stop:
                raise RuntimeError("长句边界无效")
            count += 1
            item = dict(sentence)
            item["piece"] = count
            item["start"] = start
            item["end"] = selection
            item["first_in_row"] = sentence["first_in_row"] and count == 1
            item["last_in_row"] = False
            item["last_piece"] = False
            result.append(item)
            start = selection

        tail = dict(sentence)
        tail["start"] = start
        tail["first_in_row"] = False
        tail["piece"] = count + 1
        tail["last_piece"] = True
        result.append(tail)
    return result


def find_break(text, start, stop):
    high = min(start + MAX_PART, stop - MIN_PART)
    low = start + MIN_PART
    candidates = []
    for offset in range(low, high + 1):
        character = text[offset - 1]
        left = text[offset - 2]
        right = text[offset]
        grade = 0
        if character in "，、：；。！？":
            grade = 5
        elif character in ",:;.!?" and not (left.isdigit() and right.isdigit()):
            grade = 4
        elif character == "\t":
            grade = 4
        elif character.isspace():
            grade = 3
        elif character in "—/】）》":
            grade = 2
        if grade:
            record = {}
            record["offset"] = offset
            record["grade"] = grade
            record["distance"] = abs(offset - start - IDEAL_PART)
            candidates.append(record)

    selected = min(start + IDEAL_PART, high)
    best_score = None
    for candidate in candidates:
        score = candidate["grade"] * 48 - candidate["distance"]
        if best_score is None or score > best_score:
            best_score = score
            selected = candidate["offset"]
    return selected


def annotate_starts(parts):
    result = []
    previous = None
    for old in parts:
        part = dict(old)
        part["new_section"] = previous is None or previous["section"] != part["section"]
        part["new_page"] = previous is None or previous["page"] != part["page"]
        part["new_table"] = previous is None or previous["table"] != part["table"]
        part["new_heading"] = part["kind"] == "heading" and part["first_in_row"]
        result.append(part)
        previous = part
    return result


def annotate_endings(parts):
    result = []
    for position, old in enumerate(parts):
        part = dict(old)
        priority = 1
        if part["last_piece"]:
            priority = 2
        if part["last_in_row"]:
            priority = 3
        if position + 1 == len(parts):
            priority = 9
        else:
            following = parts[position + 1]
            if following["new_section"]:
                priority = 5
            if following["new_table"]:
                priority = 6
            if following["new_page"]:
                priority = 7
            if following["new_heading"]:
                priority = 8
            if part["kind"] == "heading" and not following["new_heading"]:
                priority = 0
            if part["kind"] == "label" and not following["new_section"]:
                priority = 0
        part["priority"] = priority
        result.append(part)
    return result
