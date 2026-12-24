import unittest
from contextlib import nullcontext
from unittest.mock import Mock, patch

from retrieval import answer
from retrieval.comparison import compare_passages


class RetrievalTest(unittest.TestCase):
    def setUp(self):
        self.question = "借阅期限是多少天？"
        self.content = "本馆图书的借阅期限为 21 天。"
        document = {"id": 7, "filename": "借阅须知.pdf", "chunk_count": 1}
        chunk = {
            "id": 19, "document_id": 7, "chunk_index": 1, "filename": document["filename"],
            "content": self.content, "summary": "借阅规则", "keywords": "借阅", "metadata": {},
        }
        vector = {
            "id": 31, "chunk_id": 19, "kind": "content", "text": self.content,
            "embedding": [0.6, 0.8, 0.0],
        }
        self.repo = Mock()
        self.repo.ready_documents.return_value = [document]
        self.repo.document_chunks.return_value = [chunk]
        self.repo.get_chunk.return_value = chunk
        self.repo.chunk_vectors.return_value = [vector]
        self.repo.get_vector.return_value = vector
        self.repo.vector_distance.return_value = 0.0
        self.repo.rank_vectors.return_value = [{"id": 31, "chunk_id": 19, "distance": 0.0}]
        self.log = Mock()
        self.log.phase.side_effect = lambda name: nullcontext({})
        self.ai = Mock()
        self.ai.embed.return_value = vector["embedding"]
        self.progress = []

    def ask(self, replies):
        self.ai.chat.side_effect = lambda key, text, max_tokens: replies.get(key, "{}")
        return answer(self.question, self.ai, self.repo, self.log, self.progress.append)

    def test_answer_with_verified_source(self):
        result, sources = self.ask({
            "query_terms": '{"关键词":["借阅期限"]}',
            "query_assess": '{"支持度":3,"原句":["借阅期限为 21 天"],"满足":[1]}',
            "query_vote": '{"编号":[1]}',
            "query_review": '{"依据":[1],"修订意见":[]}',
            "query_answer": "借阅期限为 21 天。",
        })
        self.assertEqual(result, "借阅期限为 21 天。")
        self.assertEqual(sources, [{
            "document_id": 7, "filename": "借阅须知.pdf", "chunk_index": 1, "excerpt": self.content,
        }])
        self.assertEqual(self.progress, sorted(self.progress))

    def test_no_documents(self):
        self.repo.ready_documents.return_value = []
        with self.assertRaises(ValueError):
            self.ask({})
        self.ai.chat.assert_not_called()
        self.ai.embed.assert_not_called()

    def test_incomplete_assessment(self):
        result, sources = self.ask({
            "query_intent": "未知",
            "query_assess": '{"支持度":',
            "query_vote": '{"编号":[999,false]}',
            "query_review": '{"依据":[-1,"未知"]}',
            "query_answer": "21 天。",
        })
        self.assertEqual(result, "21 天。")
        self.assertEqual(len(sources), 1)
        self.assertEqual(sources[0]["excerpt"], self.content)

    def test_rounds_run_independent_searches(self):
        replies = {
            "query_probe": "借书归还周期",
            "query_support_vote": '{"支持":[1],"补充":[]}',
            "query_counter_vote": '{"保留":[1],"对照":[]}',
            "query_answer": "借阅期限为 21 天。",
        }
        with patch("config.QUERY_ROUNDS", 0):
            initial = self.ask(replies)
        calls = self.ai.chat.call_count
        vectors = self.ai.embed.call_count
        searches = self.repo.rank_vectors.call_count
        self.ai.reset_mock()
        self.repo.reset_mock()
        self.progress.clear()
        with patch("config.QUERY_ROUNDS", 2):
            result = self.ask(replies)
        self.assertEqual(result, initial)
        self.assertEqual(self.ai.chat.call_count - calls, 6)
        self.assertEqual(self.ai.embed.call_count - vectors, 2)
        self.assertEqual(self.repo.rank_vectors.call_count - searches, 2)
        self.assertEqual(self.progress, sorted(self.progress))

    @patch("config.QUERY_ROUNDS", 2)
    def test_cross_passage_question(self):
        self.question = "这项试验的参与者有多少人，观察到了什么结果？"
        first = self.repo.get_chunk.return_value
        first["content"] = "双盲试验共招募 48 名参与者。"
        second = {**first, "id": 20, "chunk_index": 2, "content": "干预组平均得分提高 6 分。"}
        self.repo.ready_documents.return_value[0]["chunk_count"] = 2
        self.repo.document_chunks.return_value = [first, second]
        self.repo.get_chunk.side_effect = {19: first, 20: second}.get
        left = self.repo.get_vector.return_value
        right = {**left, "id": 32, "chunk_id": 20}
        self.repo.chunk_vectors.side_effect = {19: [left], 20: [right]}.get
        self.repo.get_vector.side_effect = {31: left, 32: right}.get
        self.repo.rank_vectors.return_value.append({"id": 32, "chunk_id": 20, "distance": 0.03})
        result, sources = self.ask({
            "query_parts": '{"子问题":["试验样本规模","试验结果"]}',
            "query_probe": "试验对象和得分",
            "query_support_vote": '{"支持":[1],"补充":[2]}',
            "query_counter_vote": '{"保留":[1,2,300],"对照":[]}',
            "query_assess": '{"支持度":2}',
            "query_review": '{"依据":[1,2]}',
            "query_answer": "共 48 人，干预组平均得分提高 6 分。",
        })
        self.assertIn("48", result)
        locations = {row["chunk_index"]: row["excerpt"] for row in sources}
        self.assertEqual(locations, {1: first["content"], 2: second["content"]})

    @patch("config.QUERY_ROUNDS", 1)
    def test_optional_view_failure(self):
        def embed(text):
            if text == "辅助检索短语":
                raise RuntimeError("向量服务暂不可用")
            return [0.6, 0.8, 0.0]

        self.ai.embed.side_effect = embed
        result, sources = self.ask({
            "query_probe": "辅助检索短语",
            "query_answer": "借阅期限为 21 天。",
        })
        self.assertEqual(result, "借阅期限为 21 天。")
        self.assertEqual(sources[0]["excerpt"], self.content)


