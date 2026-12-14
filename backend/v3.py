"""Authenticated V3 API. Legacy V2 API is retained only for regression tests."""
import re, time, logging
from pathlib import Path
from contextlib import contextmanager
from functools import lru_cache
from fastapi import FastAPI, Depends, HTTPException, UploadFile, File
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from . import main as v2
from .security import Workspace
from .agent import route
from .telemetry import usage
from .documents import build_chunks

log=logging.getLogger(__name__)
app=FastAPI(title='Enterprise Document Intelligence V3.1',version='3.1.0')
bearer=HTTPBearer(auto_error=False)

@app.exception_handler(RequestValidationError)
async def validation_error(request,exc):
    return JSONResponse(status_code=422,content={'detail':'Invalid request fields. Check required fields and length limits.'})

@lru_cache(maxsize=1)
def workspace(): return Workspace(v2.get_settings().data_dir)

def user(credentials: HTTPAuthorizationCredentials | None=Depends(bearer)):
    identity=workspace().verify(credentials.credentials) if credentials else None
    if not identity: raise HTTPException(401,'Sign in again.',headers={'WWW-Authenticate':'Bearer'})
    return identity

def admin(identity=Depends(user)):
    if identity['role']!='admin': raise HTTPException(403,'Administrator access required.')
    return identity

class Login(BaseModel):
    username:str=Field(min_length=1,max_length=40)
    password:str=Field(min_length=1,max_length=128)

class Account(Login):
    role: str='reader'

@app.get('/health')
def health(): return dict(v2.health(),version='3.1.0',initialized=workspace().has_users())

@app.post('/auth/login')
def login(body:Login):
    identity=workspace().authenticate(body.username,body.password)
    if not identity: raise HTTPException(401,'Invalid username or password.')
    return dict(identity,access_token=workspace().token(identity),token_type='bearer')

@app.get('/auth/me')
def me(identity=Depends(user)): return identity

@app.post('/auth/users')
def create_account(body:Account,identity=Depends(admin)):
    try: return workspace().create_user(body.username,body.password,body.role)
    except ValueError as exc: raise HTTPException(400,str(exc)) from exc

@app.get('/documents')
def documents(identity=Depends(user),service=Depends(v2.service_dependency)): return v2.documents(service)

@app.post('/documents/upload')
def upload(file:UploadFile=File(...),identity=Depends(admin),service=Depends(v2.service_dependency)): return v2.upload(file,service)

@app.delete('/documents/{document_id}')
def delete(document_id:str,identity=Depends(admin),service=Depends(v2.service_dependency)): return v2.delete(document_id,service)

@contextmanager
def observed(identity,operation):
    start=time.perf_counter(); tokens={}; ctx=usage.set(tokens); ok=False
    try:
        yield
        ok=True
    finally:
        usage.reset(ctx)
        workspace().record(identity['username'],operation,round((time.perf_counter()-start)*1000,2),ok,tokens)

@app.get('/chats')
def chats(identity=Depends(user)):
    return {'chats':workspace().chats(identity['username'],v2.get_settings().mode)}

@app.delete('/chats')
def clear(identity=Depends(user)):
    workspace().clear(identity['username'],v2.get_settings().mode)
    return {'deleted':True}

@app.post('/ask')
def ask(body:v2.Question,identity=Depends(user),service=Depends(v2.service_dependency)):
    # Ignore caller-supplied history; only authenticated user's persisted conversation is used.
    history=[]
    for row in workspace().chats(identity['username'],service.mode,4):
        history.extend([{'role':'user','content':row['question']},{'role':'assistant','content':row['result']['answer'][:6000]}])
    try:
        with observed(identity,'ask'):
            result=route(service,body.question,body.top_k,body.document_ids,history)
            workspace().save_chat(identity['username'],service.mode,body.question,result)
        return result
    except ValueError as exc: raise HTTPException(400,str(exc)) from exc
    except Exception as exc:
        log.warning('V3 ask failed (%s)',type(exc).__name__)
        raise HTTPException(502,'Question answering failed. Check Gemini, quota and index.') from exc

@app.post('/search')
def search(body:v2.Question,identity=Depends(user),service=Depends(v2.service_dependency)):
    return v2.search(body,service)

@app.post('/analyze')
def analyze(body:v2.AnalysisRequest,identity=Depends(user),service=Depends(v2.service_dependency)):
    with observed(identity,body.operation): return v2.analyze(body,service)

@app.get('/metrics')
def metrics(identity=Depends(user)):
    rows=workspace().metrics(None if identity['role']=='admin' else identity['username'])
    n=len(rows)
    return {'requests':n,'successful':sum(r['ok'] for r in rows),'average_ms':round(sum(r['latency_ms'] for r in rows)/n,2) if n else None,'prompt_tokens':sum(r['prompt_tokens'] or 0 for r in rows),'output_tokens':sum(r['output_tokens'] or 0 for r in rows),'requests_with_usage':sum(r['prompt_tokens'] is not None or r['output_tokens'] is not None for r in rows),'recent':rows[:50],'scope':'last 500 observed requests; token totals only where provider returned usage'}

# Retrieval-only benchmark: no generation or planner calls, no quota use.
@app.post('/evaluate')
def evaluate(identity=Depends(admin),service=Depends(v2.service_dependency)):
    from scripts.evaluate import CASES
    root=Path(__file__).resolve().parents[1]/'sample_documents'
    ids=[build_chunks(p.name,p.read_bytes())[0] for p in sorted(root.glob('*.txt'))]
    if not set(ids).issubset({d['document_id'] for d in service.store.documents()}):
        raise HTTPException(400,'Load bundled demo documents first.')
    if service.mode!='ai': raise HTTPException(400,'Evaluation requires AI mode.')
    rows=[]
    with observed(identity,'evaluation'):
        for question,expected,pattern in CASES:
            start=time.perf_counter()
            try:
                baseline=[h.chunk.filename for h in service.store.search(question,5,ids) if h.score>=service.min_similarity]
                sources,_,_=service.retrieve(question,5,ids,[])
                ranked=[s['filename'] for s in sources]
                rows.append({'question':question,'expected_document':expected,'semantic_hit':expected in baseline if expected else None,'hybrid_hit':expected in ranked if expected else None,'reciprocal_rank':1/(ranked.index(expected)+1) if expected in ranked else (0 if expected else None),'no_passages':not ranked,'status':'ok','latency_ms':round((time.perf_counter()-start)*1000,2)})
            except Exception as exc:
                rows.append({'question':question,'expected_document':expected,'status':'error','error':type(exc).__name__})
    pos=[r for r in rows if r['expected_document'] and r['status']=='ok']; neg=[r for r in rows if not r['expected_document'] and r['status']=='ok']
    def mean(key,group): return sum(r[key] for r in group)/len(group) if group else None
    return {'cases':rows,'positives':len(pos),'negatives':len(neg),'errors':sum(r['status']=='error' for r in rows),'semantic_recall':mean('semantic_hit',pos),'hybrid_recall':mean('hybrid_hit',pos),'mrr':mean('reciprocal_rank',pos),'no_passages_rate':mean('no_passages',neg),'note':'Local V3 baseline retrieval comparison only; not adaptive planner performance, answer accuracy or abstention. Use the CLI adaptive benchmark for V3.1.'}
