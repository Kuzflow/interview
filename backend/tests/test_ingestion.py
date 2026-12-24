import unittest
from io import BytesIO
from unittest.mock import Mock

from docx import Document
from pypdf import PdfWriter

from ingestion.chunks import MAXIMUM, PREFIX_LIMIT, make_chunks
from ingestion.document_index import build_document_index
from ingestion.locator import attach_locator
from ingestion.normalization import prepare_text
from ingestion.reader import new_block, read_document


class DocumentTest(unittest.TestCase):
    def test_document_index_uses_source_positions(self):
        catalog = {"terms": ["样品"], "topics": ["检测记录"]}
        for count in (1, 250):
            run, tick, ai = Mock(), Mock(), Mock()
            ai.chat.return_value = "样品\n温度\n未提及的材料"
            text = "样品温度为20℃。" * count
            source = prepare_text({
                "blocks": [new_block(1, text)], "title": "", "format": "docx",
                "pages": None, "tables": 0,
            }, run)
            chunks = make_chunks(source, run)
            records = build_document_index(source, catalog, chunks, 2, ai, run, tick)
            self.assertEqual(ai.chat.call_count, 8)
            self.assertEqual(tick.call_count, 8)
            self.assertTrue(all(len(call.args[1]) <= 944 for call in ai.chat.call_args_list))
            self.assertEqual({r["term"] for r in records}, {"样品", "温度"})
            for entry in records:
                chunk = chunks[entry["chunk_index"] - 1]
                local = entry["start"] - chunk["metadata"]["offsets"]["start"]
                self.assertTrue(chunk["content"].startswith(entry["term"], local))
                self.assertEqual(entry["verified"], 2)

    def test_document_index_without_evidence(self):
        run, tick, ai = Mock(), Mock(), Mock()
        ai.chat.side_effect = RuntimeError("暂不可用")
        inputs = ({"text": "记录"}, {"topics": [], "terms": []}, [])
        self.assertEqual(build_document_index(*inputs, 0, ai, run, tick), [])
        ai.chat.assert_not_called()
        self.assertEqual(build_document_index(*inputs, 1, ai, run, tick), [])
        self.assertEqual(tick.call_count, 4)

    def test_table_and_long_paragraph(self):
        doc = Document()
        doc.add_heading("采购清单", level=1)
        doc.add_paragraph("表格前")
        table = doc.add_table(rows=1, cols=2)
        table.cell(0, 0).text = "数量"
        table.cell(0, 1).text = "120 件"
        body = "含税单价为 23.75 元。" * 180 + "产品编号" * 700 + "完"
        doc.add_paragraph(body)
        stream = BytesIO()
        doc.save(stream)
        run = Mock()
        source = prepare_text(read_document("清单.DOCX", stream.getvalue(), run), run)
        self.assertEqual(source["text"], "采购清单\n表格前\n\n数量\t120 件\n\n" + body)

        chunks = make_chunks(source, run)
        self.assertGreater(len(chunks), 1)
        self.assertEqual(chunks[0]["metadata"]["tables"], [{"table": 1, "row": 1}])
        rebuilt = []
        for number, chunk in enumerate(chunks, 1):
            span = chunk["metadata"]["offsets"]
            previous = chunks[number - 2] if number > 1 else None
            attach_locator(source, chunk, run, previous)
            locations = chunk["metadata"]["locator"]
            self.assertEqual(locations["catalog"][0]["path"], ["采购清单"])
            self.assertEqual(locations["sentences"][-1]["number"], span["sentence_end"])
            if span["overlap"]:
                self.assertEqual(locations["overlap"]["previous_index"], number - 1)
            self.assertEqual(chunk["index"], number)
            self.assertLessEqual(len(chunk["content"]), MAXIMUM + PREFIX_LIMIT)
            self.assertEqual(chunk["content"], source["text"][span["start"]:span["end"]])
            rebuilt.append(chunk["content"][span["overlap"]:])
        self.assertEqual("".join(rebuilt), source["text"])
        first = chunks[0]["metadata"]["locator"]
        self.assertIn({"table": 1, "row": 1}, first["catalog"][1]["tables"])
        self.assertEqual(first["units"][0]["text"], "120 件")
        self.assertEqual(first["units"][1]["text"], "23.75 元")

    def test_locations_on_repeated_pages(self):
        run = Mock()
        paragraph = "收货时间为2026年12月22日，批次金额为1,200.50 元。"
        blocks = [dict(new_block(n, paragraph), page=n, kind="page") for n in (1, 2)]
        source = prepare_text({
            "blocks": blocks, "title": "", "pages": 2, "tables": 0, "format": "pdf"
        }, run)
        item = make_chunks(source, run)[0]
        item["metadata"]["terms"] = ["收货时间"]
        attach_locator(source, item, run)
        locations = item["metadata"]["locator"]
        self.assertEqual([card["path"] for card in locations["catalog"]], [[], []])
        self.assertEqual([hit["page"] for hit in locations["terms"]], [1, 2])
        self.assertEqual([hit["text"] for hit in locations["dates"]], ["2026年12月22日"] * 2)
        self.assertIn("1,200.50 元", [hit["text"] for hit in locations["units"]])
        for key in ("terms", "numbers", "dates", "units"):
            for hit in locations[key]:
                self.assertEqual(hit["text"], source["text"][hit["start"]:hit["end"]])
                self.assertEqual(hit["text"], item["content"][hit["local_start"]:hit["local_end"]])

    def test_unavailable_location_preserves_text(self):
        run = Mock()
        item = {"index": 1, "content": "原始片段", "metadata": {}}
        attach_locator({"text": "原始片段"}, item, run)
        self.assertEqual(item["content"], "原始片段")
        self.assertEqual(item["metadata"]["locator"]["catalog"], [])
        run.warn.assert_called_once()

    def test_pdf_without_text(self):
        writer = PdfWriter()
        writer.add_blank_page(width=300, height=400)
        stream = BytesIO()
        writer.write(stream)
        with self.assertRaisesRegex(ValueError, "文字型 PDF"):
            read_document("空白.pdf", stream.getvalue(), Mock())
