from io import BytesIO
from pathlib import Path
from pypdf import PdfReader

MAX_BYTES = 10 * 1024 * 1024
MAX_CHARS = 500_000

def extract_chunks(name: str, data: bytes) -> list[dict]:
    suffix = Path(name).suffix.lower()
    if suffix not in {'.pdf', '.txt', '.md'}:
        raise ValueError('Use PDF, TXT ou MD.')
    if not data:
        raise ValueError('O arquivo está vazio.')
    if len(data) > MAX_BYTES:
        raise ValueError('O limite é 10 MB por arquivo.')
    if suffix == '.pdf':
        try:
            reader = PdfReader(BytesIO(data))
            if reader.is_encrypted:
                raise ValueError('PDF protegido por senha não é suportado.')
            if len(reader.pages) > 300:
                raise ValueError('O limite é 300 páginas.')
            pages = []
            total = 0
            for number, page in enumerate(reader.pages, 1):
                content = page.extract_text() or ''
                total += len(content)
                if total > MAX_CHARS:
                    raise ValueError('O limite é 500 mil caracteres extraídos.')
                pages.append((number, content))
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError('Não foi possível ler este PDF.') from exc
    else:
        try:
            pages = [(None, data.decode('utf-8-sig'))]
        except UnicodeDecodeError as exc:
            raise ValueError('Salve o arquivo de texto em UTF-8.') from exc
    if sum(len(text) for _, text in pages) > MAX_CHARS:
        raise ValueError('O limite é 500 mil caracteres extraídos.')
    chunks = []
    for page, text in pages:
        text = text.replace('\x00', '').strip()
        # 1,200 characters with 200 characters of overlap, preserving PDF pages.
        for start in range(0, len(text), 1000):
            content = text[start:start + 1200].strip()
            if content:
                chunks.append(dict(content=content, page=page, position=len(chunks)))
            if start + 1200 >= len(text):
                break
    if not chunks:
        raise ValueError('Nenhum texto encontrado. PDFs digitalizados precisam de OCR, ainda não disponível.')
    return chunks
