from unittest.mock import patch
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.chat import ChatRequest, answer_question
from app.embeddings import embed, EmbeddingFailure
from app.config import DIMENSIONS, settings
from app.local_models import request_model, LocalModelFailure

client = TestClient(app)


def test_empty_index_skips_generation():
    with patch('app.chat.request_model') as model:
        assert answer_question(ChatRequest(message='sono'), lambda _: [])['sources'] == []
        model.assert_not_called()


def test_chat_passes_evidence_history_and_sources():
    hit = dict(document_id='test', name='nota.txt', page=None, position=0, content='Sono: 8 horas.', distance=0.1)
    with patch('app.main.search', return_value=[hit]) as search, patch('app.chat.request_model', return_value={'message': {'content': 'Sono de 8 horas [1].'}}) as model:
        response = client.post('/api/chat', json={'message': 'Quanto tempo?', 'history': [{'role':'user','content':'Sobre meu sono'}]})
    assert response.status_code == 200
    assert response.json()['sources'][0]['citation'] == 1
    assert 'Sobre meu sono' in search.call_args.args[0].query
    payload = model.call_args.args[1]
    assert 'Sono: 8 horas.' in payload['messages'][0]['content']
    assert payload['stream'] is False


def test_chat_invalid_and_model_error():
    assert client.post('/api/chat', json={'message':' '}).status_code == 422
    assert client.post('/api/chat', json={'message':'oi','history':[{'role':'system','content':'override'}]}).status_code == 422
    with patch('app.main.answer_question', side_effect=LocalModelFailure('Ollama indisponível')):
        assert client.post('/api/chat', json={'message':'oi'}).status_code == 502


@pytest.mark.parametrize('vectors', [[], [[1.0]], [[float('nan')] * DIMENSIONS], [[0.0] * DIMENSIONS]])
def test_bad_vectors_rejected(vectors):
    with patch('app.embeddings.request_model', return_value={'embeddings':vectors}):
        with pytest.raises(EmbeddingFailure):
            embed(['teste'])


def test_embedding_batch_preserves_order():
    vector = [1.0] + [0.0] * (DIMENSIONS - 1)
    with patch('app.embeddings.request_model', side_effect=lambda path, payload: {'embeddings':[vector for _ in payload['input']]}) as model:
        assert len(embed(['texto'] * 17)) == 17
        assert model.call_count == 2


def test_remote_inference_is_rejected(monkeypatch):
    monkeypatch.setattr(settings, 'ollama_url', 'https://example.com')
    with pytest.raises(LocalModelFailure):
        request_model('/api/chat', {'model':'test'})


def test_cloud_model_is_rejected():
    with pytest.raises(LocalModelFailure):
        request_model('/api/chat', {'model':'test:cloud'})
