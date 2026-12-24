import re

from .sentences import (
    collect_endings,
    gather_marks,
    make_spans,
    remove_number_marks,
    remove_shortcuts,
)


NUMBER = re.compile(
    r"(?<![\d.．])(?:[+\-－＋−](?!\s))?"
    r"(?:\d{1,3}(?:[,，]\d{3})+|\d+)(?:[.．]\d+)?"
)
UNIT = re.compile(
    r"[ \t]*(?P<unit>亿元|万元|美元|人民币|元/件|元|公斤|千克|毫克|克|吨|磅|"
    r"平方米|平方公里|平方厘米|立方米|千米|公里|厘米|毫米|米|毫升|升|"
    r"摄氏度|摄氏|华氏度|度|千瓦时|千瓦|瓦|小时|分钟|秒钟|秒|"
    r"个月|季度|周年|年|月|日|周|天|个|件|台|人次|人|次|套|箱|份|页|倍|"
    r"％|%|‰|℃|℉|°C|°F|"
    r"(?:GB|MB|KB|TB|ms|ml|kg|mg|g|km|cm|mm|m|kWh|kW|Hz|MHz|GHz|L)"
    r"(?:[23²³])?(?![A-Za-z]))",
    re.I,
)
DATE = re.compile(
    r"(?<!\d)(?:"
    r"\d{4}[ \t]*年(?:[ \t]*\d{1,2}[ \t]*月(?:[ \t]*\d{1,2}[ \t]*[日号])?)?"
    r"|\d{1,2}[ \t]*月[ \t]*\d{1,2}[ \t]*[日号]"
    r"|\d{4}[-/.－／．]\d{1,2}[-/.－／．]\d{1,2}(?!\d)"
    r"|[〇零一二三四五六七八九]{4}年(?:[一二三四五六七八九十]{1,3}月"
    r"(?:[一二三四五六七八九十]{1,3}[日号])?)?"
    r")"
)


def blank_locator():
    return {
        "catalog": [],
        "paragraphs": [],
        "sentences": [],
        "overlap": {},
        "numbers": [],
        "units": [],
        "dates": [],
        "terms": [],
    }


def confirm_span(source, item):
    offsets = item["metadata"]["offsets"]
    begin = offsets["start"]
    middle = offsets["core_start"]
    end = offsets["end"]
    if not 0 <= begin <= middle < end <= len(source["text"]):
        raise ValueError("片段范围超出原文")
    if middle - begin != offsets["overlap"]:
        raise ValueError("片段前文长度不符")
    if len(item["content"]) != end - begin:
        raise ValueError("片段长度不符")
    position = source["text"].rfind(item["content"], begin, end)
    if position != begin:
        raise ValueError("片段起点不符")
    return offsets


def scan_rows_backward(source, span):
    result = []
    for row in reversed(source["rows"]):
        if row["end"] <= span["start"]:
            break
        if row["prefix_start"] >= span["end"]:
            continue
        start = row["start"]
        end = row["end"]
        value = row["value"]
        if source["text"].rfind(value, start, end) != start:
            raise ValueError("段落起点不符")
        result.append(row)
    result.reverse()
    if not result:
        raise ValueError("缺少对应的原文行")
    return result


def locate_heading(source, row):
    reverse = []
    previous = None
    for title in reversed(source["outline"]):
        if title["line"] > row["number"]:
            continue
        if previous is not None and title["level"] >= previous:
            continue
        reverse.append(title["name"])
        previous = title["level"]
        if previous == 1:
            break
    reverse.reverse()
    if not reverse and row["path"]:
        reverse = list(row["path"])
    return reverse


def position_record(span, start, end, row):
    first = max(span["start"], start)
    stop = min(span["end"], end)
    if stop <= first:
        raise ValueError("定位区间为空")
    result = {}
    result["start"] = first
    result["end"] = stop
    result["local_start"] = first - span["start"]
    result["local_end"] = stop - span["start"]
    result["section"] = row["section"]
    result["page"] = row["page"]
    result["overlap"] = first < span["core_start"]
    return result


