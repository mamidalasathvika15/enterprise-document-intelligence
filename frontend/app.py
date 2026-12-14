import os
from pathlib import Path
import requests
import streamlit as st
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1]/'.env')
API = os.getenv('EDIA_API_URL','http://127.0.0.1:8003').rstrip('/')
st.set_page_config(page_title='EDIA 3.1 | Document Intelligence',page_icon='📚',layout='wide')


def call(method,path,**kwargs):
    token=st.session_state.get('token')
    headers={'Authorization':f'Bearer {token}'} if token else {}
    response = requests.request(method,API+path,timeout=(5,600),headers=headers,**kwargs)
    if not response.ok:
        try:
            detail=response.json().get('detail',response.reason)
        except ValueError:
            detail=response.reason
        raise RuntimeError(str(detail))
    return response.json()


def show_answer(result):
    st.markdown(result['answer'])
    if result.get('trace'): st.caption('Tool route: '+' → '.join(result['trace']))
    if result.get('search_query'):
        with st.expander('Retrieval details'):
            st.write(result['search_query'])
            st.caption(f"Method: {result.get('retrieval')} · Candidate passages: {result['retrieved_count']}")
    if result.get('planning'):
        with st.expander('Query plan and recovery'):
            st.json(result['planning'])
            st.caption('Model-reviewed evidence is not a guarantee of correctness.')
    if result.get('evidence_quotes'):
        with st.expander('Verified quote matches'):
            for item in result['evidence_quotes']:
                st.text(f"[{item['source_id']}] {item['quote']}")
    if result.get('operation'):
        st.caption(f"Reviewed {result['reviewed_chunks']} of {result['total_chunks']} chunks.")
        if result['partial']:
            st.warning('Partial review: only the first 12 distributed chunks were analyzed; not a complete document summary.')
    if result['sources']:
        st.caption('Source passages • ranking scores are not answer confidence')
        for s in result['sources']:
            label=f"[{s['source_id']}] {s['filename']} · {s['location']}"
            if s.get('score') is not None:
                label+=f" · rank {s['score']:.2f}"
            with st.expander(label):
                if 'semantic' in s:
                    st.caption(f"Semantic {s['semantic']:.3f} · Lexical {s['lexical']:.3f} · Query coverage {s['coverage']:.3f}")
                st.text(s['text'])

st.title('📚 Enterprise Document Intelligence')
st.caption('WORKSPACE / VERSION 3.1')
st.caption('Search your documents. Ask grounded questions. Inspect the evidence.')
try:
    health=call('GET','/health')
except (requests.RequestException,RuntimeError) as exc:
    st.error(f'Backend unavailable: {exc}')
    st.info('Start the FastAPI backend first. See README.md.')
    st.stop()

if not health.get('initialized'):
    st.warning('Create the first administrator using the V3 launcher or python -m backend.bootstrap.')
    st.stop()
if not st.session_state.get('token'):
    st.subheader('Sign in to your workspace')
    with st.form('login'):
        username=st.text_input('Username')
        password=st.text_input('Password',type='password')
        if st.form_submit_button('Sign in'):
            try:
                result=call('POST','/auth/login',json={'username':username,'password':password})
                st.session_state.token=result['access_token']; st.rerun()
            except (requests.RequestException,RuntimeError) as exc: st.error(str(exc))
    st.stop()
try:
    identity=call('GET','/auth/me')
    docs=call('GET','/documents')['documents']
except (requests.RequestException,RuntimeError) as exc:
    st.error(str(exc))
    if st.button('Return to sign in'): st.session_state.clear(); st.rerun()
    st.stop()
is_admin=identity['role']=='admin'
with st.sidebar:
    st.caption(f"Signed in: {identity['username']} · {identity['role']}")
    if st.button('Sign out'): st.session_state.clear(); st.rerun()

if health['mode']=='demo':
    st.info('Local demo mode: keyword-based retrieval and exact excerpts. No Gemini calls. Enable AI mode for semantic search and generated answers.')
