from dataclasses import dataclass, asdict
from pathlib import Path
from io import BytesIO
import hashlib
import re
from zipfile import ZipFile
import pymupdf as fitz
from docx import Document

class DocumentError(ValueError):
    pass

@dataclass(frozen=True)
class Chunk:
    id: str
    document_id: str
    filename: str
    location: str
    text: str

    def metadata(self):
        return {k: v for k, v in asdict(self).items() if k not in {'id', 'text'}}


def extract_sections(filename, data):
    ext = Path(filename).suffix.lower()
    try:
        if ext == '.pdf':
            with fitz.open(stream=data, filetype='pdf') as doc:
                if doc.needs_pass:
                    raise DocumentError('Password-protected PDFs are not supported.')
                if len(doc) > 300:
                    raise DocumentError('PDF limit: 300 pages.')
                return [(f'Page {i+1}', p.get_text(sort=True)) for i,p in enumerate(doc)]
        if ext == '.docx':
            with ZipFile(BytesIO(data)) as archive:
                if sum(i.file_size for i in archive.infolist()) > 50 * 1024 * 1024:
                    raise DocumentError('Expanded DOCX exceeds the size limit.')
            doc = Document(BytesIO(data))
            # Group paragraphs for useful context; preserve paragraph ranges.
            sections = []
            paragraphs = [p.text for p in doc.paragraphs]
            for i in range(0, len(paragraphs), 8):
                sections.append((f'Paragraphs {i+1}–{min(i+8,len(paragraphs))}', '\n'.join(paragraphs[i:i+8])))
            for i, table in enumerate(doc.tables, 1):
                sections.append((f'Table {i}', '\n'.join(' | '.join(c.text for c in row.cells) for row in table.rows)))
            return sections
        if ext in {'.txt', '.md'}:
            text = data.decode('utf-8-sig')
            lines = text.splitlines()
            return [(f'Lines {i+1}–{min(i+25,len(lines))}', '\n'.join(lines[i:i+25])) for i in range(0,len(lines),25)]
    except DocumentError:
        raise
    except Exception as exc:
        raise DocumentError('Unable to read this document. Check format, encoding or corruption.') from exc
    raise DocumentError('Supported formats: PDF, DOCX, TXT and MD.')


def split_text(text, size=700, overlap=120):
    if not 0 <= overlap < size:
        raise ValueError('Invalid chunk settings')
    text = re.sub(r'\s+', ' ', text).strip()
    start = 0
    while start < len(text):
        end = min(start+size, len(text))
        if end < len(text):
            boundary = text.rfind(' ', start+size//2, end)
            if boundary > start:
                end = boundary
        part = text[start:end].strip()
        if part:
            yield part
        if end == len(text):
            break
        start = max(start+1, end-overlap)


def build_chunks(filename, data):
    filename = filename.replace('\\','/').rsplit('/',1)[-1][:200]
    if not filename or not data:
        raise DocumentError('Empty file or filename.')
    document_id = hashlib.sha256(data).hexdigest()
    sections = extract_sections(filename, data)
    if sum(len(text) for _,text in sections) > 2_000_000:
        raise DocumentError('Extracted text exceeds 2 million characters.')
    chunks = []
    for location, text in sections:
        for part in split_text(text):
            chunks.append(Chunk(f'{document_id}:{len(chunks)}', document_id, filename, location, part))
    if not chunks:
        raise DocumentError('No readable text found. Scanned PDFs require OCR, which is not included.')
    if len(chunks) > 4000:
        raise DocumentError('Document exceeds 4000 chunks.')
    return document_id, chunks
