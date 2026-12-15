import os
import uuid
from unittest.mock import patch
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, func
from app.main import app
from app.db import Session, Chunk, Document
from app.config import DIMENSIONS
from app.embeddings import EmbeddingFailure

@pytest.mark.skipif(os.getenv('RUN_DB_TESTS') != '1', reason='Requires local PostgreSQL; set RUN_DB_TESTS=1')
def test_persistence_dedup_search_delete_and_failure():
    token = str(uuid.uuid4())
    vector = [1.0] + [0.0] * (DIMENSIONS - 1)
    document_id = None
    with TestClient(app) as client:
        try:
            with patch('app.main.embed', side_effect=lambda texts: [vector for _ in texts]) as embedding:
                response = client.post('/api/documents', files={'file':('test.txt', f'Sono e acompanhamento {token}'.encode())})
                assert response.status_code == 200, response.text
                document_id = response.json()['id']
                duplicate = client.post('/api/documents', files={'file':('copy.txt', f'Sono e acompanhamento {token}'.encode())})
                assert duplicate.json()['id'] == document_id
                assert embedding.call_count == 1
                assert any(doc['id'] == document_id for doc in client.get('/api/documents').json())
                results = client.post('/api/search', json={'query':'sono'}).json()
                assert any(hit['document_id'] == document_id and token in hit['content'] for hit in results)
            with Session() as session:
                before = session.scalar(select(func.count()).select_from(Document))
            with patch('app.main.embed', side_effect=EmbeddingFailure('Test failure')):
                assert client.post('/api/documents', files={'file':('failure.txt', token.encode())}).status_code == 502
            with Session() as session:
                assert session.scalar(select(func.count()).select_from(Document)) == before
            assert client.delete(f'/api/documents/{document_id}').status_code == 204
            assert client.delete(f'/api/documents/{document_id}').status_code == 404
            with Session() as session:
                assert session.scalar(select(func.count()).select_from(Chunk).where(Chunk.document_id == uuid.UUID(document_id))) == 0
        finally:
            if document_id:
                client.delete(f'/api/documents/{document_id}')
