"""Only this adapter knows the inference server's HTTP protocol."""
from urllib.parse import urlparse
import httpx
from .config import settings


class LocalModelFailure(Exception):
    pass


def request_model(path: str, payload: dict) -> dict:
    url = urlparse(settings.ollama_url)
    if url.scheme != 'http' or url.hostname not in {'localhost', '127.0.0.1', '::1'} or url.username or url.password:
        raise LocalModelFailure('OLLAMA_URL deve apontar para HTTP em localhost.')
    if 'cloud' in payload.get('model', '').lower():
        raise LocalModelFailure('Modelos de nuvem estão desativados.')
    try:
        with httpx.Client(timeout=httpx.Timeout(300, connect=5), trust_env=False) as client:
            response = client.post(settings.ollama_url.rstrip('/') + path, json=payload)
            response.raise_for_status()
            return response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise LocalModelFailure('O modelo local não respondeu. Verifique docker compose, os modelos instalados e a memória disponível.') from exc
