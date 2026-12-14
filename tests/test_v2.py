import pytest
from backend.retrieval import rewrite, hybrid_search
from backend.store import SQLiteStore, Hit
from backend.rag import RAGService, NO_ANSWER
from backend.main import app, service_dependency
from fastapi.testclient import TestClient

class LowSemanticStore(SQLiteStore):
    def search(self,question,k,document_ids=None):
        return [Hit(c,0.10) for c in self.all_chunks(document_ids)][:k]

@pytest.fixture
def service(tmp_path):
    s=RAGService(LowSemanticStore(tmp_path/'v2.sqlite'),mode='ai')
    s.ingest('employee.txt',b'Annual leave: unused annual leave can be carried over up to six days. Annual leave is 24 days.')
    s.ingest('security.txt',b'Passwords are reviewed every 90 days.')
    return s

@pytest.mark.parametrize('question,expected',[('unused vacation days','annual leave'),('paid time off','annual leave'),('work from home','remote work'),('carry forward','carry over')])
def test_rewrite(question,expected):
    assert expected in rewrite(question)[0]

def test_holiday_ambiguity():
    q,a=rewrite('Can I carry forward unused holidays?')
    assert a and 'unused annual leave' in q
    assert rewrite('How many public holidays?')==('How many public holidays?',False)

def test_unrelated_history():
    q,_=rewrite('Who is Google CEO?',[{'role':'user','content':'annual leave'}])
    assert q=='Who is Google CEO?'

def test_hybrid_rescues_low_semantic(service):
    sources,query,ambiguous=service.retrieve('Can I carry forward unused holidays?')
    assert ambiguous and sources[0]['filename']=='employee.txt'
    assert sources[0]['semantic']<.30 and sources[0]['coverage']>=.40

def test_hybrid_rejects_unrelated(service):
    assert service.ask('Who is the CEO of Google?')['answer']==NO_ANSWER

def test_hybrid_scope(service):
    doc=next(d for d in service.store.documents() if d['filename']=='security.txt')
    assert not service.retrieve('unused annual leave',document_ids=[doc['document_id']])[0]

def test_analysis_coverage(service):
    class Generator:
        def generate(self,question,sources,history):
            assert len(sources)==2
            return 'Annual leave and passwords are different topics [1] [2].'
    service.generator=Generator()
    ids=[d['document_id'] for d in service.store.documents()]
    result=service.analyze('compare',ids)
    assert not result['partial'] and result['reviewed_chunks']==2 and len(result['sources'])==2
    with pytest.raises(ValueError):service.analyze('compare',ids[:1])

def test_analysis_partial(service):
    for i in range(13):service.ingest(f'{i}.txt',f'Unique document {i} with details.'.encode())
    ids=[d['document_id'] for d in service.store.documents()][:12]
    # Add many passages to one selected document using a separate fixture document.
    big=service.ingest('big.txt',('long passage for review '*1000).encode())
    result=service.analyze('summarize',[big['document_id']])
    assert result['partial'] and result['reviewed_chunks']==12

def test_search_api(service):
    app.dependency_overrides[service_dependency]=lambda:service
    try:
        with TestClient(app) as c:
            r=c.post('/search',json={'question':'unused vacation days'})
            assert r.status_code==200 and r.json()['sources'][0]['filename']=='employee.txt'
            assert c.post('/analyze',json={'operation':'compare','document_ids':['unknown']}).status_code==400
    finally:app.dependency_overrides.clear()