else:
    st.success(f"AI mode · Gemini model: {health['model']} · Adaptive hybrid retrieval · MiniLM · ChromaDB")
    st.caption('Questions, recent chat and retrieved passages are sent to Gemini. Use only documents you are authorized to share.')

if 'messages' not in st.session_state:
    st.session_state.messages=[]
if 'mode' not in st.session_state or st.session_state.mode!=health['mode']:
    st.session_state.mode=health['mode']
    st.session_state.messages=[]

with st.sidebar:
    st.header('Document library')
    files=st.file_uploader('Upload PDF, DOCX, TXT or MD (10 MB per file)',type=['pdf','docx','txt','md'],accept_multiple_files=True,disabled=not is_admin)
    if st.button('Index selected files',disabled=not files or not is_admin,use_container_width=True):
        failures=[]
        with st.spinner('Extracting and indexing documents…'):
            for f in files:
                try:
                    out=call('POST','/documents/upload',files={'file':(f.name,f.getvalue(),f.type or 'application/octet-stream')})
                    st.success(f"{out['filename']}: {'already indexed' if out['duplicate'] else str(out['chunks'])+' chunks'}")
                except (requests.RequestException,RuntimeError) as exc:
                    failures.append(f'{f.name}: {exc}')
        for failure in failures:
            st.error(failure)
        docs=call('GET','/documents')['documents']
    if st.button('Load bundled demo documents',use_container_width=True,disabled=not is_admin):
        with st.spinner('Indexing sample documents…'):
            try:
                for p in sorted((Path(__file__).resolve().parents[1]/'sample_documents').iterdir()):
                    if p.is_file():
                        call('POST','/documents/upload',files={'file':(p.name,p.read_bytes(),'application/octet-stream')})
                docs=call('GET','/documents')['documents']
                st.success('Samples ready!')
            except (requests.RequestException,RuntimeError) as exc:
                st.error(str(exc))
    st.divider()
    st.metric('Indexed documents',len(docs))
    st.metric('Indexed chunks',sum(d['chunks'] for d in docs))
    names={d['document_id']:d['filename'] for d in docs}
    selected=st.multiselect('Search only these documents (optional)',list(names),format_func=lambda k:names[k])
    top_k=st.slider('Retrieval passages',1,10,5)
    if docs and is_admin:
        target=st.selectbox('Remove document',list(names),format_func=lambda k:names[k])
        if st.button('Delete from index',use_container_width=True):
            try:
                call('DELETE',f'/documents/{target}')
                st.session_state.messages=[]
                st.session_state.pop('analysis',None)
                st.rerun()
            except (requests.RequestException,RuntimeError) as exc:
                st.error(str(exc))
    if st.button('Clear saved conversation',use_container_width=True):
        call('DELETE','/chats')
        st.session_state.messages=[]
        st.rerun()
    st.markdown(f'[Backend API documentation]({API}/docs)')

metrics=st.columns(3)
metrics[0].metric('Documents',len(docs))
metrics[1].metric('Indexed passages',sum(d['chunks'] for d in docs))
metrics[2].metric('Retrieval engine','Hybrid' if health['mode']=='ai' else 'Keyword')
sections=['Ask documents','Document analysis','Library insights','Monitoring']+(['Evaluation','Manage users'] if is_admin else [])
section=st.radio('Workspace',sections,horizontal=True)
if section=='Manage users':
    st.subheader('Create workspace accounts')
    st.caption('Admins can add or delete shared documents and create accounts. Readers can search and analyze the shared library. Each user has private chat history.')
    with st.form('create_user'):
        name=st.text_input('New username'); pw=st.text_input('New password (12+ characters)',type='password'); role=st.selectbox('Role',['reader','admin'])
        if st.form_submit_button('Create account'):
            try: call('POST','/auth/users',json={'username':name,'password':pw,'role':role}); st.success('Account created.')
            except (requests.RequestException,RuntimeError) as exc: st.error(str(exc))
    st.stop()
