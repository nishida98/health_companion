import math
from .config import EMBEDDING_MODEL, DIMENSIONS
from .local_models import request_model, LocalModelFailure

class EmbeddingFailure(LocalModelFailure):
    pass

def embed(texts: list[str]) -> list[list[float]]:
    vectors = []
    try:
        for offset in range(0, len(texts), 16):
            batch = texts[offset:offset + 16]
            data = request_model('/api/embed', {
                'model': EMBEDDING_MODEL, 'input': batch,
                'truncate': False, 'keep_alive': 0,
            })['embeddings']
            if len(data) != len(batch):
                raise ValueError('Unexpected embedding count')
            for vector in data:
                if len(vector) != DIMENSIONS or not all(math.isfinite(v) for v in vector) or not any(vector):
                    raise ValueError('Invalid embedding')
            vectors.extend(data)
    except (LocalModelFailure, ValueError, KeyError, TypeError) as exc:
        raise EmbeddingFailure('Falha nos embeddings locais. Verifique o Ollama, o modelo instalado e sua dimensão.') from exc
    return vectors
