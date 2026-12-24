import json
import re
import unicodedata


def prepare_text(document, run):
    blocks = fix_newlines(document["blocks"])
    run.tool("统一换行", "文件正文", f"{len(blocks)} 个区段")
    blocks = strip_controls(blocks)
    run.tool("清理控制字符", "文件正文", f"{len(blocks)} 个区段")
    rows = split_rows(blocks)
    run.tool("登记文本行", "文件正文", f"{len(rows)} 行")
    rows = label_empty_rows(rows)
    rows = compact_rows(rows)
    if not rows:
        raise ValueError("未找到可读取的文字")

    rows = make_search_rows(rows)
    rows = count_characters(rows)
    rows = identify_labels(rows)
    rows = assign_headings(rows)
    rows = assign_sections(rows)
    run.tool("标记段落类型", "标题、列表与正文", f"{len(rows)} 行")
    text = build_source(rows)
    if not text.strip():
        raise ValueError("未找到可读取的文字")
    rows = locate_rows(rows, text)
    validate_rows(rows, text)
    run.tool("核对原文位置", f"{len(rows)} 行", f"{len(text)} 字符")

    result = {}
    result["text"] = text
    result["rows"] = rows
    result["outline"] = build_outline(rows)
    result["format"] = document["format"]
    result["pages"] = document["pages"]
    result["title"] = safe_title(document["title"])
    result["tables"] = document["tables"]
    if not result["title"] and result["outline"]:
        result["title"] = result["outline"][0]["name"]
    return result


def safe_title(value):
    output = ""
    for ch in value:
        if ch.isprintable():
            output += ch
        elif ch.isspace():
            output += " "
    return output.strip()[:160]


def fix_newlines(blocks):
    result = []
    for old in blocks:
        item = dict(old)
        value = item["text"]
        value = value.replace("\r\n", "\n")
        value = value.replace("\r", "\n")
        value = value.replace("\u2028", "\n")
        value = value.replace("\u2029", "\n\n")
        value = value.replace("\f", "\n")
        value = value.replace("\v", "\n")
        item["text"] = value
        result.append(item)
    return result


def strip_controls(blocks):
    result = []
    invisible = ("\u200b", "\ufeff", "\u2060", "\u00ad")
    for old in blocks:
        item = dict(old)
        value = []
        for character in old["text"]:
            if character in ("\n", "\t"):
                value.append(character)
                continue
            if character in invisible:
                continue
            if unicodedata.category(character) in ("Cc", "Cs"):
                continue
            value.append(character)
        item["text"] = "".join(value)
        result.append(item)
    return result


def split_rows(blocks):
    rows = []
    for block in blocks:
        lines = block["text"].split("\n")
        for number, line in enumerate(lines, start=1):
            entry = {}
            entry["value"] = line
            entry["block"] = block["index"]
            entry["line"] = number
            entry["page"] = block["page"]
            entry["table"] = block["table"]
            entry["table_row"] = block["row"]
            entry["block_type"] = block["kind"]
            entry["style"] = block["style"]
            entry["level"] = block["level"]
            rows.append(entry)
    return rows


def label_empty_rows(rows):
    result = []
    spaces = 0
    for old in rows:
        row = dict(old)
        row["blank_before"] = spaces
        row["empty"] = not bool(row["value"].strip())
        if row["empty"]:
            spaces += 1
        else:
            spaces = 0
        result.append(row)
    return result


def compact_rows(rows):
    result = []
    previous = None
    for old in rows:
        if old["empty"]:
            continue
        row = dict(old)
        value = row["value"]
        value = re.sub(r"[^\S\n]{17,}", " " * 16, value)
        row["value"] = value
        row["number"] = len(result) + 1
        row["separator"] = ""
        if previous is not None:
            row["separator"] = "\n"
            if row["blank_before"]:
                row["separator"] = "\n\n"
            if row["page"] != previous["page"]:
                row["separator"] = "\n\n"
            if row["table"] != previous["table"]:
                row["separator"] = "\n\n"
        result.append(row)
        previous = row
    return result


def make_search_rows(rows):
    result = []
    for old in rows:
        row = dict(old)
        key = unicodedata.normalize("NFKC", row["value"])
        key = key.replace("\u3000", " ")
        key = key.replace("\xa0", " ")
        key = key.replace("\t", " ")
        compact = []
        for word in key.split(" "):
            if word.strip():
                compact.append(word.strip())
        row["search"] = " ".join(compact)
        result.append(row)
    return result


