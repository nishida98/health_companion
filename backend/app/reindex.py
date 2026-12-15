"""Stop the API, change embedding settings, then run python -m app.reindex.

All changes commit together; failures preserve the previous index and metadata.
The transaction locks the index to prevent concurrent uploads/deletions.
"""
import json
from sqlalchemy import text
from .db import engine
from .config import EMBEDDING_MODEL, DIMENSIONS
from .embeddings import embed


def main():
    with engine.begin() as conn:
        if not conn.execute(text("SELECT to_regclass('local_ai.chunks')")).scalar():
            raise RuntimeError('Inicie a API uma vez para criar o índice local.')
        conn.execute(text('LOCK TABLE local_ai.documents, local_ai.chunks IN ACCESS EXCLUSIVE MODE'))
        chunks = conn.execute(text('SELECT id, content FROM local_ai.chunks ORDER BY document_id, position')).mappings().all()
        vectors = embed([chunk['content'] for chunk in chunks])
        # PostgreSQL transactional DDL restores the original column on any failure.
        conn.execute(text('ALTER TABLE local_ai.chunks ALTER COLUMN embedding DROP NOT NULL'))
        conn.execute(text(f'ALTER TABLE local_ai.chunks ALTER COLUMN embedding TYPE vector({int(DIMENSIONS)}) USING NULL'))
        for chunk, vector in zip(chunks, vectors, strict=True):
            conn.execute(text('UPDATE local_ai.chunks SET embedding=CAST(:embedding AS vector) WHERE id=:id'), {'id':chunk['id'], 'embedding':json.dumps(vector)})
        conn.execute(text('ALTER TABLE local_ai.chunks ALTER COLUMN embedding SET NOT NULL'))
        conn.execute(text('UPDATE local_ai.documents SET embedding_model=:model'), {'model':EMBEDDING_MODEL})
    print(f'{len(chunks)} trecho(s) reindexado(s) com {EMBEDDING_MODEL}, {DIMENSIONS} dimensões.')


if __name__ == '__main__':
    main()
