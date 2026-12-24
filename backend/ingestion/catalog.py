import re
import unicodedata


def ask(ai, run, name, value, limit, fallback):
    try:
        answer = ai.chat(name, value, max_tokens=limit)
    except (RuntimeError, ValueError, TimeoutError) as error:
        run.warn(f"{name} 未完成，采用原文摘录 " + type(error).__name__)
        return fallback
    if not isinstance(answer, str):
        run.warn(f"{name} 没有返回文本，采用原文摘录")
        return fallback
    clean = sanitize(answer)
    run.tool(name, f"{len(value)} 字符", f"{len(clean)} 字符")
    if not clean:
        run.warn(f"{name} 结果为空，采用原文摘录")
        return fallback
    return clean


def sanitize(value):
    text = value.replace("\r\n", "\n")
    text = text.replace("\r", "\n")
    cleaned = []
    for letter in text:
        if letter == "\n":
            cleaned.append(letter)
        elif letter.isspace():
            cleaned.append(" ")
        elif letter.isprintable():
            cleaned.append(letter)
    return "".join(cleaned).strip()


def as_single_line(value, limit):
    rows = []
    for row in value.split("\n"):
        row = row.strip()
        if row:
            rows.append(row)
    return " ".join(rows)[:limit].strip()


def remove_bullet(value):
    value = value.strip(" \t*•·#")
    value = re.sub(r"^[-+]\s+", "", value)
    value = re.sub(r"^\(\d{1,2}\)\s*", "", value)
    value = re.sub(r"^\d{1,2}[、)]\s*", "", value)
    value = re.sub(r"^\d{1,2}\.\s+", "", value)
    return value.strip(" **「」“”\"")


def unique_lines(value, count, limit):
    entries = []
    for row in value.splitlines():
        line = remove_bullet(row)
        if not line:
            continue
        line = line[:limit]
        if line in entries:
            continue
        entries.append(line)
        if len(entries) >= count:
            break
    return entries


def sample_document(source):
    text = source["text"]
    if len(text) <= 5200:
        return text
    sections = []
    start = text[:1300]
    sections.append(start)
    for fraction in (0.25, 0.5, 0.75):
        middle = int(len(text) * fraction)
        sample = text[middle - 450:middle + 450]
        sections.append(sample)
    tail = text[-1200:]
    sections.append(tail)
    return "\n……\n".join(sections)


def sample_outline(source):
    entries = []
    for heading in source["outline"]:
        name = heading["name"]
        if name not in entries:
            entries.append(name)
    if len(entries) > 14:
        entries = entries[:8] + entries[-6:]
    return "\n".join(entries)[:900]


def simple_summary(content):
    value = as_single_line(content, 380)
    if len(value) <= 240:
        return value
    stop = 240
    for index in range(120, 240):
        if value[index] in "。！？!?;；":
            stop = index + 1
    return value[:stop]


def collect_phrases(text):
    result = []
    for match in re.finditer(r"《([^《》\n]{1,45})》", text):
        result.append(match.group(1))
    for match in re.finditer(r"“([^“”\n]{1,32})”", text):
        result.append(match.group(1))
    for match in re.finditer(r"[A-Za-z][A-Za-z0-9_./\-]{1,40}", text):
        result.append(match.group().rstrip("./-"))
    for match in re.finditer(r"\d+(?:[./:\-]\d+)*(?:万元|亿元|元|年|月|天|次|%|％)?", text):
        result.append(match.group())
    for match in re.finditer(r"[\u3400-\u9fff]{2,14}", text):
        value = match.group()
        if len(value) <= 10:
            result.append(value)
    return result


def optional_terms(value, source, count):
    candidates = []
    for line in value.splitlines():
        for field in re.split(r"[,，、;；|]", line):
            term = remove_bullet(field)
            if term and len(term) <= 48:
                candidates.append(term)
    verified = []
    for word in candidates:
        if word not in source:
            continue
        if word not in verified:
            verified.append(word)
        if len(verified) >= count:
            break
    return verified


def arrange_terms(text, generated, references, count):
    selected = []
    for term in generated:
        if term in text and term not in selected:
            selected.append(term)
    for term in references:
        if term in text and term not in selected:
            selected.append(term)
    local = collect_phrases(text)
    for candidate in local:
        if len(selected) >= count:
            break
        if candidate not in selected and candidate.strip():
            selected.append(candidate)

    if not selected:
        selected.append(as_single_line(text, 40))
    return selected[:count]


