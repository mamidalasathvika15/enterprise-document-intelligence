from contextvars import ContextVar
usage=ContextVar('edia_usage',default=None)

def collect(response):
    target=usage.get()
    if target is None: return
    meta=getattr(response,'usage_metadata',None)
    if meta is None: return
    for dest,src in [('prompt','prompt_token_count'),('output','candidates_token_count')]:
        value=getattr(meta,src,None)
        if isinstance(value,int): target[dest]=target.get(dest,0)+value
