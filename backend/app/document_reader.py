from uuid import UUID
from sqlalchemy import select
from .db import Session, Document, Chunk


def read_document(document_id: str, offset: int = 0, limit: int = 10) -> dict:
    """Read bounded chunks in their original order without calling an AI provider."""
    identifier = UUID(document_id)
    with Session() as session:
        document = session.get(Document, identifier)
        if document is None:
            raise ValueError('Documento não encontrado.')
        chunks = list(session.scalars(select(Chunk).where(Chunk.document_id == identifier)
                      .order_by(Chunk.position).offset(offset).limit(limit)))
        next_offset = offset + len(chunks)
        return {'document_id': str(identifier), 'name': document.name,
                'total_chunks': document.chunk_count,
                'next_offset': next_offset if next_offset < document.chunk_count else None,
                'chunks': [{'position': c.position, 'page': c.page, 'content': c.content} for c in chunks]}
