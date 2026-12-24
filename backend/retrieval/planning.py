import json
import math
import re
import unicodedata


def clean_line(value, length=600):
    if not isinstance(value, str):
        return ""
    value = value.replace("\u200b", "")
    value = value.replace("\ufeff", "")
    value = value.replace("\x00", "")
    value = value.replace("\r\n", " ")
    value = value.replace("\r", " ")
    value = value.replace("\n", " ")
    value = value.replace("\t", " ")
    value = re.sub(r"\s+", " ", value)
    return value.strip()[:length]


def comparison_key(text):
    text = unicodedata.normalize("NFKC", text)
    text = text.casefold()
    text = re.sub(r"\s+", "", text)
    return text


def _find_digits(question):
    data = []
    expression = r"(?<!\d)[+-]?\d+(?:[./:-]\d+)*(?:%|年|月|日|万|元|天|次|件|个|小时)?"
    for match in re.finditer(expression, question):
        data.append(match.group(0))
    return data


def _find_names(question):
    names = []
    ids = re.findall(r"[a-zA-Z][a-zA-Z0-9_./+-]*", question)
    for symbol in ids:
        symbol = symbol.rstrip("./+-")
        if symbol:
            names.append(symbol)
    for left, right in [("《", "》"), ("“", "”"), ("「", "」"), ('"', '"')]:
        expression = re.escape(left) + r"(.{1,100}?)" + re.escape(right)
        for match in re.finditer(expression, question):
            symbol = match.group(1).strip()
            if symbol:
                names.append(symbol)
    return names


def _find_phrases(question):
    split_text = question
    connectors = [
        "其中", "哪些", "请问", "可以", "分别", "根据", "具体",
        "帮我", "告诉我", "一下", "什么", "如何", "怎么", "为什么",
        "文件中", "文档里", "文档中", "里面", "关于", "多少", "几个",
        "在哪", "是否", "哪个", "哪一个", "能否", "需要", "什么时候",
    ]
    for connector in connectors:
        split_text = split_text.replace(connector, " ")
    for character in "的了么吗呢与是和、及有":
        split_text = split_text.replace(character, " ")
    segments = re.findall(r"[\u3400-\u9fff]+", split_text)
    phrases = []
    for part in segments:
        if len(part) < 2:
            continue
        if len(part) <= 8:
            phrases.append(part)
        else:
            phrases.append(part[:4])
            phrases.append(part[-4:])
            phrases.append(part)
    return phrases


def _remove_repetition(items, limit=12):
    kept = []
    keys = []
    for item in items:
        word = clean_line(item, 90)
        key = comparison_key(word)
        if not key:
            continue
        same = False
        for previous in keys:
            if previous == key:
                same = True
                break
        if same:
            continue
        keys.append(key)
        kept.append(word)
        if len(kept) >= limit:
            break
    return kept


def _guess_kind(question):
    if any(token in question for token in ["不同", "区别", "比较", "相比", "对比"]):
        return "比较"
    if any(token in question for token in ["日期", "哪天", "何时", "什么时候", "几年"]):
        return "时间"
    if any(token in question for token in ["多少", "总计", "几次", "几条", "几种"]):
        return "数量"
    if any(token in question for token in ["哪些", "列出", "罗列", "举例"]):
        return "列举"
    if any(token in question for token in ["为什么", "原因", "依据", "解释"]):
        return "解释"
    if any(token in question for token in ["怎样", "如何", "怎么", "流程", "步骤"]):
        return "流程"
    if any(token in question for token in ["介绍", "总结", "概述", "概括", "讲了"]):
        return "概览"
    return "事实"


def _read_list(obj, name, limit):
    result = []
    field = obj.get(name)
    if isinstance(field, str):
        field = [field]
    if not isinstance(field, list):
        return result
    for entry in field:
        if not isinstance(entry, str):
            continue
        line = clean_line(entry)
        if line:
            result.append(line)
        if len(result) == limit:
            break
    return result


def chat_text(ai, run, key, data, maximum=512):
    body = json.dumps(data, ensure_ascii=False)
    try:
        value = ai.chat(key, body, max_tokens=maximum)
    except RuntimeError:
        run.warn(f"{key} 本轮未收到有效回复")
        return ""
    if not isinstance(value, str):
        return ""
    value = value.strip()
    if not value:
        run.warn(f"{key} 返回空内容")
    return value


def chat_record(ai, run, key, data, maximum=512):
    raw = chat_text(ai, run, key, data, maximum)
    if not raw:
        return {}
    first = raw.find("{")
    if first < 0:
        run.warn(f"{key} 缺少结构化字段")
        return {}
    try:
        row, _ = json.JSONDecoder().raw_decode(raw[first:])
    except ValueError:
        run.warn(f"{key} 格式不完整")
        return {}
    if isinstance(row, dict):
        return row
    return {}


