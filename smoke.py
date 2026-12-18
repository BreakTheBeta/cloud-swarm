import json
import os
import sys
import time
from urllib.request import Request,urlopen

base = (os.getenv('CLOUD_SWARM_ORIGIN') or 'http://127.0.0.1:8791').rstrip('/')

def api(path,data=None):
    r=Request(base+path, None if data is None else json.dumps(data).encode(),
              {'Origin':base,'Content-Type':'application/json'})
    return json.load(urlopen(r, timeout=10))
if __name__=='__main__':
    prompt='At 3:15, what is the smaller angle between the hour and minute hands of an analog clock? Verify with Python. Save just the number in degrees.'
    run=api('/runs',{'task':prompt})['id']
    print(run, flush=True)
    count=0
    answers={}
    authors=set()
    while True:
        state=api(f'/runs/{run}?after={count}')
        for event in state['events']:
            count+=1
            name=event.get('name')
            if event.get('answer'): answers[name]=event['answer']
            if event['kind']=='post': authors.add(name)
            print(str(event)[:300],flush=True)
            if event['kind']=='end':
                print(answers)
                assert len(answers)==4 and len(authors)==4 and event['state']=='Finished'
                sys.exit(0)
        time.sleep(1)
