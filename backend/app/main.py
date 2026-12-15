import hashlib
from contextlib import asynccontextmanager
from uuid import UUID
from fastapi import FastAPI, UploadFile, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.concurrency import run_in_threadpool
from .db import engine, Session, Base, Document, Chunk
from .config import EMBEDDING_MODEL
from .embeddings import embed, EmbeddingFailure
from .ingestion import extract_chunks, MAX_BYTES
from .mcp_server import create_mcp
from .document_reader import read_document
from .local_models import LocalModelFailure
from .chat import ChatRequest, answer_question

@asynccontextmanager
async def lifespan(app):
    # Local development initialization. Use migrations before evolving an existing schema.
    with engine.begin() as connection:
        connection.execute(text('CREATE EXTENSION IF NOT EXISTS vector'))
        connection.execute(text('CREATE SCHEMA IF NOT EXISTS local_ai'))
        Base.metadata.create_all(connection)
        models = connection.execute(text('SELECT DISTINCT embedding_model FROM local_ai.documents')).scalars().all()
        if any(model != EMBEDDING_MODEL for model in models):
            raise RuntimeError('Modelo de embeddings mudou. Reindexe os documentos antes de iniciar.')
        column_type = connection.execute(text("SELECT format_type(atttypid, atttypmod) FROM pg_attribute WHERE attrelid='local_ai.chunks'::regclass AND attname='embedding'")).scalar()
        from .config import DIMENSIONS
        if column_type != f'vector({DIMENSIONS})':
            raise RuntimeError('Dimensão do índice incompatível. Reindexe antes de iniciar.')
    try:
        async with app.state.mcp.session_manager.run():
            yield
    finally:
        engine.dispose()

app = FastAPI(title='Elo — API de documentos', lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=['http://localhost:5173', 'http://127.0.0.1:5173'], allow_methods=['GET','POST','DELETE'], allow_headers=['Content-Type'])

@app.exception_handler(SQLAlchemyError)
async def database_error(request, exc):
    from fastapi.responses import JSONResponse
    return JSONResponse(status_code=503, content={'detail': 'Banco de dados indisponível. Tente novamente.'})

@app.exception_handler(EmbeddingFailure)
@app.exception_handler(LocalModelFailure)
async def embedding_error(request, exc):
    from fastapi.responses import JSONResponse
    return JSONResponse(status_code=502, content={'detail': str(exc)})

def serialize(doc):
    return dict(id=str(doc.id), name=doc.name, size=doc.size, chunk_count=doc.chunk_count, embedding_model=doc.embedding_model, created_at=doc.created_at.isoformat())

@app.get('/api/health')
def health():
    with Session() as session:
        session.execute(text('SELECT 1'))
    return {'status': 'ok'}

@app.get('/api/documents')
def documents():
    with Session() as session:
        return [serialize(doc) for doc in session.scalars(select(Document).order_by(Document.created_at.desc()))]

def ingest(name, data):
    digest = hashlib.sha256(data).hexdigest()
    with Session() as session:
        existing = session.scalar(select(Document).where(Document.sha256 == digest))
        if existing:
            return serialize(existing)
    try:
        chunks = extract_chunks(name, data)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    vectors = embed([chunk['content'] for chunk in chunks])
    with Session() as session:
        doc = Document(name=name, size=len(data), sha256=digest, chunk_count=len(chunks), embedding_model=EMBEDDING_MODEL)
        try:
            session.add(doc)
            session.flush()
            session.add_all([Chunk(document_id=doc.id, embedding=vector, **chunk) for chunk, vector in zip(chunks, vectors, strict=True)])
            session.commit()
        except IntegrityError:
            session.rollback()
            existing = session.scalar(select(Document).where(Document.sha256 == digest))
            if existing:
                return serialize(existing)
            raise
        return serialize(doc)

@app.post('/api/documents')
async def upload(file: UploadFile):
    try:
        data = await file.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise HTTPException(413, 'O limite é 10 MB por arquivo.')
        name = (file.filename or 'documento').replace('\\', '/').split('/')[-1][:255]
        return await run_in_threadpool(ingest, name, data)
    finally:
        await file.close()

@app.delete('/api/documents/{document_id}', status_code=204)
def delete_document(document_id: UUID):
    with Session() as session:
        doc = session.get(Document, document_id)
        if not doc:
            raise HTTPException(404, 'Documento não encontrado.')
        session.delete(doc)
        session.commit()
    return Response(status_code=204)

class Search(BaseModel):
    query: str = Field(min_length=1, max_length=4000)
    limit: int = Field(default=5, ge=1, le=20)

@app.post('/api/search')
def search(body: Search):
    if not body.query.strip():
        raise HTTPException(422, 'Informe uma pergunta.')
    vector = embed([body.query])[0]
    distance = Chunk.embedding.cosine_distance(vector)
    with Session() as session:
        results = session.execute(select(Chunk, Document.name, distance.label('distance')).join(Document).order_by(distance).limit(body.limit))
        return [dict(document_id=str(chunk.document_id), name=name, page=chunk.page, position=chunk.position, content=chunk.content, distance=float(score)) for chunk, name, score in results]


@app.post('/api/chat')
def chat(body: ChatRequest):
    return answer_question(body, lambda query: search(Search(query=query, limit=4)))


# Mounted last so existing REST routes remain reachable. Parent owns MCP lifecycle.
def attach_mcp(application):
    server = create_mcp(documents, lambda query, limit: search(Search(query=query, limit=limit)), read_document)
    application.state.mcp = server
    application.mount('/mcp', server.streamable_http_app())

attach_mcp(app)
