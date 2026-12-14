"""Reproducible small synthetic test; retrieval and generated answers are separate."""
import argparse
from pathlib import Path
import re
import requests
CASES=[
 ('How many days of annual leave do employees receive?','employee_policy.txt',r'24\s+days'),
 ('What is the maximum meal reimbursement?','travel_policy.txt',r'1,?200'),
 ('How often must passwords be reviewed?','security_policy.txt',r'90\s+days'),
 ('What is the hotel reimbursement per night?','travel_policy.txt',r'5,?000'),
 ('How many paid sick days are available?','employee_policy.txt',r'\b10\b'),
 ('What happens to unused vacation days?','employee_policy.txt',r'\b(?:6|six)\b'),
 ('Can I carry forward unused holidays?','employee_policy.txt',r'\b(?:6|six)\b'),
 ('Can I work from home four days a week?','employee_policy.txt',r'\b(?:3|three)\b'),
 ('Who is the CEO of Google?',None,None),
 ('What is the orbital period of Jupiter?',None,None),
]
def main():
    from getpass import getpass
    p=argparse.ArgumentParser(); p.add_argument('--url',default='http://127.0.0.1:8002'); p.add_argument('--username',default='admin'); args=p.parse_args()
    url=args.url.rstrip('/')
    r=requests.post(url+'/auth/login',json={'username':args.username,'password':getpass('Password: ')},timeout=30); r.raise_for_status()
    headers={'Authorization':'Bearer '+r.json()['access_token']}
    r=requests.post(url+'/evaluate',headers=headers,timeout=600); r.raise_for_status()
    import json
    print(json.dumps(r.json(),indent=2,ensure_ascii=False))
if __name__=='__main__': main()
