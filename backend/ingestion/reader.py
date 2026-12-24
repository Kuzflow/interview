from io import BytesIO
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn
from pypdf import PdfReader


def read_document(filename, data, run):
    extension = Path(filename).suffix.lower()
    if extension == ".docx":
        result = read_word(data, run)
    elif extension == ".pdf":
        result = read_pdf(data, run)
    else:
        raise ValueError("仅支持 DOCX 和 PDF")

    usable = False
    for record in result["blocks"]:
        for letter in record["text"]:
            if letter.isprintable() and not letter.isspace() and letter != "\ufffd":
                usable = True
                break
        if usable:
            break
    if not usable:
        if extension == ".pdf":
            raise ValueError("未提取到文字，请上传文字型 PDF")
        raise ValueError("Word 文档无可读取的文字")
    return result


def read_word(data, run):
    try:
        info = word_properties(data)
        run.tool("读取 Word 属性", f"{len(data)} 字节", f'{info["paragraphs"]} 段')
        styles = word_styles(data)
        run.tool("读取段落样式", "Word", f"{len(styles)} 个样式")
        paragraphs = word_paragraphs(data)
        run.tool("读取 Word 段落", "正文", f"{len(paragraphs)} 段")
        tables = word_tables(data)
        run.tool("读取 Word 表格", "正文", f"{len(tables)} 张表")
        ordered = word_order(data, paragraphs, tables, styles)
        run.tool("核对正文顺序", "Word", f"{len(ordered)} 个区段")
    except Exception as error:
        run.warn("Word 解析失败 " + type(error).__name__)
        raise ValueError("Word 文档损坏或无法读取") from error

    blocks = []
    for entry in ordered:
        if entry["type"] == "paragraph":
            block = new_block(len(blocks) + 1, entry["text"])
            block["style"] = entry["style"]
            block["level"] = entry["level"]
            if block["level"] > 0:
                block["kind"] = "heading"
            blocks.append(block)
        if entry["type"] == "table":
            for row in entry["rows"]:
                block = new_block(len(blocks) + 1, row["text"])
                block["kind"] = "row"
                block["table"] = entry["number"]
                block["row"] = row["number"]
                blocks.append(block)

    result = {}
    result["format"] = "docx"
    result["pages"] = None
    result["blocks"] = blocks
    result["tables"] = len(tables)
    result["title"] = info["title"]
    return result


def new_block(index, text):
    block = {}
    block["index"] = index
    block["text"] = text
    block["page"] = None
    block["table"] = None
    block["row"] = None
    block["kind"] = "paragraph"
    block["style"] = ""
    block["level"] = 0
    return block


def word_properties(data):
    document = Document(BytesIO(data))
    result = {}
    result["title"] = ""
    try:
        title = document.core_properties.title
        if isinstance(title, str):
            result["title"] = title.strip()[:160]
    except (AttributeError, KeyError, ValueError):
        result["title"] = ""
    result["paragraphs"] = len(document.paragraphs)
    return result


def word_styles(data):
    document = Document(BytesIO(data))
    styles = {}
    for style in document.styles:
        identifier = style.style_id
        if not identifier:
            continue
        name = style.name or identifier
        converted = name.lower().replace(" ", "")
        level = 0
        for i in range(1, 10):
            if converted == "heading" + str(i):
                level = i
            if converted == "标题" + str(i):
                level = i
        if converted in ("title", "文档标题"):
            level = 1
        styles[identifier] = {"name": name, "level": level}
    return styles


def word_paragraphs(data):
    document = Document(BytesIO(data))
    paragraphs = []
    for index, paragraph in enumerate(document.paragraphs, start=1):
        text = paragraph.text or ""
        style_id = ""
        level = 0
        props = paragraph._p.find(qn("w:pPr"))
        if props is not None:
            style = props.find(qn("w:pStyle"))
            if style is not None:
                style_id = style.get(qn("w:val"), "")
            outline = props.find(qn("w:outlineLvl"))
            if outline is not None:
                value = outline.get(qn("w:val"), "")
                if value in ("0", "1", "2", "3", "4", "5", "6", "7", "8"):
                    level = int(value) + 1
        paragraphs.append({
            "number": index,
            "style_id": style_id,
            "text": text,
            "level": level,
        })
    return paragraphs


def xml_lines(container):
    parts = []
    current = []
    for child in container.iter():
        if child.tag == qn("w:p"):
            if current:
                parts.append("".join(current))
            current = []
        elif child.tag == qn("w:t") and child.text:
            current.append(child.text)
        elif child.tag == qn("w:tab"):
            current.append("\t")
        elif child.tag in (qn("w:br"), qn("w:cr")):
            current.append("\n")
    if current:
        parts.append("".join(current))
    return parts


def read_table_rows(container):
    rows = []
    for row_number, row in enumerate(container.findall(qn("w:tr")), start=1):
        columns = []
        for cell in row.findall(qn("w:tc")):
            lines = xml_lines(cell)
            value = "\n".join(lines)
            columns.append(value)
        rows.append({"number": row_number, "text": "\t".join(columns)})
    return rows


def word_tables(data):
    document = Document(BytesIO(data))
    tables = []
    for number, table in enumerate(document.tables, start=1):
        entry = {}
        entry["number"] = number
        entry["type"] = "table"
        entry["rows"] = read_table_rows(table._tbl)
        tables.append(entry)
    return tables


