import json
from contextlib import contextmanager

import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

import config


@contextmanager
def connection(name=config.DB_NAME):
    with psycopg.connect(dbname=name, autocommit=True, row_factory=dict_row,
                         **config.DB_OPTIONS) as db:
        db.execute("SET statement_timeout = 0")
        yield db


def initialize():
    try:
        with connection() as db:
            db.execute("SELECT 1")
    except psycopg.OperationalError:
        with connection("postgres") as db:
            exists = db.execute("SELECT 1 FROM pg_database WHERE datname = %s", (config.DB_NAME,))
            if not exists.fetchone():
                try:
                    db.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(config.DB_NAME)))
                except psycopg.errors.DuplicateDatabase:
                    pass
    with connection() as db:
        with db.transaction():
            db.execute((config.ROOT / "schema.sql").read_text(encoding="utf-8"))
        version = db.execute(
            "SELECT extversion FROM pg_extension WHERE extname = 'vector'"
        ).fetchone()
        return version["extversion"]


DOC_COLUMNS = "id,filename,size_bytes,status,progress,created_at,error,chunk_count"
QA_COLUMNS = "id,question,answer,sources,status,progress,created_at,error"
CHUNK_COLUMNS = """SELECT c.id,c.document_id,d.filename,c.chunk_index,c.content,
                          c.summary,c.keywords,c.metadata
                   FROM chunks c JOIN documents d ON d.id=c.document_id """
VECTOR_COLUMNS = """SELECT id,chunk_id,kind,text,embedding::text AS embedding
                    FROM chunk_vectors """


class Repository:
    def __init__(self, db):
        self.db = db

    def documents(self):
        return self.db.execute(f"SELECT {DOC_COLUMNS} FROM documents ORDER BY id DESC").fetchall()

    def ready_documents(self):
        return self.db.execute(
            f"SELECT {DOC_COLUMNS} FROM documents WHERE status='ready' ORDER BY id"
        ).fetchall()

    def questions(self):
        return self.db.execute(f"SELECT {QA_COLUMNS} FROM questions ORDER BY id DESC").fetchall()

    def add_document(self, filename, data):
        return self.db.execute(
            f"""INSERT INTO documents (filename,size_bytes,payload)
                VALUES (%s,%s,%s) RETURNING {DOC_COLUMNS}""",
            (filename, len(data), data),
        ).fetchone()

    def add_question(self, question):
        return self.db.execute(
            f"INSERT INTO questions (question) VALUES (%s) RETURNING {QA_COLUMNS}",
            (question,),
        ).fetchone()

    def save_chunk(self, document_id, chunk_index, content, summary, keywords, metadata):
        return self.db.execute(
            """INSERT INTO chunks (document_id,chunk_index,content,summary,keywords,metadata)
               VALUES (%s,%s,%s,%s,%s,%s) RETURNING id""",
            (document_id, chunk_index, content, summary, keywords, Jsonb(metadata)),
        ).fetchone()["id"]

    def save_vector(self, chunk_id, kind, text, vector):
        return self.db.execute(
            """INSERT INTO chunk_vectors (chunk_id,kind,text,embedding)
               VALUES (%s,%s,%s,%s::vector) RETURNING id""",
            (chunk_id, kind, text, json.dumps(vector, allow_nan=False)),
        ).fetchone()["id"]

    def document_chunks(self, document_id):
        return self.db.execute(
            CHUNK_COLUMNS + "WHERE c.document_id=%s ORDER BY c.chunk_index", (document_id,)
        ).fetchall()

    def get_chunk(self, chunk_id):
        return self.db.execute(CHUNK_COLUMNS + "WHERE c.id=%s", (chunk_id,)).fetchone()

    def chunk_vectors(self, chunk_id):
        rows = self.db.execute(
            VECTOR_COLUMNS + "WHERE chunk_id=%s ORDER BY id", (chunk_id,)
        ).fetchall()
        for row in rows:
            row["embedding"] = json.loads(row["embedding"])
        return rows

    def get_vector(self, vector_id):
        row = self.db.execute(VECTOR_COLUMNS + "WHERE id=%s", (vector_id,)).fetchone()
        if row:
            row["embedding"] = json.loads(row["embedding"])
        return row

    def vector_distance(self, vector_id, query_vector):
        row = self.db.execute(
            "SELECT embedding <=> %s::vector AS distance FROM chunk_vectors WHERE id=%s",
            (json.dumps(query_vector, allow_nan=False), vector_id),
        ).fetchone()
        return float(row["distance"])

    def rank_vectors(self, query_vector):
        return self.db.execute(
            """SELECT v.id, v.chunk_id, v.embedding <=> %s::vector AS distance
               FROM chunk_vectors v JOIN chunks c ON v.chunk_id=c.id
               JOIN documents d ON d.id=c.document_id
               WHERE d.status='ready' ORDER BY distance, v.id""",
            (json.dumps(query_vector, allow_nan=False),),
        ).fetchall()


if __name__ == "__main__":
    print(config.DB_NAME, "pgvector", initialize())
