import concurrent.futures,csv,gzip,hashlib,json,shutil,subprocess,time
from pathlib import Path
P=(Path(__file__).resolve().parents[2] / 'results/dcqcn-dequeue-retune-20261122')
BASE=P.parents[1]
OLD=P.parent/'dcqcn-abcd-ablation-20261109'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def setflag(c,k,v):
 if k in c:c[c.index(k)+1]=str(v)
 else:c.extend([k,str(v)])
def run(x):
 s,q,profile=x; name=f's{s}_q{q}_{profile}';d=P/name;out=d/'keep90';out.mkdir(parents=True,exist_ok=True)
 if (out/'STATUS.json').exists():return
 template=OLD/f's{s}_q{q}_{profile if profile!="E" else "D"}'/'keep90/RUN.json'
 c=json.loads(template.read_text())['argv'];c[0]=str(P/'htsim_pretrim')
 src=Path(c[c.index('--traffic-csv')+1]);shutil.copy2(src,d/'TRAFFIC.csv');setflag(c,'--traffic-csv',d/'TRAFFIC.csv')
 if profile=='E':setflag(c,'--dcqcn-cnp-us',1)
 setflag(c,'--cc-trace-port','leaf3-nic24')
 (out/'RUN.json').write_text(json.dumps(dict(argv=c,binary_sha256=sha(P/'htsim_pretrim'),traffic_sha256=sha(d/'TRAFFIC.csv')),indent=2))
 print('START',name,flush=True);start=time.monotonic()
 with gzip.open(out/'trace.jsonl.gz','wb',compresslevel=1)as f,(out/'stderr.txt').open('w')as err:
  proc=subprocess.Popen(c,stdout=subprocess.PIPE,stderr=err)
  shutil.copyfileobj(proc.stdout,f)
  rc=proc.wait()
 (out/'STATUS.json').write_text(json.dumps(dict(exit_code=rc,wall_seconds=time.monotonic()-start)))
 assert rc==0,name
 print('DONE',name,round(time.monotonic()-start),flush=True)
if __name__=='__main__':
 shutil.copy2(BASE/'.build/htsim_pretrim',P/'htsim_pretrim');shutil.copy2(BASE/'.build/BUILD_IDENTITY.json',P/'BUILD_IDENTITY.json');shutil.copytree(BASE/'src',P/'source_snapshot',dirs_exist_ok=True)
 matrix=[(s,q,p)for s in (2,4)for q in (1,5,10)for p in 'ABCDE']
 (P/'MATRIX.json').write_text(json.dumps(matrix))
 with concurrent.futures.ThreadPoolExecutor(max_workers=4)as pool:list(pool.map(run,matrix))
 subprocess.run(['python3',str(Path(__file__).with_name('analyze.py'))],check=True)
