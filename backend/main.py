from functools import lru_cache
import logging
from typing import Literal
from fastapi import FastAPI, Depends, UploadFile, File, HTTPException
from pydantic import BaseModel, Field, field_validator
from .config import Settings
from .documents import DocumentError
from .store import SQLiteStore, ChromaStore
from .rag import RAGService, GeminiGenerator
from .adaptive import AdaptiveRAGService

log = logging.getLogger(__name__)
app = FastAPI(title='Enterprise Document Intelligence Assistant',version='2.0.0')

@lru_cache(maxsize=1)
def get_settings():
    return Settings.from_env()

@lru_cache(maxsize=1)
def get_service():
    cfg = get_settings()
    cfg.data_dir.mkdir(parents=True,exist_ok=True)
    if cfg.mode=='ai':
        if not cfg.api_key:
            raise RuntimeError('Set GEMINI_API_KEY in .env or switch to demo mode.')
        return AdaptiveRAGService(ChromaStore(cfg.data_dir/'chroma'),mode='ai',generator=GeminiGenerator(cfg.api_key,cfg.gemini_model),min_similarity=cfg.min_similarity)
    return RAGService(SQLiteStore(cfg.data_dir/'demo.sqlite3'))

def service_dependency():
    try:
        return get_service()
    except (ImportError, RuntimeError) as exc:
        log.warning('Service initialization failed (%s)',type(exc).__name__)
        raise HTTPException(503,'AI initialization failed. Check .env, AI dependencies and model download. See README.') from exc
    except Exception as exc:
        log.warning('Service initialization failed (%s)',type(exc).__name__)
        raise HTTPException(503,'Service initialization failed. Check configuration and local storage.') from exc

class Message(BaseModel):
    role: Literal['user','assistant']
    content: str = Field(min_length=1,max_length=6000)

class Question(BaseModel):
    question: str = Field(min_length=1,max_length=2000)
    top_k: int = Field(default=5,ge=1,le=10)
    document_ids: list[str] | None = Field(default=None,max_length=100)
    history: list[Message] = Field(default_factory=list,max_length=8)

    @field_validator('question')
    @classmethod
    def not_blank(cls,v):
        if not v.strip():
            raise ValueError('Question must not be blank')
        return v.strip()

@app.get('/')
def home():
    return {'application':'EDIA','docs':'/docs','health':'/health'}

@app.get('/health')
def health():
    cfg = get_settings()
    return {'status':'running','mode':cfg.mode,'gemini_configured':bool(cfg.api_key),'model':cfg.gemini_model if cfg.mode=='ai' else None,'note':'Process health only; /documents checks index initialization.'}

@app.get('/documents')
def documents(service=Depends(service_dependency)):
    return {'documents':service.store.documents()}

@app.post('/documents/upload')
def upload(file: UploadFile=File(...),service=Depends(service_dependency)):
    try:
        data = file.file.read(get_settings().max_upload_bytes+1)
        if len(data)>get_settings().max_upload_bytes:
            raise HTTPException(413,'Maximum file size is 10 MB.')
        return service.ingest(file.filename or '',data)
    except DocumentError as exc:
        raise HTTPException(400,str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:
        log.warning('Indexing failed (%s)',type(exc).__name__)
        raise HTTPException(500,'Indexing failed. Check model, disk space and local configuration.') from exc
    finally:
        file.file.close()

@app.delete('/documents/{document_id}')
def delete(document_id: str,service=Depends(service_dependency)):
    with service.lock:
        if not service.store.delete(document_id):
            raise HTTPException(404,'Document not found.')
    return {'deleted':True,'document_id':document_id}

@app.post('/ask')
def ask(body: Question,service=Depends(service_dependency)):
    try:
        return service.ask(body.question,body.top_k,body.document_ids,[m.model_dump() for m in body.history])
    except Exception as exc:
        log.warning('Question answering failed (%s)',type(exc).__name__)
        raise HTTPException(502,'Question answering failed. Check API key, model availability, quota, network or local index.') from exc

class AnalysisRequest(BaseModel):
    operation: Literal['summarize','compare']
    document_ids: list[str] = Field(min_length=1,max_length=12)

@app.post('/search')
def search(body: Question,service=Depends(service_dependency)):
    try:
        sources,query,ambiguous=service.retrieve(body.question,body.top_k,body.document_ids,[m.model_dump() for m in body.history])
        return {'sources':sources,'search_query':query,'ambiguous_query':ambiguous,'mode':service.mode}
    except Exception as exc:
        log.warning('Search failed (%s)',type(exc).__name__)
        raise HTTPException(502,'Search failed. Check local index and embedding model.') from exc

@app.post('/analyze')
def analyze(body: AnalysisRequest,service=Depends(service_dependency)):
    if service.mode!='ai':
        raise HTTPException(400,'Enable AI mode for summaries and comparisons.')
    try:
        return service.analyze(body.operation,body.document_ids)
    except ValueError as exc:
        raise HTTPException(400,str(exc)) from exc
    except Exception as exc:
        log.warning('Analysis failed (%s)',type(exc).__name__)
        raise HTTPException(502,'Analysis failed. Check model access and local index.') from exc