class ComparisonTest(unittest.TestCase):
    def compare(self, question, contents, locators):
        plan = {
            "question": question, "terms": ["借阅期限"], "important": ["借阅期限"],
            "names": [], "type": "事实",
        }
        rows = []
        parts = {}
        for index, text in enumerate(contents, 1):
            row = {
                "id": index, "document_id": 7, "chunk_index": index, "relevance": 0.6,
                "semantic": {"total": 0.6}, "language": {"total": 0.6},
            }
            metadata = {"locator": locators[index]} if index in locators else {}
            parts[index] = {**row, "content": text, "metadata": metadata}
            rows.append(row)
        repo = Mock()
        repo.get_chunk.side_effect = parts.get
        result = compare_passages(rows, plan, repo, Mock())
        self.assertLessEqual(repo.get_chunk.call_count, 8)
        return [row["id"] for row in result]

    def test_number_boundary_in_older_documents(self):
        order = self.compare("借阅期限 21 天的是哪类用户？", [
            "借阅期限为 210 天的是教师。",
            "借阅期限为 21 天的是学生。",
        ], {})
        self.assertEqual(order, [2, 1])

    def test_heading_priority(self):
        order = self.compare("借阅期限如何规定？", ["办理手续。", "最长 21 天。"], {
            1: {"catalog": [{"section": 1, "path": ["入馆须知"], "heading": "办卡"}]},
            2: {"catalog": [{"section": 2, "path": ["入馆须知", "借阅期限"]}]},
        })
        self.assertEqual(order, [2, 1])

    def test_shortlist_limit_and_overlap(self):
        texts = ["借阅期限按照读者类型及馆藏种类分别计算。"] * 9
        texts[2] = "借阅期限可以在读者证上查看。"
        order = self.compare("借阅期限如何规定？", texts, {})
        self.assertEqual(sorted(order), list(range(1, 10)))
        self.assertIn(3, order[:2])
        self.assertEqual(order[-1], 9)