def paragraph_positions(span, rows):
    result = []
    for row in rows:
        entry = position_record(span, row["prefix_start"], row["end"], row)
        entry["block"] = row["block"]
        entry["line"] = row["line"]
        entry["number"] = row["number"]
        entry["table"] = row["table"]
        entry["table_row"] = row["table_row"]
        entry["type"] = row["type"]
        entry["continued"] = entry["start"] > row["start"]
        entry["continues"] = entry["end"] < row["end"]
        result.append(entry)
    return result


def sentences_in_row(row):
    text = row["value"]
    marks = gather_marks(text)
    marks = remove_number_marks(marks, text)
    marks = remove_shortcuts(marks, text)
    ends = collect_endings(marks, text)
    return make_spans(ends, row)


def sentence_positions(span, rows):
    result = []
    first_core = None
    for row in rows:
        for sentence in sentences_in_row(row):
            if sentence["end"] <= span["start"]:
                continue
            if sentence["start"] >= span["end"]:
                break
            entry = position_record(span, sentence["start"], sentence["end"], row)
            entry["row"] = row["number"]
            entry["continued"] = entry["start"] > sentence["start"]
            entry["continues"] = entry["end"] < sentence["end"]
            if first_core is None and entry["end"] > span["core_start"]:
                first_core = len(result)
            result.append(entry)

    if first_core is None:
        raise ValueError("缺少正文句子")
    for index, entry in enumerate(result):
        entry["number"] = span["sentence_start"] + index - first_core
    if result[-1]["number"] != span["sentence_end"]:
        raise ValueError("句子编号不符")
    return result


def check_coverage(entries, span, source, item):
    cursor = span["start"]
    for entry in entries:
        if cursor != entry["start"]:
            raise ValueError("定位区间不连续")
        left = entry["local_start"]
        right = entry["local_end"]
        fragment = item["content"][left:right]
        if fragment != source["text"][cursor:entry["end"]]:
            raise ValueError("定位与正文不符")
        cursor = entry["end"]
    if cursor != span["end"]:
        raise ValueError("定位未覆盖完整片段")


def section_card(source, row, span):
    path = locate_heading(source, row)
    card = {}
    card["section"] = row["section"]
    card["path"] = path
    card["heading"] = path[-1] if path else ""
    card["pages"] = []
    card["tables"] = []
    card["start"] = max(span["start"], row["prefix_start"])
    card["end"] = min(span["end"], row["end"])
    card["block_start"] = row["block"]
    card["block_end"] = row["block"]
    return card


def catalog_cards(source, span, rows):
    cards = []
    for row in rows:
        if not cards or row["section"] != cards[-1]["section"]:
            cards.append(section_card(source, row, span))
        card = cards[-1]
        card["end"] = min(span["end"], row["end"])
        card["block_end"] = row["block"]
        if row["page"] is not None and row["page"] not in card["pages"]:
            card["pages"].append(row["page"])
        if row["table"] is not None:
            item = {"table": row["table"], "row": row["table_row"]}
            if item not in card["tables"]:
                card["tables"].append(item)
    for card in cards:
        card["local_start"] = card["start"] - span["start"]
        card["local_end"] = card["end"] - span["start"]
        card["overlap"] = card["start"] < span["core_start"]
    return cards


def overlap_area(span, paragraphs, sentences):
    result = {}
    result["start"] = span["start"]
    result["end"] = span["core_start"]
    result["characters"] = result["end"] - result["start"]
    result["paragraphs"] = []
    result["sentences"] = []
    result["pages"] = []
    for paragraph in paragraphs:
        if not paragraph["overlap"]:
            continue
        result["paragraphs"].append(paragraph["number"])
        page = paragraph["page"]
        if page is not None and page not in result["pages"]:
            result["pages"].append(page)
    for sentence in sentences:
        if sentence["overlap"]:
            result["sentences"].append(sentence["number"])
    return result


def confirm_overlap(area, item, previous):
    length = area["characters"]
    area["previous_index"] = None
    area["previous_start"] = None
    area["previous_end"] = None
    if not length or previous is None:
        return
    if previous["index"] + 1 != item["index"]:
        raise ValueError("相邻片段序号不一致")
    prior = previous["metadata"]["offsets"]
    if prior["end"] != area["end"]:
        raise ValueError("相邻片段边界不一致")
    offset = area["start"] - prior["start"]
    if offset < 0:
        raise ValueError("前文超出相邻段落")
    value = item["content"][:length]
    if previous["content"].rfind(value) != offset:
        raise ValueError("重叠文字不一致")
    if previous["content"][offset:] != value:
        raise ValueError("重叠范围不一致")
    area["previous_index"] = previous["index"]
    area["previous_start"] = offset
    area["previous_end"] = offset + length