def word_order(data, paragraphs, tables, styles):
    document = Document(BytesIO(data))
    ordered = []
    paragraph_number = 0
    table_number = 0
    for child in document.element.body:
        if child.tag == qn("w:p"):
            paragraph_number += 1
            matching = None
            for paragraph in paragraphs:
                if paragraph["number"] == paragraph_number:
                    matching = paragraph
                    break
            if matching is None:
                matching = {}
                matching["style_id"] = ""
                matching["level"] = 0
                matching["text"] = "\n".join(xml_lines(child))
            properties = styles.get(matching["style_id"], {})
            level = matching["level"] or properties.get("level", 0)
            text = matching["text"]
            if not text.strip():
                text = "\n".join(xml_lines(child))
            ordered.append({
                "type": "paragraph",
                "style": properties.get("name", ""),
                "level": level,
                "text": text,
            })
        elif child.tag == qn("w:tbl"):
            table_number += 1
            selected = None
            for table in tables:
                if table["number"] == table_number:
                    selected = table
                    break
            if selected is None:
                selected = {
                    "number": table_number,
                    "type": "table",
                    "rows": read_table_rows(child),
                }
            ordered.append(selected)
        elif child.tag in (qn("w:sdt"), qn("w:customXml"), qn("w:ins")):
            for text in xml_lines(child):
                ordered.append({
                    "type": "paragraph",
                    "style": "",
                    "level": 0,
                    "text": text,
                })
    return ordered


def pdf_properties(data):
    reader = PdfReader(BytesIO(data), strict=False)
    if reader.is_encrypted:
        raise ValueError("不支持加密 PDF")
    properties = {}
    properties["pages"] = len(reader.pages)
    properties["title"] = ""
    try:
        metadata = reader.metadata
        if metadata and isinstance(metadata.title, str):
            properties["title"] = metadata.title.strip()[:160]
    except Exception:
        properties["title"] = ""
    return properties


def page_sizes(data, run):
    reader = PdfReader(BytesIO(data), strict=False)
    result = []
    for number, page in enumerate(reader.pages, start=1):
        try:
            width = float(page.mediabox.width)
            height = float(page.mediabox.height)
            landscape = width > height
        except Exception:
            run.warn(f"第 {number} 页缺少版面信息")
            landscape = False
        result.append({"page": number, "landscape": landscape})
    return result


def pdf_texts(data, run):
    reader = PdfReader(BytesIO(data), strict=False)
    result = []
    for number, page in enumerate(reader.pages, start=1):
        try:
            content = page.extract_text() or ""
        except Exception as error:
            run.warn(f"第 {number} 页提取失败 " + type(error).__name__)
            content = ""
        result.append({"page": number, "text": content})
    return result


def pdf_layouts(data, sizes, texts, run):
    reader = PdfReader(BytesIO(data), strict=False)
    result = []
    for number, page in enumerate(reader.pages, start=1):
        use_layout = False
        for size in sizes:
            if number == size["page"] and size["landscape"]:
                use_layout = True
        for entry in texts:
            if number != entry["page"]:
                continue
            text = entry["text"]
            if "\ufffd" in text or not text.strip():
                use_layout = True
            if text.count("  ") > 5:
                use_layout = True
        if not use_layout:
            continue
        try:
            content = page.extract_text(extraction_mode="layout") or ""
        except Exception as error:
            run.warn(f"第 {number} 页版式读取失败 " + type(error).__name__)
            content = ""
        result.append({"page": number, "text": content})
    return result


def readable_letters(text):
    count = 0
    for letter in text:
        if letter.isspace():
            continue
        if letter == "\ufffd":
            continue
        if not letter.isprintable():
            continue
        count += 1
    return count


def choose_page(number, texts, layouts):
    original = ""
    alternative = ""
    for page in texts:
        if page["page"] == number:
            original = page["text"]
    for page in layouts:
        if page["page"] == number:
            alternative = page["text"]
    original_count = readable_letters(original)
    layout_count = readable_letters(alternative)
    if layout_count > original_count:
        return alternative
    return original


def read_pdf(data, run):
    try:
        info = pdf_properties(data)
        run.tool("读取 PDF 属性", f"{len(data)} 字节", f'{info["pages"]} 页')
        sizes = page_sizes(data, run)
        run.tool("读取页面大小", "PDF", f"{len(sizes)} 页")
        texts = pdf_texts(data, run)
        run.tool("提取页面文本", "PDF", f"{len(texts)} 页")
        layouts = pdf_layouts(data, sizes, texts, run)
        run.tool("复核页面版式", "PDF", f"{len(layouts)} 页")
    except Exception as error:
        run.warn("PDF 解析失败 " + type(error).__name__)
        if isinstance(error, ValueError) and str(error) == "不支持加密 PDF":
            raise
        raise ValueError("PDF 损坏或无法读取") from error

    blocks = []
    for number in range(1, info["pages"] + 1):
        content = choose_page(number, texts, layouts)
        if readable_letters(content) == 0:
            run.warn(f"第 {number} 页没有提取到文字")
            continue
        block = new_block(len(blocks) + 1, content)
        block["page"] = number
        block["kind"] = "page"
        blocks.append(block)
    result = {}
    result["format"] = "pdf"
    result["title"] = info["title"]
    result["pages"] = info["pages"]
    result["blocks"] = blocks
    result["tables"] = 0
    return result
