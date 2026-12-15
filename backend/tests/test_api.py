from unittest.mock import patch
from fastapi.testclient import TestClient
from app.main import app
from app.embeddings import EmbeddingFailure

# Without context manager: route tests intentionally don't initialize PostgreSQL.
client = TestClient(app)

def test_upload_passes_bytes_to_ingestion():
    with patch('app.main.ingest', return_value={'id':'test'}) as ingest:
        response = client.post('/api/documents', files={'file': ('note.txt', b'hello', 'text/plain')})
    assert response.status_code == 200
    ingest.assert_called_once_with('note.txt', b'hello')

def test_provider_failure_is_actionable():
    with patch('app.main.ingest', side_effect=EmbeddingFailure('Falha ao gerar embeddings.')):
        response = client.post('/api/documents', files={'file': ('note.txt', b'hello')})
    assert response.status_code == 502
    assert 'embeddings' in response.json()['detail']

def test_invalid_search_does_not_call_provider():
    with patch('app.main.embed') as embed:
        assert client.post('/api/search', json={'query':'  '}).status_code == 422
        assert client.post('/api/search', json={'query':'x', 'limit':21}).status_code == 422
        embed.assert_not_called()
