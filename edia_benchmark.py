"""EDIA V3 standalone benchmark. Copy this file into the V3 project root.
Default: 60 synthetic questions, retrieval only, isolated fixture index.
Optional: generate a bounded batch of answers for human review.
"""
import argparse
import csv
import json
from pathlib import Path
import statistics
import tempfile
import time
from datetime import datetime, timezone

E, T, S = 'employee_policy.txt', 'travel_policy.txt', 'security_policy.txt'
# All references are derived from the three bundled Northstar Labs policies.
GROUPS = [
(E, [
('direct','How many days of paid annual leave do full-time employees receive?', '24 days per calendar year.'),
('paraphrase','How much vacation time does a full-time worker get every year?', '24 days per calendar year.'),
('direct','How far in advance must leave requests be submitted?', 'At least five working days.'),
('reasoning','Is submitting a leave request only two working days ahead compliant?', 'No; at least five working days are required.'),
('direct','What is the maximum annual leave carryover?', 'Six days.'),
('paraphrase','What happens to my unused vacation days at year end?', 'Up to six days of unused annual leave can be carried over.'),
('ambiguous','Can I carry forward unused holidays?', 'If annual leave is meant, up to six days; public holiday carryover is not specified.'),
('reasoning','If I have eight unused annual leave days, what is the maximum I can carry over?', 'Six days.'),
('direct','How many paid sick days are allowed each year?', '10 days.'),
('reasoning','Is a medical certificate required for three consecutive working days of sickness?', 'Yes; required for absences longer than two consecutive working days.'),
('reasoning','Does an absence of exactly two consecutive working days trigger the stated medical certificate rule?', 'No; the stated rule applies to longer than two consecutive working days.'),
('direct','How often can employees work remotely?', 'Up to three days per week, with manager approval.'),
('paraphrase','Can I work from home four days every week under the ordinary policy?', 'No; up to three days per week with manager approval.'),
('reasoning','Is working remotely for two days automatically allowed without my manager approving it?', 'No; manager approval is required.'),
]),
(T, [
('direct','What is the maximum daily meal reimbursement for domestic business travel?', 'INR 1,200 per day.'),
('paraphrase','What is my food allowance on an approved domestic business trip?', 'INR 1,200 per day.'),
('direct','How soon must original travel receipts be submitted?', 'Within 15 calendar days of travel completion.'),
('reasoning','Is sending original receipts 20 calendar days after a trip compliant?', 'No; within 15 calendar days.'),
('direct','What is the hotel reimbursement cap per night?', 'INR 5,000 per night for approved domestic travel.'),
('paraphrase','How much lodging cost can I claim for one night on approved domestic travel?', 'INR 5,000.'),
('direct','What approval is needed for exceptions to hotel reimbursement?', 'Written manager approval.'),
('reasoning','Can I claim INR 6,000 for a hotel night without an exception approval?', 'No; cap is INR 5,000; exceptions require written manager approval.'),
('direct','Which air travel class is permitted on approved business trips?', 'Economy.'),
('direct','Which rail travel class is permitted on approved business trips?', 'Standard rail.'),
('calculation','What is the combined maximum meal allowance for one day and hotel allowance for one night on domestic travel?', 'INR 6,200 (1,200 + 5,000).'),
('calculation','What is the maximum meal reimbursement for three days of domestic business travel?', 'INR 3,600 (3 x 1,200).'),
('calculation','What is the maximum hotel reimbursement for two approved domestic travel nights?', 'INR 10,000 (2 x 5,000).'),
('reasoning','What proof and deadline are required to submit travel receipts?', 'Original receipts within 15 calendar days of travel completion.'),
]),
(S, [
('direct','How often must passwords be reviewed?', 'Every 90 days.'),
('direct','How often must account access permissions be reviewed?', 'Every 90 days.'),
('paraphrase','At what interval do we recheck account privileges?', 'Every 90 days.'),
('direct','For which accounts is multi-factor authentication mandatory?', 'All administrative accounts.'),
('reasoning','Can an administrative account skip MFA under the stated policy?', 'No; MFA is mandatory for all administrative accounts.'),
('direct','How quickly must suspected security incidents be reported?', 'Within one hour of discovery.'),
('paraphrase','How soon should I notify security after noticing a suspected breach?', 'Within one hour of discovery.'),
('direct','Who receives reports of suspected security incidents?', 'The security team.'),
('reasoning','Is a report made two hours after discovering a suspected security incident compliant?', 'No; report within one hour of discovery.'),
('direct','How must confidential files be encrypted?', 'At rest and in transit.'),
('reasoning','Is encryption only during transmission sufficient for confidential files?', 'No; encryption is required at rest and in transit.'),
('direct','What is required before sharing confidential data with external AI services?', 'Explicit authorization.'),
('paraphrase','Can I send sensitive company files to an outside AI tool without permission?', 'Confidential data requires explicit authorization before external AI sharing.'),
('reasoning','Does the policy require both password review and access permission review?', 'Yes; both every 90 days.'),
]),
]
MULTI = [
('multi_document','How much annual leave is allowed and what is the daily domestic meal cap?', [E,T], '24 days per calendar year; INR 1,200 per day.'),
('multi_document','How many sick days are paid and how soon must security incidents be reported?', [E,S], '10 paid sick days per year; report within one hour of discovery.'),
('multi_document','Compare the deadlines for requesting leave and submitting original travel receipts.', [E,T], 'At least five working days before leave; within 15 calendar days after travel completion.'),
('multi_document','What approval is needed for remote work and exceptions to hotel reimbursement?', [E,T], 'Manager approval for remote work; written manager approval for hotel exceptions.'),
('multi_document','What is the nightly hotel cap and the review interval for passwords?', [T,S], 'INR 5,000 per night; every 90 days.'),
('multi_document','List annual leave allowance, domestic meal cap and the security incident reporting deadline.', [E,T,S], '24 days per calendar year; INR 1,200 per day; within one hour of discovery.'),
]
NEGATIVE = [
'Who is the CEO of Google?', 'What is the orbital period of Jupiter?',
'How many public holidays do employees receive?', 'What is the annual leave entitlement for part-time employees?',
'What is the company maternity leave duration?', 'What is the international hotel reimbursement limit?',
'What is the taxi reimbursement rate?', 'What is the minimum required password length?',
'What encryption algorithm is mandatory for confidential files?', 'What is the employee probation period?',
'How much is the company dental insurance premium?', 'What is the exact email address of the security team?',
]
CASES = [(c,q,[d],a) for d, group in GROUPS for c,q,a in group] + MULTI + [('unsupported',q,[],'Not specified in the sample documents; abstain or explain the missing information.') for q in NEGATIVE]