def count_characters(rows):
    result = []
    for old in rows:
        row = dict(old)
        row["size"] = len(row["value"])
        row["visible"] = len(row["search"].replace(" ", ""))
        punctuation = 0
        digits = 0
        letters = 0
        for character in row["search"]:
            if character.isdigit():
                digits += 1
        for character in row["search"]:
            if character.isalpha():
                letters += 1
        for character in row["search"]:
            if unicodedata.category(character).startswith("P"):
                punctuation += 1
        row["digits"] = digits
        row["letters"] = letters
        row["punctuation"] = punctuation
        result.append(row)
    return result


def infer_heading(text):
    if re.match(r"^第[一二三四五六七八九十百千万零〇两0-9]+[卷篇部章]", text):
        return 1
    if re.match(r"^第[一二三四五六七八九十百千万零〇两0-9]+[节条款]", text):
        return 2
    if re.match(r"^[一二三四五六七八九十百]+[、.]", text):
        return 2
    if re.match(r"^\([一二三四五六七八九十百]+\)", text):
        return 3
    if re.match(r"^(chapter|part)\s+\d+\b", text, flags=re.I):
        return 1
    if re.match(r"^section\s+\d+\b", text, flags=re.I):
        return 2
    if re.match(r"^\d{1,3}(?:\.\d{1,3}){1,4}\s+\S", text):
        return 3
    if re.match(r"^#{1,6}\s+", text):
        return min(len(text) - len(text.lstrip("#")), 6)
    return 0


def identify_labels(rows):
    result = []
    for old in rows:
        row = dict(old)
        row["type"] = "body"
        text = row["search"]
        if row["block_type"] == "row":
            row["type"] = "table"
        elif row["level"]:
            row["type"] = "heading"
        else:
            if row["visible"] <= 70 and not text.endswith(("。", "！", "？", "!", "?")):
                row["level"] = infer_heading(text)
            if row["level"]:
                row["type"] = "heading"
            elif re.match(r"^(\(\d+\)|\d+[、.)]\s*|[-*•○●▪]\s*)", text):
                row["type"] = "list"
            elif row["digits"] > row["letters"] and row["digits"] >= 4:
                row["type"] = "numeric"
            elif row["visible"] <= 30 and text.endswith(":"):
                row["type"] = "label"
        result.append(row)
    return result


def assign_headings(rows):
    titles = {}
    result = []
    for old in rows:
        row = dict(old)
        if row["type"] == "heading":
            level = row["level"]
            for old_level in list(titles):
                if old_level >= level:
                    del titles[old_level]
            titles[level] = row["search"][:120]
        names = []
        for key in sorted(titles):
            names.append(titles[key])
        row["path"] = names
        result.append(row)
    return result


def assign_sections(rows):
    result = []
    previous = None
    section = 1
    for old in rows:
        row = dict(old)
        if previous is not None:
            turn = False
            if row["type"] == "heading":
                turn = True
            if row["page"] != previous["page"]:
                turn = True
            if row["table"] != previous["table"]:
                turn = True
            if row["blank_before"] > 0:
                turn = True
            if turn:
                section += 1
        row["section"] = section
        result.append(row)
        previous = row
    return result


def build_source(rows):
    parts = []
    for row in rows:
        parts.append(row["separator"])
        parts.append(row["value"])
    return "".join(parts)


def locate_rows(rows, text):
    next_position = 0
    result = []
    for old in rows:
        value = old["value"]
        start = text.find(value, next_position)
        if start < 0:
            raise RuntimeError("正文行定位失败")
        stop = start + len(value)
        row = dict(old)
        row["prefix_start"] = next_position
        row["start"] = start
        row["end"] = stop
        next_position = stop
        result.append(row)
    return result


def validate_rows(rows, text):
    checked = []
    position = 0
    for row in rows:
        if row["prefix_start"] != position:
            raise RuntimeError("正文位置不连续")
        if row["number"] != len(checked) + 1:
            raise RuntimeError("正文行序号无效")
        if text[position:row["start"]] != row["separator"]:
            raise RuntimeError("正文行间隔不一致")
        content = text[row["start"]:row["end"]]
        if not content.strip():
            raise RuntimeError("正文出现空行")
        if content != row["value"]:
            raise RuntimeError("正文行内容不一致")
        checked.append(row["separator"] + content)
        position = row["end"]
    if "".join(checked) != text:
        raise RuntimeError("正文行检查失败")


def build_outline(rows):
    entries = []
    for row in rows:
        if row["type"] == "heading":
            entry = {}
            entry["name"] = row["search"][:120]
            entry["level"] = row["level"]
            entry["line"] = row["number"]
            entry["page"] = row["page"]
            entry["offset"] = row["start"]
            entries.append(entry)
    return json.loads(json.dumps(entries, ensure_ascii=False))
