from collections import Counter
from dataclasses import dataclass
from pathlib import Path
import math
import re
import sqlite3
from threading import RLock
from .documents import Chunk

STOP = set('a an the is are was were be been being to of in on at for from by with and or as it this that these those what which who when where why how can could should would does do did has have had my your their about please tell me much many'.split())

def terms(text):
    return Counter(w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOP)

def lexical_similarity(a,b):
    x,y = terms(a),terms(b)
    dot = sum(v*y[k] for k,v in x.items())
    norm = math.sqrt(sum(v*v for v in x.values())*sum(v*v for v in y.values()))
    return dot/norm if norm else 0.0

@dataclass(frozen=True)
class Hit:
    chunk: Chunk
    score: float

class SQLiteStore:
    """Lightweight demo: local persistence and lexical cosine, not semantic AI."""
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS chunks (id TEXT PRIMARY KEY, document_id TEXT, filename TEXT, location TEXT, text TEXT)')
            db.execute('CREATE INDEX IF NOT EXISTS doc_idx ON chunks(document_id)')

    def connect(self):
        # Connection context closes explicitly; sqlite's own context only commits.
        from contextlib import contextmanager
        @contextmanager
        def connection():
            db = sqlite3.connect(self.path, timeout=30)
            try:
                with db:
                    yield db
            finally:
                db.close()
        return connection()

    def documents(self):
        with self.connect() as db:
            rows = db.execute('SELECT document_id, filename, COUNT(*) FROM chunks GROUP BY document_id,filename ORDER BY filename').fetchall()
        return [dict(document_id=i,filename=f,chunks=n) for i,f,n in rows]

    def add(self,chunks):
        with self.connect() as db:
            db.executemany('INSERT OR IGNORE INTO chunks VALUES (?,?,?,?,?)', [(c.id,c.document_id,c.filename,c.location,c.text) for c in chunks])

    def delete(self,document_id):
        with self.connect() as db:
            return db.execute('DELETE FROM chunks WHERE document_id=?',(document_id,)).rowcount > 0

    def all_chunks(self,document_ids=None):
        with self.connect() as db:
            rows=db.execute('SELECT * FROM chunks ORDER BY id').fetchall()
        return [Chunk(*row) for row in rows if not document_ids or row[1] in document_ids]

    def search(self,question,k,document_ids=None):
        with self.connect() as db:
            rows = db.execute('SELECT * FROM chunks').fetchall()
        hits = [Hit(Chunk(*row), lexical_similarity(question,row[-1])) for row in rows if not document_ids or row[1] in document_ids]
        return sorted(hits,key=lambda h:(-h.score,h.chunk.id))[:k]

class ChromaStore:
    """Full AI mode; explicit embeddings and persistent cosine index."""
    def __init__(self,path):
        import chromadb
        from sentence_transformers import SentenceTransformer
        self.lock = RLock()
        self.model = SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2', device='cpu')
        self.client = chromadb.PersistentClient(path=str(path))
        self.collection = self.client.get_or_create_collection(name='edia_minilm_v1', embedding_function=None, configuration={'hnsw':{'space':'cosine'}})

    def embed(self,texts):
        with self.lock:
            return self.model.encode(texts,normalize_embeddings=True,show_progress_bar=False).tolist()

    def documents(self):
        with self.lock:
            groups = {}
            for m in self.collection.get(include=['metadatas'])['metadatas'] or []:
                item = groups.setdefault(m['document_id'],dict(document_id=m['document_id'],filename=m['filename'],chunks=0))
                item['chunks'] += 1
            return sorted(groups.values(),key=lambda x:x['filename'])

    def add(self,chunks):
        vectors = self.embed([c.text for c in chunks])
        with self.lock:
            try:
                for i in range(0,len(chunks),128):
                    batch = chunks[i:i+128]
                    self.collection.add(ids=[c.id for c in batch],documents=[c.text for c in batch],metadatas=[c.metadata() for c in batch],embeddings=vectors[i:i+128])
            except Exception:
                self.collection.delete(where={'document_id':chunks[0].document_id})
                raise

    def delete(self,document_id):
        with self.lock:
            existing = self.collection.get(where={'document_id':document_id},limit=1,include=[])
            if not existing['ids']:
                return False
            self.collection.delete(where={'document_id':document_id})
            return True

    def all_chunks(self,document_ids=None):
        kwargs={'where':{'document_id':{'$in':document_ids}}} if document_ids else {}
        with self.lock:
            r=self.collection.get(include=['documents','metadatas'],**kwargs)
        return sorted([Chunk(i,m['document_id'],m['filename'],m['location'],t) for i,t,m in zip(r['ids'],r['documents'],r['metadatas'])],key=lambda c:c.id)

    def search(self,question,k,document_ids=None):
        with self.lock:
            n = self.collection.count()
            if not n:
                return []
            kwargs = {'where':{'document_id':{'$in':document_ids}}} if document_ids else {}
            results = self.collection.query(query_embeddings=self.embed([question]),n_results=min(k,n),include=['documents','metadatas','distances'],**kwargs)
        return [Hit(Chunk(i,m['document_id'],m['filename'],m['location'],t), max(-1.0,min(1.0,1-float(d)))) for i,t,m,d in zip(results['ids'][0],results['documents'][0],results['metadatas'][0],results['distances'][0])]