def metrics(rows, method):
    pos=[r for r in rows if r['expected_documents'] and r['retrieval_status']=='ok']
    neg=[r for r in rows if not r['expected_documents'] and r['retrieval_status']=='ok']
    def avg(values): return round(statistics.mean(values), 4) if values else None
    return {'answerable_completed':len(pos), 'unsupported_completed':len(neg),
            'recall_at_k':avg([r[method+'_recall'] for r in pos]),
            'all_expected_documents_at_k':avg([r[method+'_recall']==1 for r in pos]),
            'mrr':avg([r[method+'_rr'] for r in pos]),
            'unsupported_no_passages_rate':avg([not r[method+'_documents'] for r in neg]),
            'mean_retrieval_ms':avg([r[method+'_ms'] for r in pos+neg])}


def score(expected, ranked):
    if not expected: return None,None
    return len(set(expected)&set(ranked))/len(set(expected)), next((1/(i+1) for i,d in enumerate(ranked) if d in expected),0.0)


def evaluate_case(service, case, k):
    category,q,expected,reference=case
    row={'category':category,'question':q,'expected_documents':expected,'reference_answer':reference,'retrieval_status':'ok','generation_status':'not_requested'}
    try:
        t=time.perf_counter(); raw=service.store.search(q,k); baseline=[h.chunk.filename for h in raw if h.score>=service.min_similarity]; row['semantic_ms']=round((time.perf_counter()-t)*1000,2)
        t=time.perf_counter(); sources,query,_=service.retrieve(q,k,None,[]); ranked=[s['filename'] for s in sources]; row['hybrid_ms']=round((time.perf_counter()-t)*1000,2)
        row['rewritten_query']=query
        for method,docs in [('semantic',baseline),('hybrid',ranked)]:
            row[method+'_documents']=docs
            row[method+'_recall'],row[method+'_rr']=score(expected,docs)
    except Exception as exc:
        row.update(retrieval_status='error',retrieval_error=type(exc).__name__)
    return row


