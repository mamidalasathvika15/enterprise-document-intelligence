from io import BytesIO
from pathlib import Path
import pytest
import fitz
from docx import Document
from fastapi.testclient import TestClient
from backend.documents import build_chunks, split_text, DocumentError
from backend.store import SQLiteStore
from backend.rag import RAGService, NO_ANSWER
from backend.main import app, service_dependency

@pytest.fixture
def service(tmp_path):
    return RAGService(SQLiteStore(tmp_path/'test.sqlite3'))

@pytest.fixture
def client(service):
    app.dependency_overrides[service_dependency]=lambda:service
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def test_chunking():
    parts=list(split_text(' '.join(f'word{i}' for i in range(400)),size=100,overlap=20))
    assert len(parts)>1 and all(0<len(p)<=100 for p in parts)
    assert 'word399' in parts[-1]


def test_pdf():
    with fitz.open() as doc:
        doc.new_page().insert_text((72,72),'Annual leave is 24 days.')
        doc.new_page().insert_text((72,72),'Meal allowance is 1200 rupees.')
        data=doc.tobytes()
    _,chunks=build_chunks('sample.pdf',data)
    assert [c.location for c in chunks]==['Page 1','Page 2']
    assert '1200' in chunks[1].text


def test_docx():
    doc=Document(); doc.add_paragraph('Password review every 90 days.')
    table=doc.add_table(rows=1,cols=2); table.cell(0,0).text='Allowance'; table.cell(0,1).text='1200'
    b=BytesIO(); doc.save(b)
    _,chunks=build_chunks('test.docx',b.getvalue())
    assert any(c.location=='Table 1' and '1200' in c.text for c in chunks)

@pytest.mark.parametrize('name,data',[('bad.exe',b'abc'),('empty.txt',b''),('bad.pdf',b'abc'),('blank.txt',b'   ')])
def test_bad_files(name,data):
    with pytest.raises(DocumentError):
        build_chunks(name,data)


def test_api_workflow(client):
    data=b'Annual leave is 24 days. Annual leave requests need approval.'
    r=client.post('/documents/upload',files={'file':('policy.txt',data,'text/plain')})
    assert r.status_code==200 and not r.json()['duplicate']
    doc_id=r.json()['document_id']
    assert client.post('/documents/upload',files={'file':('same.txt',data)}).json()['duplicate']
    assert len(client.get('/documents').json()['documents'])==1
    r=client.post('/ask',json={'question':'How many annual leave days?'})
    assert r.status_code==200 and '24 days' in r.json()['answer'] and r.json()['sources'][0]['filename']=='policy.txt'
    assert client.post('/ask',json={'question':'volcano eruption magma'}).json()['answer']==NO_ANSWER
    assert client.post('/ask',json={'question':'   '}).status_code==422
    assert client.delete('/documents/'+doc_id).status_code==200
    assert client.get('/documents').json()['documents']==[]
    assert client.delete('/documents/'+doc_id).status_code==404


def test_persistence_and_filter(service,tmp_path):
    a=service.ingest('a.txt',b'Annual leave is 24 days.')
    b=service.ingest('b.txt',b'Annual leave is 15 days.')
    reopened=RAGService(SQLiteStore(tmp_path/'test.sqlite3'))
    r=reopened.ask('annual leave',1,document_ids=[b['document_id']])
    assert len(reopened.store.documents())==2
    assert '15 days' in r['answer'] and '24 days' not in r['answer']

@pytest.mark.parametrize('answer,expected',[('Employees receive 24 days [1].','citations_present'),('Employees receive 24 days [9].','invalid_or_missing_citations'),('Employees receive 24 days.','invalid_or_missing_citations'),(NO_ANSWER,'insufficient_evidence')])
def test_generator_contract(service,answer,expected):
    class FakeGenerator:
        def generate(self,question,sources,history):
            assert sources[0]['source_id']==1
            return answer
    service.ingest('leave.txt',b'Annual leave is 24 days.')
    service.generator=FakeGenerator()
    r=service.ask('annual leave')
    assert r['grounding']==expected
