import config

from .comparison import compare_passages
from .deliberation import examine_views
from .evidence import (
    choose_evidence,
    collect_preference,
    inspect_evidence,
    read_passages,
)
from .generation import build_sources, write_answer
from .lexical import collect_frequency
from .planning import expand_intent, prepare_vectors, read_intent
from .ranking import (
    apply_document_scores,
    grade_candidates,
    make_candidates,
    select_passages,
)
from .vectors import catalog_documents, query_distances


def answer(question: str, ai, repo, run, progress) -> tuple[str, list[dict]]:
    if not isinstance(question, str) or not question.strip():
        raise ValueError("请输入问题")

    with run.phase("读取文档范围") as stats:
        progress(1)
        documents = repo.ready_documents()
        if not documents:
            raise ValueError("暂无可用文档")
        catalog = catalog_documents(documents, repo, run)
        count = 0
        for entry in catalog:
            count += len(entry["vector_ids"])
        stats.update({
            "文档": len(documents),
            "原文段": len(catalog),
            "向量": count,
        })
        progress(3)

    with run.phase("分析问题条件") as stats:
        plan = read_intent(question, ai, run)
        stats.update({
            "问题类型": plan["type"],
            "检索词": len(plan["terms"]),
            "限制": len(plan["constraints"]),
        })
        progress(7)

    with run.phase("整理分项检索") as stats:
        plan = expand_intent(plan, ai, run)
        stats.update({
            "子问题": len(plan["parts"]),
            "核对项": len(plan["checklist"]),
        })
        progress(13)

    with run.phase("问题向量转换") as stats:
        searches = prepare_vectors(plan, ai, run, progress)
        stats.update({
            "向量数": len(searches),
            "维度": len(searches[0]["vector"]),
        })
        progress(26)

    with run.phase("对照文档向量") as stats:
        rankings = query_distances(searches, catalog, repo, run, progress)
        compared = 0
        for ranking in rankings:
            compared += len(ranking["entries"])
        stats.update({
            "表达数": len(rankings),
            "有效匹配": compared,
        })
        progress(56)

    with run.phase("统计原文词频") as stats:
        frequency = collect_frequency(catalog, plan, repo, run)
        occurrences = 0
        for record in frequency["records"]:
            occurrences += record["occurrences"]
        stats.update({
            "检索词": len(frequency["records"]),
            "总出现次数": occurrences,
        })
        progress(58)

    with run.phase("合并原文得分") as stats:
        candidates = make_candidates(catalog, plan, rankings, frequency, repo, run)
        grade_candidates(candidates, plan, run)
        stats.update({
            "候选段落": len(candidates),
            "计分项": len(candidates[0]["values"]),
        })
        progress(61)

    with run.phase("整理文件排序") as stats:
        ordered = apply_document_scores(candidates, documents, plan, run)
        selected = select_passages(ordered, plan, run)
        selected = compare_passages(selected, plan, repo, run)
        stats.update({
            "排序段落": len(ordered),
            "选中段落": len(selected),
        })
        progress(62)

    with run.phase("分项复核") as stats:
        before = [row["id"] for row in selected]
        selected = examine_views(
            selected, ordered, plan, ai, repo, run, progress, config.QUERY_ROUNDS,
        )
        stats.update({
            "复核轮次": config.QUERY_ROUNDS,
            "入选片段": len(selected),
            "新增片段": sum(row["id"] not in before for row in selected),
        })
        progress(66)

    with run.phase("核实原文依据") as stats:
        passages = read_passages(selected, repo, run)
        progress(66)
        inspect_evidence(passages, plan, ai, run, progress)
        quotes = 0
        for passage in passages:
            quotes += len(passage["quotes"])
        stats.update({
            "有效原文": len(passages),
            "原句": quotes,
        })

    with run.phase("比对证据范围") as stats:
        preference = collect_preference(passages, plan, ai, run)
        progress(82)
        evidence = choose_evidence(passages, plan, run)
        stats.update({
            "已推荐": len(preference),
            "已采用": len(evidence),
        })
        progress(84)

    with run.phase("生成和核查答案") as stats:
        result, review, verified = write_answer(plan, evidence, ai, repo, run, progress)
        stats.update({
            "可用资料": len(verified),
            "修订意见": len(review["修订意见"]),
            "答案字数": len(result),
        })

    with run.phase("整理原文出处") as stats:
        sources = build_sources(result, review, verified, repo, run)
        files = set()
        for source in sources:
            files.add(source["document_id"])
        stats.update({
            "引用文档": len(files),
            "原文出处": len(sources),
        })
        progress(99)
    return result, sources