if section=='Monitoring':
    st.subheader('Request observability')
    data=call('GET','/metrics'); cols=st.columns(4)
    cols[0].metric('Requests',data['requests']); cols[1].metric('Successful',data['successful']); cols[2].metric('Mean latency (ms)',data['average_ms']); cols[3].metric('Requests with token usage',data['requests_with_usage'])
    st.write(f"Reported input tokens: {data['prompt_tokens']:,} · Reported output tokens: {data['output_tokens']:,}")
    st.caption(data['scope']+'; successful means request completed, not answer correctness. No pricing estimates.')
    st.dataframe(data['recent'],use_container_width=True,hide_index=True)
    st.stop()
if section=='Evaluation':
    st.subheader('Retrieval evaluation')
    st.caption('10 synthetic sample questions. Local retrieval only; no Gemini calls. The adaptive planner is evaluated separately by the CLI.')
    if st.button('Run live benchmark',disabled=health['mode']!='ai'):
        try:
            with st.spinner('Running evaluation…'): st.session_state.benchmark=call('POST','/evaluate')
        except (requests.RequestException,RuntimeError) as exc: st.error(str(exc))
    if 'benchmark' in st.session_state:
        data=st.session_state.benchmark; cols=st.columns(3)
        fmt=lambda x: f'{x:.1%}' if x is not None else 'N/A'
        cols[0].metric('Semantic recall@5',fmt(data['semantic_recall'])); cols[1].metric('Hybrid recall@5',fmt(data['hybrid_recall'])); cols[2].metric('Hybrid MRR',f"{data['mrr']:.3f}" if data['mrr'] is not None else 'N/A')
        st.write(f"Unsupported questions with no passages: {fmt(data['no_passages_rate'])} · Execution errors: {data['errors']}")
        st.warning(data['note']); st.dataframe(data['cases'],use_container_width=True,hide_index=True)
    st.stop()
if section=='Library insights':
    st.subheader('Document index')
    if docs:
        st.dataframe([{'Document':d['filename'],'Passages':d['chunks']} for d in docs],use_container_width=True,hide_index=True)
        st.bar_chart({'Document':[d['filename'] for d in docs],'Passages':[d['chunks'] for d in docs]},x='Document',y='Passages')
    else:
        st.info('Upload or load documents to view insights.')
    st.stop()
if section=='Document analysis':
    st.subheader('Summarize or compare documents')
    st.caption('AI mode reviews up to 12 passages across selected files. Larger documents receive a clearly marked partial review.')
    chosen=st.multiselect('Documents to analyze',list(names),format_func=lambda k:names[k],max_selections=12)
    task=st.radio('Analysis type',['summarize','compare'],horizontal=True)
    if st.button('Run analysis',disabled=health['mode']!='ai' or not chosen or (task=='compare' and len(chosen)<2)):
        try:
            with st.spinner('Analyzing document evidence…'):
                st.session_state.analysis=call('POST','/analyze',json={'operation':task,'document_ids':chosen})
        except (requests.RequestException,RuntimeError) as exc:
            st.error(str(exc))
    if 'analysis' in st.session_state:
        show_answer(st.session_state.analysis)
    st.stop()

try:
    saved=call('GET','/chats')['chats']
except (requests.RequestException,RuntimeError) as exc:
    st.error(str(exc)); st.stop()
st.caption('Chats are saved to your account. Select documents, then ask “Summarize selected documents” or “Compare selected documents”; use “Calculate: 1200 + 5000” for explicit arithmetic.')
if not saved:
    st.subheader('Start with a question')
    st.write('Load the sample documents or upload your own files. Try: How many days of annual leave do employees receive?')
for turn in saved:
    with st.chat_message('user'): st.write(turn['question'])
    with st.chat_message('assistant'): show_answer(turn['result'])
question=st.chat_input('Ask a question about your documents…',max_chars=2000)
if question and question.strip():
    with st.chat_message('user'): st.write(question)
    with st.chat_message('assistant'):
        try:
            with st.spinner('Routing request and retrieving evidence…'):
                result=call('POST','/ask',json={'question':question,'top_k':top_k,'document_ids':selected or None})
            show_answer(result)
        except (requests.RequestException,RuntimeError) as exc: st.error(str(exc))
