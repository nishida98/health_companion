import pytest
from io import BytesIO
from pypdf import PdfWriter
from app.ingestion import extract_chunks, MAX_BYTES

@pytest.mark.parametrize('name,data', [('bad.exe', b'a'), ('empty.txt', b' '), ('bad.txt', b'\xff'), ('big.txt', b'a'*(MAX_BYTES+1)), ('bad.pdf', b'not pdf')])
def test_reject_invalid_documents(name, data):
    with pytest.raises(ValueError):
        extract_chunks(name, data)

def test_overlap_and_metadata():
    text = ''.join(str(i%10) for i in range(2500))
    chunks = extract_chunks('note.md', text.encode())
    assert len(chunks) == 3
    assert chunks[0]['content'][-200:] == chunks[1]['content'][:200]
    assert chunks[-1]['content'] == text[2000:]
    assert [c['position'] for c in chunks] == [0,1,2]
    assert all(c['page'] is None for c in chunks)

def test_blank_pdf_needs_ocr():
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    stream = BytesIO()
    writer.write(stream)
    with pytest.raises(ValueError, match='OCR'):
        extract_chunks('scan.pdf', stream.getvalue())
