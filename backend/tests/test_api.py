import unittest
from contextlib import ExitStack
from io import BytesIO
from unittest.mock import Mock, patch

from docx import Document
from fastapi.testclient import TestClient

import main


class ApiTest(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(main, "initialize"))
        self.connect = stack.enter_context(patch.object(main, "connection"))
        self.repo = stack.enter_context(patch.object(main, "Repository")).return_value
        self.documents, self.questions = Mock(), Mock()
        stack.enter_context(patch.object(main, "Worker", side_effect=[self.documents, self.questions]))
        self.client = stack.enter_context(TestClient(main.app))

    def test_reject_invalid_files(self):
        for name, data, status in [
            ("旧版.doc", b"old", 415),
            ("伪装.docx", b"not a zip", 400),
            ("伪装.pdf", b"plain text", 400),
            ("空.pdf", b"", 400),
        ]:
            with self.subTest(name=name):
                response = self.client.post("/api/documents", files={"file": (name, data)})
                self.assertEqual(response.status_code, status)
        self.connect.assert_not_called()
        self.documents.wake.assert_not_called()

    def test_submit_document(self):
        stream = BytesIO()
        doc = Document()
        doc.add_paragraph("报销期限为十天。")
        doc.save(stream)
        data = stream.getvalue()
        job = self.repo.add_document.return_value = {"id": 1, "status": "queued"}
        response = self.client.post("/api/documents", files={"file": ("手册.DOCX", data)})
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json(), job)
        self.repo.add_document.assert_called_once_with("手册.DOCX", data)
        self.documents.wake.assert_called_once_with()

    def test_reject_invalid_questions(self):
        for text in ("", "   ", "含\x00字符", "问" * 2001):
            with self.subTest(length=len(text)):
                response = self.client.post("/api/questions", json={"question": text})
                self.assertEqual(response.status_code, 422)
        self.connect.assert_not_called()
        self.questions.wake.assert_not_called()

    def test_no_ready_document(self):
        self.repo.ready_documents.return_value = []
        response = self.client.post("/api/questions", json={"question": "报销期限？"})
        self.assertEqual(response.status_code, 409)
        self.repo.add_question.assert_not_called()
        self.questions.wake.assert_not_called()

    def test_submit_question(self):
        self.repo.ready_documents.return_value = [{"id": 1}]
        job = self.repo.add_question.return_value = {"id": 2, "status": "queued"}
        response = self.client.post("/api/questions", json={"question": " 报销期限？ "})
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json(), job)
        self.repo.add_question.assert_called_once_with("报销期限？")
        self.questions.wake.assert_called_once_with()