def read_intent(question, ai, run):
    original = question.strip()
    if not original:
        raise ValueError("请输入问题")
    single = clean_line(original, max(1, len(original)))
    if not single:
        raise ValueError("请输入问题")
    question_type = _guess_kind(single)
    numbers = _find_digits(single)
    names = _find_names(single)
    phrases = _find_phrases(single)
    run.tool(
        "提取检索条件",
        f"问题长度={len(single)}",
        f"数字={len(numbers)}，名称={len(names)}，短语={len(phrases)}",
    )

    intent = chat_record(ai, run, "query_intent", {"原问题": original})
    accepted = ["事实", "列举", "比较", "时间", "数量", "流程", "解释", "概览"]
    if intent.get("类型") in accepted:
        question_type = intent["类型"]
    purpose = clean_line(intent.get("目标"))
    if purpose == "":
        purpose = single
    entities = _read_list(intent, "对象", 8)
    limits = _read_list(intent, "限制", 6)
    run.info(f"问题类型={question_type}，对象={len(entities)}，限制={len(limits)}")

    terms = chat_record(
        ai,
        run,
        "query_terms",
        {"原问题": original, "检索目标": purpose, "查询对象": entities},
    )
    extracted = _read_list(terms, "关键词", 8)
    confirmed = []
    single_key = comparison_key(single)
    for item in extracted:
        if comparison_key(item) in single_key:
            confirmed.append(item)
    for entity in entities:
        if comparison_key(entity) in single_key:
            confirmed.append(entity)
    for item in names:
        confirmed.append(item)
    confirmed = _remove_repetition(confirmed)
    words = _remove_repetition(confirmed + numbers + phrases, 16)

    result = {}
    result["original"] = original
    result["question"] = single
    result["type"] = question_type
    result["goal"] = purpose
    result["names"] = names
    result["numbers"] = _remove_repetition(numbers)
    result["phrases"] = _remove_repetition(phrases)
    result["entities"] = _remove_repetition(entities)
    result["constraints"] = limits
    result["important"] = confirmed
    result["terms"] = words
    run.info(f"主检索词={len(confirmed)}，合计检索词={len(words)}")
    return result


def expand_intent(plan, ai, run):
    focus_data = {
        "原问题": plan["question"],
        "目标": plan["goal"],
        "问题类型": plan["type"],
        "对象": plan["entities"],
        "限制条件": plan["constraints"],
    }
    focus = chat_text(ai, run, "query_focus", focus_data, 300)
    focus = clean_line(focus)
    if not focus:
        focus = plan["goal"]
    plan["focus"] = focus

    variants = chat_record(
        ai,
        run,
        "query_variants",
        {
            "原问题": plan["question"],
            "检索问句": focus,
            "限制": plan["constraints"],
            "检索词": plan["terms"],
        },
    )
    title = clean_line(variants.get("标题"))
    body = clean_line(variants.get("正文"))
    if not title:
        title = " ".join(plan["terms"])
    if not body:
        body = " ".join([plan["goal"]] + plan["constraints"])
    plan["title"] = title
    plan["body"] = body

    parts = chat_record(
        ai,
        run,
        "query_parts",
        {
            "原问题": plan["question"],
            "对象": plan["entities"],
            "目标": plan["goal"],
            "限制": plan["constraints"],
        },
    )
    sub_questions = _read_list(parts, "子问题", 2)
    if not sub_questions:
        sub_questions.append(focus)
    plan["parts"] = sub_questions
    run.info(f"子问题数={len(sub_questions)}")

    passage = chat_text(
        ai,
        run,
        "query_passage",
        {
            "原问题": plan["question"],
            "子问题": sub_questions,
            "目标": plan["goal"],
            "标题": title,
            "正文": body,
            "必要条件": plan["constraints"],
        },
        320,
    )
    plan["passage"] = clean_line(passage, 850) or body
    coverage = chat_record(
        ai,
        run,
        "query_coverage",
        {
            "原问题": plan["question"],
            "查询对象": plan["entities"],
            "子问题": sub_questions,
            "限制条件": plan["constraints"],
        },
    )
    checklist = _read_list(coverage, "核对项", 4)
    if len(checklist) == 0:
        checklist = list(sub_questions)
    plan["checklist"] = []
    for number, content in enumerate(checklist, 1):
        plan["checklist"].append({"编号": number, "要求": content})
    run.info(f"答案核对项={len(checklist)}")
    return plan


def make_searches(plan):
    searches = []
    searches.append({"channel": "question", "text": plan["question"], "weight": 1.00})
    searches.append({"channel": "focus", "text": plan["focus"], "weight": 0.89})
    if plan["title"]:
        searches.append({"channel": "title", "text": plan["title"], "weight": 0.56})
    if plan["body"]:
        searches.append({"channel": "body", "text": plan["body"], "weight": 0.76})
    if len(plan["terms"]) > 0:
        keywords = " ".join(plan["terms"])
        searches.append({"channel": "terms", "text": keywords, "weight": 0.58})
    for index, part in enumerate(plan["parts"], 1):
        searches.append({"channel": f"part{index}", "text": part, "weight": 0.73})
    if plan["passage"]:
        searches.append({"channel": "passage", "text": plan["passage"], "weight": 0.62})
    return searches


def prepare_vectors(plan, ai, run, progress):
    searches = make_searches(plan)
    complete = []
    for index, search in enumerate(searches):
        progress(14 + int(index * 12 / len(searches)))
        try:
            values = ai.embed(search["text"])
        except RuntimeError:
            if index == 0:
                raise
            run.warn(f"检索表达 {search['channel']} 未取得向量")
            continue
        magnitudes = []
        for coordinate in values:
            magnitudes.append(float(coordinate) * float(coordinate))
        total = sum(magnitudes)
        if not math.isfinite(total) or total <= 0:
            if index == 0:
                raise RuntimeError("问题向量无效")
            run.warn("跳过无效的检索向量")
            continue
        if not complete or len(values) == len(complete[0]["vector"]):
            record = dict(search)
            record["vector"] = list(values)
            record["length"] = math.sqrt(total)
            record["index"] = index + 1
            complete.append(record)
            run.tool("检索表达向量", f"序号={index + 1}", f"维度={len(values)}")
        else:
            run.warn("检索向量维度不一致")
    if not complete:
        raise RuntimeError("问题向量生成失败")
    return complete
