import threading

import psycopg
from psycopg.types.json import Jsonb

from database import Repository, connection
from ingestion import ingest
from logger import RunLog
from models import ModelError, Models
from retrieval import answer


class Worker:
    def __init__(self, table):
        if table not in ("documents", "questions"):
            raise ValueError("未知任务")
        self.table = table
        self.document = table == "documents"
        self.signal = threading.Event()
        self.stopping = threading.Event()
        self.thread = threading.Thread(target=self.loop, name=table, daemon=True)

    def start(self):
        self.thread.start()

    def stop(self):
        self.stopping.set()
        self.signal.set()

    def wake(self):
        self.signal.set()

    def loop(self):
        while not self.stopping.is_set():
            self.signal.clear()
            try:
                with connection() as db:
                    lock = db.execute(
                        "SELECT pg_try_advisory_lock(731942, %s) AS held",
                        (1 if self.document else 2,),
                    ).fetchone()
                    if lock["held"]:
                        job = self.claim(db)
                        if job:
                            self.execute(db, job)
                            continue
            except Exception:
                print("任务调度中断", flush=True)
            self.signal.wait(15)

    def claim(self, db):
        with db.transaction():
            job = db.execute(
                f"""SELECT * FROM {self.table} WHERE status IN ('running','queued')
                    ORDER BY id LIMIT 1 FOR UPDATE"""
            ).fetchone()
            if not job:
                return None
            if self.document and job["status"] == "running":
                db.execute("DELETE FROM chunks WHERE document_id=%s", (job["id"],))
            db.execute(
                f"UPDATE {self.table} SET status='running', progress=1, error=NULL WHERE id=%s",
                (job["id"],),
            )
            return job

    def execute(self, db, job):
        task_id = job["id"]
        log = RunLog("建库" if self.document else "问答", task_id)
        success = False
        client = None

        def progress(value):
            percent = min(99, max(1, int(value)))
            db.execute(f"UPDATE {self.table} SET progress=greatest(progress,%s) WHERE id=%s",
                       (percent, task_id))

        try:
            repo = Repository(db)
            client = Models(log)
            if self.document:
                count = ingest(task_id, job["filename"], bytes(job["payload"]), client,
                               repo, log, progress)
                self.publish_document(db, task_id, count, log)
            else:
                result, sources = answer(job["question"], client, repo, log, progress)
                if not result or not result.strip():
                    raise ValueError("未获取到回答")
                db.execute(
                    """UPDATE questions SET status='ready',progress=100,answer=%s,
                       sources=%s WHERE id=%s""", (result, Jsonb(sources), task_id)
                )
                log.tool("保存问答", f"编号 {task_id}", f"{len(sources)} 条来源")
            success = True
        except psycopg.OperationalError:
            raise
        except Exception as exc:
            detail = "文档处理失败" if self.document else "问答失败，请重试"
            if isinstance(exc, ModelError):
                detail = str(exc)
            if isinstance(exc, ValueError) and str(exc).startswith(("未提取", "Word ", "PDF ", "仅支持")):
                detail = str(exc)[:90]
            with db.transaction():
                if self.document:
                    db.execute("DELETE FROM chunks WHERE document_id=%s", (task_id,))
                clear = ",payload=NULL" if self.document else ""
                db.execute(f"UPDATE {self.table} SET status='failed',error=%s{clear} WHERE id=%s",
                           (detail, task_id))
        finally:
            try:
                if client:
                    client.close()
            finally:
                log.close(success)

    def publish_document(self, db, task_id, count, log):
        with db.transaction():
            row = db.execute(
                """SELECT count(*) AS total, count(v.id) AS indexed
                   FROM chunks c LEFT JOIN chunk_vectors v
                   ON v.chunk_id=c.id AND v.kind='content' WHERE c.document_id=%s""", (task_id,)
            ).fetchone()
            if not count or count != row["total"] or count != row["indexed"]:
                raise ValueError("段落索引不完整")
            db.execute(
                """UPDATE documents SET status='ready',progress=100,chunk_count=%s,
                   payload=NULL WHERE id=%s""", (count, task_id)
            )
        log.tool("发布文档", f"编号 {task_id}", f"{count} 段")
