"""Local, transparent hybrid retrieval; no extra model or API call."""
import re
from dataclasses import dataclass
from .store import terms, lexical_similarity

ALIASES = [(r'\bpaid time off\b|\bpto\b|\bvacation(?:\s+(?:days|time|leave))?\b', 'annual leave'),
           (r'\bcarry\s+forward\b|\broll\s*over\b|\bcarried\s+forward\b', 'carry over'),
           (r'\bwork\s+from\s+home\b|\bwfh\b', 'remote work'),
           (r'\bmeal\s+allowance\b', 'meal reimbursement')]

def rewrite(question, history=()):
    q = question.strip()
    # Only clear referential follow-ups inherit earlier context; short independent questions do not.
    prev = next((h['content'] for h in reversed(history) if h['role']=='user'), '')
    if prev and re.match(r'^(?:and\b|what about (?:it|that|those|them)\b|(?:how|when|where|can|does|is|are|what)\b.{0,55}\b(?:it|they|them|that|those)\b)', q, re.I):
        q = prev + '\n' + q
    ambiguous = bool(re.search(r'\b(?:unused|remaining)\s+holidays?\b', q, re.I)) and not bool(re.search(r'\bpublic holidays?\b',q,re.I))
    if ambiguous:
        q = re.sub(r'\b(?:unused|remaining)\s+holidays?\b','unused annual leave',q,flags=re.I)
    for pattern, replacement in ALIASES:
        q = re.sub(pattern,replacement,q,flags=re.I)
    return q, ambiguous

@dataclass(frozen=True)
class Ranked:
    chunk: object
    score: float
    semantic: float
    lexical: float
    coverage: float


def hybrid_search(store, query, k, threshold, document_ids=None):
    # Semantic top candidates plus lexical candidates drawn from the same scoped index.
    semantic = store.search(query, max(20,k*4), document_ids)
    candidates = {h.chunk.id: [h.chunk,h.score] for h in semantic}
    qterms = set(terms(query))
    lexical = []
    for chunk in store.all_chunks(document_ids):
        shared = qterms & set(terms(chunk.text))
        coverage = len(shared)/len(qterms) if qterms else 0
        lex = lexical_similarity(query,chunk.text)
        if shared:
            lexical.append((coverage,lex,chunk))
    lexical.sort(key=lambda x:(-x[0],-x[1],x[2].id))
    for _,_,chunk in lexical[:max(20,k*4)]:
        candidates.setdefault(chunk.id,[chunk,0.0])
    ranked=[]
    for chunk, sem in candidates.values():
        shared=qterms & set(terms(chunk.text))
        coverage=len(shared)/len(qterms) if qterms else 0
        lex=lexical_similarity(query,chunk.text)
        # Gate lexical-only hits on more than a single incidental word.
        lexical_match=(len(shared)>=2 and coverage>=0.40 and lex>=0.08)
        if sem>=threshold or lexical_match:
            score=0.65*max(0,sem)+0.20*coverage+0.15*lex
            ranked.append(Ranked(chunk,score,sem,lex,coverage))
    return sorted(ranked,key=lambda h:(-h.score,h.chunk.id))[:k]