def record_hit(item, source, span, rows, left, right):
    begin = span["start"] + left
    end = span["start"] + right
    value = item["content"][left:right]
    if not value or source["text"].rfind(value, begin, end) != begin:
        raise ValueError("词条无法定位")
    for row in reversed(rows):
        if row["prefix_start"] <= begin < row["end"]:
            entry = position_record(span, begin, end, row)
            entry["text"] = value
            return entry
    raise ValueError("词条缺少原文行")


def number_positions(item, source, span, rows):
    numbers = []
    quantities = []
    text = item["content"]
    for match in NUMBER.finditer(text):
        first = match.start()
        stop = match.end()
        if first == 0 and span["start"]:
            if source["text"][span["start"] - 1].isdigit():
                continue
        if stop == len(text) and span["end"] < len(source["text"]):
            if source["text"][span["end"]].isdigit():
                continue
        number = record_hit(item, source, span, rows, first, stop)
        numbers.append(number)
        unit = UNIT.match(text, stop)
        if unit is None:
            continue
        quantity = record_hit(item, source, span, rows, first, unit.end())
        quantity["unit"] = unit.group("unit")
        quantity["number"] = match.group()
        quantities.append(quantity)
    return numbers, quantities


def date_positions(item, source, span, rows):
    result = []
    for match in DATE.finditer(item["content"]):
        left = match.start()
        right = match.end()
        entry = record_hit(item, source, span, rows, left, right)
        result.append(entry)
    return result


def collect_terms(item):
    terms = []
    metadata = item["metadata"]
    for term in metadata.get("terms", []):
        if term and term not in terms:
            terms.append(term)
    for term in metadata.get("document_terms", []):
        if term and term not in terms and term in item["content"]:
            terms.append(term)
    return terms


def term_positions(item, source, span, rows):
    result = []
    for term in collect_terms(item):
        upper = len(item["content"])
        while upper >= len(term):
            offset = item["content"].rfind(term, 0, upper)
            if offset < 0:
                break
            stop = offset + len(term)
            entry = record_hit(item, source, span, rows, offset, stop)
            result.append(entry)
            upper = stop - 1
    result.sort(key=lambda entry: (entry["start"], entry["end"]))
    return result


def attach_locator(source, item, run, previous=None):
    locator = blank_locator()
    try:
        span = confirm_span(source, item)
        rows = scan_rows_backward(source, span)
        paragraphs = paragraph_positions(span, rows)
        check_coverage(paragraphs, span, source, item)
        run.tool("核对段落位置", f'片段 {item["index"]}', f"{len(paragraphs)} 行")

        sentences = sentence_positions(span, rows)
        check_coverage(sentences, span, source, item)
        run.tool("核对句子位置", f'片段 {item["index"]}', f"{len(sentences)} 句")

        cards = catalog_cards(source, span, rows)
        check_coverage(cards, span, source, item)
        locator["catalog"] = cards
        locator["paragraphs"] = paragraphs
        locator["sentences"] = sentences
        locator["overlap"] = overlap_area(span, paragraphs, sentences)
        confirm_overlap(locator["overlap"], item, previous)
        run.tool("核对层级目录", f'片段 {item["index"]}', f"{len(cards)} 节")

        numbers, quantities = number_positions(item, source, span, rows)
        locator["numbers"] = numbers
        locator["units"] = quantities
        locator["dates"] = date_positions(item, source, span, rows)
        locator["terms"] = term_positions(item, source, span, rows)
        count = len(numbers) + len(quantities) + len(locator["dates"]) + len(locator["terms"])
        run.tool("标记检索词与数值", f'片段 {item["index"]}', f"{count} 处")
    except Exception as error:
        run.warn(f'片段 {item["index"]} 缺少部分位置资料 ' + type(error).__name__)
    item["metadata"]["locator"] = locator
