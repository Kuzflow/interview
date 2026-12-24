import config

from .catalog import build_catalog, enrich_chunk
from .chunks import make_chunks
from .document_index import CALLS_PER_ROUND, build_document_index
from .indexing import check_document, save_chunk_row, save_indices
from .locator import attach_locator
from .normalization import prepare_text
from .reader import read_document


class Progress:

    def __init__(self, update):
        self.update = update
        self.position = 0
        self.first = 0
        self.last = 0
        self.done = 0
        self.count = 1

    def set_position(self, value):
        value = min(99, max(1, int(value)))
        if value > self.position:
            self.update(value)
            self.position = value

    def begin(self, first, last, count):
        self.first = first
        self.last = last
        self.count = max(count, 1)
        self.done = 0
        self.set_position(first)

    def tick(self):
        self.done += 1
        distance = self.last - self.first
        advance = min(self.done, self.count) * distance // self.count
        self.set_position(self.first + advance)


def ingest(document_id: int, filename: str, data: bytes, ai, repo, run, progress) -> int:
    status = Progress(progress)
    with run.phase("提取文档内容") as stats:
        status.set_position(1)
        document = read_document(filename, data, run)
        stats.update({
            "格式": document["format"],
            "区段": len(document["blocks"]),
            "表格": document["tables"],
        })
        if document["pages"] is not None:
            stats["页数"] = document["pages"]
        status.set_position(4)

    with run.phase("整理正文") as stats:
        source = prepare_text(document, run)
        stats.update({
            "行数": len(source["rows"]),
            "标题": len(source["outline"]),
            "字符": len(source["text"]),
        })
        status.set_position(7)

    with run.phase("划分片段") as stats:
        chunks = make_chunks(source, run)
        stats.update({"片段": len(chunks)})
        status.set_position(10)

    with run.phase("文档编目") as stats:
        status.begin(10, 19, 3)
        catalog = build_catalog(source, ai, run, status.tick)
        stats.update({
            "主题": len(catalog["topics"]),
            "检索词": len(catalog["terms"]),
        })

    rounds = max(0, config.DOCUMENT_ROUNDS)
    status.begin(19, 96, rounds * CALLS_PER_ROUND + len(chunks) * 12)
    if rounds:
        with run.phase("文档主题索引") as stats:
            entries = build_document_index(source, catalog, chunks, rounds, ai, run, status.tick)
            chunks[0]["metadata"]["document_index"] = entries
            stats.update({"轮次": rounds, "代表词": len(entries)})

    records = []
    for chunk in chunks:
        index = chunk["index"]
        with run.phase(f"片段 {index} 资料整理") as stats:
            prepared = enrich_chunk(catalog, chunk, ai, run, status.tick)
            previous = chunks[index - 2] if index > 1 else None
            attach_locator(source, prepared, run, previous)
            identifier = save_chunk_row(repo, document_id, prepared, run)
            stats.update({
                "编号": identifier,
                "字符": len(prepared["content"]),
                "检索词": len(prepared["metadata"]["terms"]),
            })
            status.tick()

        with run.phase(f"片段 {index} 向量写入") as stats:
            vectors = save_indices(identifier, ai, repo, run, status.tick)
            stats.update({"片段编号": identifier, "向量": len(vectors)})
            entry = {}
            entry["id"] = identifier
            entry["index"] = index
            entry["vectors"] = vectors
            records.append(entry)

    with run.phase("复核文档索引") as stats:
        count, vector_count = check_document(repo, document_id, records, source, run)
        stats.update({"片段": count, "向量": vector_count})
        status.set_position(99)
    return count
