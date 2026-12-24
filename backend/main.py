from contextlib import asynccontextmanager
from io import BytesIO
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

import config
from database import Repository, connection, initialize
from workers import Worker


@asynccontextmanager
async def lifespan(app):
    initialize()
    app.state.documents = Worker("documents")
    app.state.questions = Worker("questions")
    app.state.documents.start()
    app.state.questions.start()
    yield
    app.state.documents.stop()
    app.state.questions.stop()


app = FastAPI(title="拾页", lifespan=lifespan, docs_url=None, redoc_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])


@app.middleware("http")
async def local_requests(request: Request, call_next):
    if request.headers.get("sec-fetch-site") == "cross-site":
        return JSONResponse({"detail": "请求来源无效"}, status_code=403)
    length = request.headers.get("content-length", "")
    if length.isdigit() and int(length) > config.MAX_BYTES + 1024 * 1024:
        return JSONResponse({"detail": "文件超过 30 MB"}, status_code=413)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return JSONResponse({"detail": "请求内容无效"}, status_code=422)


def validate_document(filename, data):
    if not data:
        raise HTTPException(400, "文件为空")
    if len(data) > config.MAX_BYTES:
        raise HTTPException(413, "文件超过 30 MB")
    extension = Path(filename).suffix.lower()
    if extension == ".pdf":
        if not data.startswith(b"%PDF-"):
            raise HTTPException(400, "PDF 格式无效")
        return
    if extension != ".docx":
        raise HTTPException(415, "仅支持 DOCX 和 PDF")
    try:
        with ZipFile(BytesIO(data)) as package:
            files = package.infolist()
            names = set(package.namelist())
            if len(files) > 10000 or sum(f.file_size for f in files) > 250 * 1024**2:
                raise HTTPException(413, "文档解压后过大")
            if "word/document.xml" not in names or "[Content_Types].xml" not in names:
                raise HTTPException(400, "DOCX 格式无效")
            content_types = package.read("[Content_Types].xml")
            if (b"wordprocessingml.document.main+xml" not in content_types
                    or b"macroEnabled" in content_types or "word/vbaProject.bin" in names):
                raise HTTPException(415, "仅支持 DOCX 和 PDF")
    except (BadZipFile, RuntimeError, OSError, ValueError, KeyError) as exc:
        raise HTTPException(400, "DOCX 格式无效") from exc


@app.get("/api/documents")
def documents():
    with connection() as db:
        return Repository(db).documents()


@app.post("/api/documents", status_code=202)
def upload(file: UploadFile, request: Request):
    filename = (file.filename or "").replace("\\", "/").split("/")[-1].strip()
    if not filename or len(filename) > 255 or any(ord(c) < 32 for c in filename):
        raise HTTPException(400, "文件名无效")
    data = file.file.read(config.MAX_BYTES + 1)
    validate_document(filename, data)
    with connection() as db:
        job = Repository(db).add_document(filename, data)
    request.app.state.documents.wake()
    return job


class Question(BaseModel):
    question: str


@app.get("/api/questions")
def history():
    with connection() as db:
        return Repository(db).questions()


@app.post("/api/questions", status_code=202)
def ask(body: Question, request: Request):
    question = body.question.strip()
    if not question or "\x00" in question or len(question) > config.MAX_QUESTION:
        raise HTTPException(422, "问题限 1 至 2000 字")
    with connection() as db:
        repo = Repository(db)
        if not repo.ready_documents():
            raise HTTPException(409, "暂无可用文档")
        job = repo.add_question(question)
    request.app.state.questions.wake()
    return job


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8817, timeout_keep_alive=900, access_log=False)