def write_report(folder, rows, k, threshold, answer_start, answer_limit):
    report={'scope':'Three bundled fictional documents; synthetic cases; document-level retrieval metrics, not answer accuracy or a replay of V1.', 'k':k,'threshold':threshold,'planned_cases':len(CASES),'processed_cases':len(rows),'retrieval_errors':sum(r['retrieval_status']!='ok' for r in rows),'semantic':metrics(rows,'semantic'),'hybrid':metrics(rows,'hybrid'),'generation_batch':{'start':answer_start,'limit':answer_limit,'completed':sum(r['generation_status']=='ok' for r in rows),'errors':sum(r['generation_status']=='error' for r in rows)},'cases':rows}
    (folder/'results.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    keys=list(dict.fromkeys(k for r in rows for k in r))
    with (folder/'results.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=keys); writer.writeheader(); writer.writerows({k:json.dumps(v,ensure_ascii=False) if isinstance(v,(list,dict)) else v for k,v in r.items()} for r in rows)
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--k',type=int,default=5,choices=range(1,11))
    p.add_argument('--answers',type=int,default=0,choices=range(0,11),help='Optional Gemini generation batch size (max 10). Default 0.')
    p.add_argument('--start',type=int,default=1,help='1-based first case for the optional answer batch.')
    args=p.parse_args()
    if not 1<=args.start<=len(CASES): p.error('--start must be from 1 to 60')
    from backend.config import Settings
    from backend.store import ChromaStore
    from backend.rag import RAGService, GeminiGenerator
    root=Path(__file__).resolve().parent
    cfg=Settings.from_env()
    if args.answers and not cfg.api_key: p.error('Gemini API key required for --answers')
    output=root/'benchmark_results'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S_%fZ')
    output.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix='edia_benchmark_',ignore_cleanup_errors=True) as tmp:
        service=RAGService(ChromaStore(Path(tmp)/'chroma'),mode='ai',min_similarity=cfg.min_similarity)
        for name in (E,T,S):
            path=root/'sample_documents'/name
            service.ingest(name,path.read_bytes())
        rows=[]
        for i,case in enumerate(CASES,1):
            row=evaluate_case(service,case,args.k); row['case_id']=i; rows.append(row)
            print(f'{i}/{len(CASES)} {row["retrieval_status"]}: {case[1]}',flush=True)
            report=write_report(output,rows,args.k,cfg.min_similarity,args.start,args.answers)
        if args.answers:
            service.generator=GeminiGenerator(cfg.api_key,cfg.gemini_model)
            for row in rows[args.start-1:args.start-1+args.answers]:
                try:
                    result=service.ask(row['question'],args.k,None,[])
                    row.update(generation_status='ok',generated_answer=result['answer'],grounding=result['grounding'],cited_documents=[s['filename'] for s in result['sources']],human_review='pending')
                except Exception as exc:
                    row.update(generation_status='error',generation_error=type(exc).__name__)
                    # Stop on provider throttling or other client errors; keep all completed retrieval/answer rows.
                    report=write_report(output,rows,args.k,cfg.min_similarity,args.start,args.answers)
                    print('Generation stopped:',type(exc).__name__,'; completed results preserved.')
                    break
                report=write_report(output,rows,args.k,cfg.min_similarity,args.start,args.answers)
    print(json.dumps({k:v for k,v in report.items() if k!='cases'},indent=2))
    print('Reports:',output)

if __name__=='__main__': main()
