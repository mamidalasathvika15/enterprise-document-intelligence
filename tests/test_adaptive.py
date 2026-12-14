import pytest
from backend.adaptive import AdaptiveRAGService, fallback_queries, plan
from backend.rag import NO_ANSWER, GeminiGenerator
from backend.store import SQLiteStore, Hit
from types import SimpleNamespace

class LocalStore(SQLiteStore):
    def search(self,question,k,document_ids=None):
        return [Hit(h.chunk, h.score) for h in super().search(question,k,document_ids)]

class Fake:
    def __init__(self, queries, claims=(), supported=(), missing=(), review_missing=()):
        self.queries=queries; self.claims=list(claims); self.supported=list(supported); self.missing=list(missing); self.review_missing=list(review_missing)
    def structured(self,instruction,data):
        if 'plan document search' in instruction: return {'queries':self.queries}
        if 'Review candidate claims' in instruction: return {'supported_indices':self.supported,'missing':self.review_missing}
        return {'claims':self.claims,'missing':self.missing}

@pytest.fixture
def service(tmp_path):
    s=AdaptiveRAGService(LocalStore(tmp_path/'db.sqlite'),mode='ai',min_similarity=.30)
    s.ingest('hardware.txt',b'The sensor sampling interval is 15 seconds. The device is powered by a lithium battery.')
    s.ingest('biology.txt',b'The trial incubation temperature is 37 degrees Celsius. Samples are stored in glass tubes.')
    s.ingest('logistics.txt',b'The shipment pickup window begins at 08:00. The delivery route is Route 7.')
    return s

def test_independent_multi_query(service):
    service.generator=Fake(['sensor sampling interval','trial incubation temperature','shipment pickup window'])
    sources,meta=service.retrieve_adaptive('Compare sampling, incubation and pickup timing',5)
    assert {s['filename'] for s in sources}=={'hardware.txt','biology.txt','logistics.txt'}
    assert len({s['source_id'] for s in sources})==len(sources) and meta['planner']=='llm'

def test_scope(service):
    service.generator=Fake(['sensor sampling interval','trial incubation temperature'])
    did=next(d['document_id'] for d in service.store.documents() if d['filename']=='hardware.txt')
    sources,_=service.retrieve_adaptive('sampling and incubation',5,[did])
    assert sources and {s['document_id'] for s in sources}=={did}

def test_bad_plan_fallback():
    queries,kind=plan(Fake([None,123]),'sampling interval and pickup window',[])
    assert kind=='local_fallback' and len(queries)>1

def test_plan_budget():
    queries,kind=plan(Fake([str(i) for i in range(20)]),'question',[])
    assert len(queries)==4 and kind=='llm'

def test_verified_quote(service):
    service.generator=Fake(['sensor sampling interval'],[{'text':'The interval is 15 seconds.','evidence':[{'source_id':1,'quote':'The sensor sampling interval is 15 seconds.'}]}],[0])
    result=service.ask('sensor sampling interval')
    assert result['grounding']=='model_reviewed_evidence' and '[1]' in result['answer'] and result['evidence_quotes']

def test_fabricated_quote_rejected(service):
    service.generator=Fake(['sensor sampling interval'],[{'text':'The interval is 30 seconds.','evidence':[{'source_id':1,'quote':'The sensor sampling interval is 30 seconds.'}]}],[0])
    assert service.ask('sensor sampling interval')['answer']==NO_ANSWER

def test_review_rejects_related_not_supported(service):
    service.generator=Fake(['sensor sampling interval'],[{'text':'The battery lasts 30 days.','evidence':[{'source_id':1,'quote':'The device is powered by a lithium battery.'}]}],[])
    assert service.ask('How long does the battery last?')['answer']==NO_ANSWER

def test_partial(service):
    service.generator=Fake(['sensor sampling interval'],[{'text':'The interval is 15 seconds.','evidence':[{'source_id':1,'quote':'The sensor sampling interval is 15 seconds.'}]}],[0],['Battery lifespan'])
    result=service.ask('sampling interval and battery lifespan')
    assert result['grounding']=='partial_evidence' and 'Battery lifespan' in result['answer']

def test_retry_transient(monkeypatch):
    class Temporary(Exception): code=503
    class Client:
        attempts=0
        def generate_content(self,**kwargs):
            self.attempts+=1
            if self.attempts==1: raise Temporary()
            return SimpleNamespace(text='ok')
    g=GeminiGenerator.__new__(GeminiGenerator); g.model='test'; g.client=SimpleNamespace(models=Client())
    monkeypatch.setattr('time.sleep',lambda n:None)
    assert g._request('test',None)=='ok' and g.client.models.attempts==2
