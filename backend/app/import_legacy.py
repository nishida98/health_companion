"""python -m app.import_legacy: copy old public documents, re-embedding locally.

Run while uploads/deletions are stopped. Original tables are never modified.
Each document commits atomically; reruns skip hashes already imported.
"""
from sqlalchemy import text, select
from .db import engine, Base, Session, Document, Chunk
from .config import EMBEDDING_MODEL
from .embeddings import embed


def main():
    with engine.begin() as conn:
        conn.execute(text('CREATE EXTENSION IF NOT EXISTS vector'))
        conn.execute(text('CREATE SCHEMA IF NOT EXISTS local_ai'))
        Base.metadata.create_all(conn)
        if not conn.execute(text("SELECT to_regclass('public.documents')")).scalar():
            print('Nenhum índice legado encontrado.')
            return
        documents = conn.execute(text('SELECT * FROM public.documents')).mappings().all()
    count = 0
    for old in documents:
        with Session() as session:
            if session.scalar(select(Document).where(Document.sha256 == old['sha256'])):
                continue
            chunks = session.execute(text('SELECT position, page, content FROM public.chunks WHERE document_id=:id ORDER BY position'), {'id':old['id']}).mappings().all()
            vectors = embed([chunk['content'] for chunk in chunks])
            doc = Document(id=old['id'], name=old['name'], size=old['size'], sha256=old['sha256'], chunk_count=len(chunks), created_at=old['created_at'], embedding_model=EMBEDDING_MODEL)
            session.add(doc)
            session.flush()
            session.add_all([Chunk(document_id=doc.id, embedding=vector, **dict(chunk)) for chunk, vector in zip(chunks, vectors, strict=True)])
            session.commit()
            count += 1
    print(f'{count} documento(s) importado(s) com embeddings locais; originais preservados.')


if __name__ == '__main__':
    main()