def build_catalog(source, ai, run, tick):
    sample = sample_document(source)
    headings = sample_outline(source)
    title = source["title"]
    input_text = "标题\n" + title + "\n原文摘录\n" + sample
    overview = ask(ai, run, "ingest_overview", input_text, 480, simple_summary(sample))
    overview = as_single_line(overview, 440)
    tick()

    proposed = ask(ai, run, "ingest_vocabulary", sample, 400, "")
    generated_terms = optional_terms(proposed, sample, 18)
    vocabulary = arrange_terms(sample, generated_terms, [], 18)
    run.tool("确认文档检索词", f"{len(generated_terms)} 个候选词", f"{len(vocabulary)} 个词")
    tick()

    entry = []
    entry.append("概览\n" + overview)
    entry.append("目录\n" + headings)
    entry.append("原文摘录\n" + sample)
    catalog = ask(ai, run, "ingest_catalog", "\n\n".join(entry), 320, headings)
    topics = unique_lines(catalog, 6, 72)
    if not topics:
        topics.append(title or as_single_line(sample, 48))
    tick()

    result = {}
    result["overview"] = overview
    result["terms"] = vocabulary
    result["topics"] = topics
    result["title"] = title
    return result


def make_focus(catalog, chunk, ai, run):
    path = chunk["metadata"]["heading_path"]
    default = as_single_line(chunk["content"], 32)
    if path:
        default = path[-1]
    lines = []
    lines.append("目录")
    lines.extend(catalog["topics"])
    lines.append("章节")
    lines.extend(path)
    lines.append("当前片段")
    lines.append(chunk["content"])
    result = ask(ai, run, "ingest_focus", "\n".join(lines), 128, default)
    return as_single_line(result, 72) or default


def make_summary(chunk, ai, run):
    content = chunk["content"]
    extract = simple_summary(content)
    result = ask(ai, run, "ingest_summary", content, 512, extract)
    return as_single_line(result, 480) or extract


def make_terms(catalog, chunk, ai, run):
    content = chunk["content"]
    selected = ask(ai, run, "ingest_terms", content, 300, "")
    proposals = optional_terms(selected, content, 12)
    accepted = arrange_terms(content, proposals, catalog["terms"], 12)
    run.tool("确认片段检索词", f"{len(proposals)} 个候选词", f"{len(accepted)} 个词")
    return accepted


def make_questions(chunk, focus, ai, run):
    default = f"{focus}有哪些具体内容？"
    content = chunk["content"]
    result = ask(ai, run, "ingest_questions", content, 360, default)
    questions = unique_lines(result, 3, 180)
    if not questions:
        questions.append(default)
    return questions


def make_context(chunk, focus, ai, run):
    pieces = []
    pieces.append("标题\n" + focus)
    pieces.append("上文\n" + chunk["previous"])
    pieces.append("当前片段\n" + chunk["content"])
    pieces.append("下文\n" + chunk["following"])
    selection = "\n\n".join(pieces)
    default = focus + " " + simple_summary(chunk["content"])
    result = ask(ai, run, "ingest_context", selection, 512, default)
    return as_single_line(result, 480) or default


def confirm_summary(chunk, summary, ai, run):
    text = "摘要\n" + summary + "\n\n当前片段\n" + chunk["content"]
    result = ask(ai, run, "ingest_review", text, 512, summary)
    return as_single_line(result, 480) or summary


def numeric_fragments(value):
    text = unicodedata.normalize("NFKC", value)
    values = []
    for match in re.finditer(r"[+-]?\d+(?:[.,:]\d+)*(?:%|元|日|年|月|次)?", text):
        number = match.group()
        if number not in values:
            values.append(number)
    return values


def enrich_chunk(catalog, chunk, ai, run, tick):
    title = make_focus(catalog, chunk, ai, run)
    tick()
    draft = make_summary(chunk, ai, run)
    tick()
    terms = make_terms(catalog, chunk, ai, run)
    tick()
    questions = make_questions(chunk, title, ai, run)
    tick()
    context = make_context(chunk, title, ai, run)
    tick()
    summary = confirm_summary(chunk, draft, ai, run)
    tick()

    details = dict(chunk["metadata"])
    details["focus"] = title
    details["questions"] = questions
    details["context"] = context
    details["document_overview"] = catalog["overview"]
    details["topics"] = list(catalog["topics"])
    details["document_terms"] = list(catalog["terms"])
    details["numbers"] = numeric_fragments(chunk["content"])
    details["terms"] = terms

    item = {}
    item["index"] = chunk["index"]
    item["content"] = chunk["content"]
    item["summary"] = summary
    item["keywords"] = "、".join(terms)
    item["metadata"] = details
    run.tool("整理片段资料", f'第 {item["index"]} 段', f"{len(questions)} 个问句")
    return item
