import pytest
from fastapi.testclient import TestClient
from backend import v3
from backend.config import Settings
from backend.security import Workspace
from backend.store import SQLiteStore
from backend.rag import RAGService, NO_ANSWER
from backend.agent import calculate, route
from backend.telemetry import collect, usage
from types import SimpleNamespace

@pytest.fixture
def api(tmp_path,monkeypatch):
    ws=Workspace(tmp_path)
    ws.create_user('admin','a-unique-test-password','admin',bootstrap=True)
    ws.create_user('reader','another-test-password','reader')
    service=RAGService(SQLiteStore(tmp_path/'demo.sqlite'))
    monkeypatch.setattr(v3,'workspace',lambda:ws)
    monkeypatch.setattr(v3.v2,'get_settings',lambda:Settings(data_dir=tmp_path))
    v3.app.dependency_overrides[v3.v2.service_dependency]=lambda:service
    with TestClient(v3.app) as client:
        def auth(name,pw):
            response=client.post('/auth/login',json={'username':name,'password':pw}); assert response.status_code==200
            return {'Authorization':'Bearer '+response.json()['access_token']}
        yield client,ws,service,auth('admin','a-unique-test-password'),auth('reader','another-test-password')
    v3.app.dependency_overrides.clear()

def test_unauthenticated(api):
    c,*_=api
    assert c.get('/health').status_code==200
    for endpoint in ['/documents','/chats','/metrics','/auth/me']:
        assert c.get(endpoint).status_code==401
    assert c.post('/ask',json={'question':'hello'}).status_code==401
    assert c.post('/auth/login',json={'username':'admin','password':'wrong'}).status_code==401

def test_roles(api):
    c,_,_,a,r=api
    files={'file':('policy.txt',b'Annual leave is 24 days.')}
    assert c.post('/documents/upload',headers=r,files=files).status_code==403
    doc=c.post('/documents/upload',headers=a,files=files).json()
    assert c.get('/documents',headers=r).json()['documents'][0]['filename']=='policy.txt'
    assert c.delete('/documents/'+doc['document_id'],headers=r).status_code==403
    assert c.post('/auth/users',headers=r,json={'username':'other','password':'a-valid-password','role':'admin'}).status_code==403
    assert c.post('/evaluate',headers=r).status_code==403
    assert c.delete('/documents/'+doc['document_id'],headers=a).status_code==200

def test_history_private_and_persistent(api):
    c,ws,s,a,r=api
    s.ingest('policy.txt',b'Annual leave is 24 days.')
    assert c.post('/ask',headers=a,json={'question':'Annual leave?'}).status_code==200
    assert c.get('/chats',headers=r).json()=={'chats':[]}
    assert len(Workspace(ws.directory).chats('admin','demo'))==1
    assert c.post('/ask',headers=r,json={'question':'Calculate: 2+3'}).json()['answer']=='Calculation result: 5'
    assert c.delete('/chats',headers=r).status_code==200
    assert len(c.get('/chats',headers=a).json()['chats'])==1

def test_token_tampering_and_expiry(api,monkeypatch):
    c,ws,_,a,_=api
    token=a['Authorization'].split()[1]
    head,payload,sig=token.split('.')
    assert ws.verify(head+'.'+payload+'.'+('A' if sig[0]!='A' else 'B')+sig[1:]) is None
    import backend.security as sec
    future=sec.time.time()+9*3600
    monkeypatch.setattr(sec.time,'time',lambda:future)
    assert ws.verify(token) is None

def test_bootstrap_no_second_admin(api):
    _,ws,*_=api
    with pytest.raises(ValueError): ws.create_user('other','a-valid-password','admin',bootstrap=True)

def test_metrics_scoping(api):
    c,_,_,a,r=api
    assert c.post('/ask',headers=a,json={'question':'Calculate: 3+4'}).status_code==200
    assert c.post('/ask',headers=r,json={'question':'Calculate: 1/0'}).status_code==400
    assert c.get('/metrics',headers=a).json()['requests']==2
    data=c.get('/metrics',headers=r).json(); assert data['requests']==1 and data['successful']==0

@pytest.mark.parametrize('expr,expected',[('1200+5000',6200),('-(3+4)*2',-14),('5/2',2.5)])
def test_calculator(expr,expected): assert calculate(expr)==expected

@pytest.mark.parametrize('expr',['__import__("os")','2**8','1/0','1e100','2//3'])
def test_calculator_rejects(expr):
    with pytest.raises(ValueError): calculate(expr)

def test_router_retry_and_analysis():
    class Stub:
        mode='ai'
        def ask(self,q,k,ids,h): return {'answer':NO_ANSWER,'retrieved_count':0} if h else {'answer':'ok','retrieved_count':1}
        def analyze(self,op,ids): return {'answer':op}
    stub=Stub()
    assert route(stub,'Summarize selected documents',5,['a'],[])['tool']=='summarize'
    assert route(stub,'Compare selected documents',5,['a','b'],[])['tool']=='compare'
    out=route(stub,'What about that?',5,None,[{'role':'user','content':'previous'}])
    assert out['trace']==['search','search_without_history'] and out['answer']=='ok'

def test_usage_collection():
    data={}; t=usage.set(data)
    try:
        collect(SimpleNamespace(usage_metadata=SimpleNamespace(prompt_token_count=100,candidates_token_count=20)))
        collect(SimpleNamespace(usage_metadata=SimpleNamespace(prompt_token_count=50,candidates_token_count=10)))
        assert data=={'prompt':150,'output':30}
    finally: usage.reset(t)
