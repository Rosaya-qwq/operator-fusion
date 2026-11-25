#!/usr/bin/env python3
"""Headgear grading protocol bridge; credentials are injected by the platform."""
import base64,json,os,pathlib,resource,subprocess,sys,time,urllib.request,urllib.error
ROOT=pathlib.Path(__file__).resolve().parents[1]
BASE='http://127.0.0.1:8088'
def b64(text):return base64.b64encode(text.encode()).decode()
def get(path):
    with urllib.request.urlopen(BASE+path,timeout=10) as r:return json.loads(r.read())
def ensure_monitor():
    try:get('/api/jobs');return
    except Exception:pass
    log=(ROOT/'.git/eval-monitor.log').open('a')
    p=subprocess.Popen(['bash',str(ROOT/'.eval/start-monitor.sh')],cwd=str(ROOT),stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
    pathlib.Path('/run/eval-monitor.pid').write_text(str(p.pid))
    for _ in range(20):
        time.sleep(.5)
        try:
            if get('/api/jobs')['state']['connected']:return
        except Exception:pass
    raise RuntimeError('评测面板未能连接 broker，请联系管理员')
def submit(challenge):
    deadline=time.monotonic()+180
    while True:
        req=urllib.request.Request(BASE+'/api/submit',data=json.dumps({'challenge':challenge}).encode(),headers={'Content-Type':'application/json'})
        try:
            with urllib.request.urlopen(req,timeout=20) as r:return json.loads(r.read())['job_id']
        except urllib.error.HTTPError as e:
            d=json.loads(e.read())
            if e.code==503 and time.monotonic()<deadline:time.sleep(2);continue
            raise RuntimeError(d.get('message') or d.get('error') or str(e.code))
def evaluate(challenge):
    ensure_monitor();job=submit(challenge);deadline=time.monotonic()+490
    while time.monotonic()<deadline:
        rows=[x for x in get('/api/jobs')['jobs'] if x['job_id']==job]
        if rows and rows[0].get('status') not in (None,'QUEUED','RUNNING'):
            r=rows[0]
            if r['status']=='OK':return 'VECADD PASS'
            raise RuntimeError('远端评测失败：'+r['status'])
        time.sleep(.5)
    raise RuntimeError('等待远端结果超时；请在评测面板查看任务状态')
def main():
    inputs=(sys.argv[2] if len(sys.argv)>2 else '').split(',')
    outputs=[];usage=[]
    for item in inputs:
        start=time.monotonic()
        try:
            text=base64.b64decode(item).decode().strip() if item else ''
            challenge='vecadd_310p' if text in ('310p','vecadd_310p') else 'vecadd'
            answer=evaluate(challenge)
        except Exception as e:answer='ERROR: '+str(e)
        with open('/data/workspace/user.out','a') as f:f.write(answer+'\n\\x1b\\x09\\x1d\n')
        outputs.append(b64(answer+'\n'))
        usage.append({'testSetTime':str(int((time.monotonic()-start)*1e9)),
                      'testSetMem':str(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*1024)})
    print(json.dumps({'compileResult':b64('compile successfully'),'out':outputs,
                      'resUsage':b64(json.dumps({'testSetUsages':usage}))}))
if __name__=='__main__':main()
