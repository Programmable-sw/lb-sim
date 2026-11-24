import concurrent.futures,csv,gzip,hashlib,json,shutil,subprocess,sys,time
from pathlib import Path
P=(Path(__file__).resolve().parents[2] / 'results/dcqcn-keep95-slower-decrease-20261123')
BASE=P.parents[1];PREV=P.parent/'dcqcn-dequeue-retune-20261122'
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
def flag(c,k,v):
 if k in c:c[c.index(k)+1]=str(v)
 else:c.extend([k,str(v)])
BASELINE=dict(cnp=1,dec=2,T=20,ai=.010,hai=.050,keep=98)
PROFILES={'barre_start':BASELINE}
for key,values in [('keep',[80,90,95]),('cnp',[2]),('dec',[1,4]),('ai',[.008,.020]),('T',[40,60,100])]:
 for v in values:PROFILES[f'{key}_{v}']=dict(BASELINE,**{key:v})
PROFILES['default']=dict(cnp=1,dec=4,T=30,ai=.020,hai=.050,keep=90)
def execute(spec):
 name=spec['name'];d=P/name;o=d/'run';o.mkdir(parents=True,exist_ok=True)
 if (o/'STATUS.json').exists():
  assert json.loads((o/'STATUS.json').read_text())['exit_code']==0;return
 s,q,seed=spec['senders'],spec['qps'],spec['seed'];cfg=PROFILES[spec['profile']]
 old=PREV/f's{s}_q{q}_E';c=json.loads((old/'keep90/RUN.json').read_text())['argv'];c[0]=str(P/'htsim_pretrim')
 with (old/'TRAFFIC.csv').open()as f:r=list(csv.DictReader(f))
 if seed!=41:
  sys.path.insert(0,str(BASE));from traffic import ecmp
  for row in r:row['spine']=str(ecmp(seed,int(row['src']),int(row['dst'])))
 with (d/'TRAFFIC.csv').open('w')as f:w=csv.DictWriter(f,fieldnames=list(r[0]));w.writeheader();w.writerows(r)
 for k,v in {'--traffic-csv':d/'TRAFFIC.csv','--seed':seed,'--study-end-us':spec['end_us'],'--dcqcn-cnp-us':cfg['cnp'],'--dcqcn-decrease-us':cfg['dec'],'--dcqcn-recovery-us':cfg['T'],'--dcqcn-ai-gbps':cfg['ai'],'--dcqcn-hai-gbps':cfg['hai'],'--dcqcn-min-dec-percent':cfg['keep'],'--dcqcn-feedback':'cnp','--dcqcn-alpha-us':1,'--dcqcn-clamp-target':'off'}.items():flag(c,k,v)
 (o/'RUN.json').write_text(json.dumps(dict(argv=c,spec=spec,profile=cfg,binary_sha256=sha(P/'htsim_pretrim'),traffic_sha256=sha(d/'TRAFFIC.csv')),indent=2))
 start=time.monotonic();print('START',name,flush=True)
 with gzip.open(o/'trace.jsonl.gz','wb',compresslevel=1)as f,(o/'stderr.txt').open('w')as err:
  proc=subprocess.Popen(c,stdout=subprocess.PIPE,stderr=err)
  for line in proc.stdout:
   # Direct arrival diagnostics bypass the simulator's existing output filter.
   if b'"event":"study_'in line:continue
   f.write(line)
  rc=proc.wait()
 (o/'STATUS.json').write_text(json.dumps(dict(exit_code=rc,wall_seconds=time.monotonic()-start)))
 assert rc==0,name
 print('DONE',name,round(time.monotonic()-start),flush=True)
def batch(specs):
 with concurrent.futures.ThreadPoolExecutor(max_workers=5)as pool:list(pool.map(execute,specs))
 subprocess.run([sys.executable,str(Path(__file__).with_name('analyze.py'))],check=True)
def make(stage,profile,s=4,q=10,seed=41,end=20100):return dict(name=f'{stage}_{profile}_s{s}q{q}_seed{seed}',stage=stage,profile=profile,senders=s,qps=q,seed=seed,end_us=end)
def metrics(spec):return json.loads((P/spec['name']/'run/METRICS.json').read_text())
def rank(spec):
 r=metrics(spec)
 return (r['out']<396,not r['queue_pass'],r['qstd'], -r['jain'])
if __name__=='__main__':
 reference=P.parent/'dcqcn-barre-dequeue-tune-20261122'
 assert sha(BASE/'.build/htsim_pretrim')==sha(reference/'htsim_pretrim')
 if not(P/'htsim_pretrim').exists():
  shutil.copy2(reference/'htsim_pretrim',P/'htsim_pretrim');shutil.copy2(reference/'BUILD_IDENTITY.json',P/'BUILD_IDENTITY.json');shutil.copytree(reference/'source_snapshot',P/'source_snapshot')
 PROFILES={f'T{t}_D{d}_AI10':dict(BASELINE,T=t,dec=d,keep=95)for t in (20,30)for d in (2,4,8,12)}
 specs=[make('screen',k)for k in PROFILES]
 # Reuse the exact previous keep95 screening case; keep all references absolute.
 reused=next(x for x in specs if x['profile']=='T20_D2_AI10');d=P/reused['name'];d.mkdir(exist_ok=True);source=reference/'screen_keep_95_s4q10_seed41'
 for name in ['run','TRAFFIC.csv']:
  link=d/name
  if not link.exists():link.symlink_to(source/name,target_is_directory=name=='run')
 (P/'PROFILES.json').write_text(json.dumps(PROFILES,indent=2));(P/'SCREEN_CASES.json').write_text(json.dumps(specs,indent=2));batch(specs)
 def rank(x):
  r=metrics(x)
  return (r['out']<396,r['pfc']>0,not r['queue_pass'],r['qstd'],-r['jain'])
 eligible=sorted([x for x in specs if PROFILES[x['profile']]['dec']>2],key=rank)[:2]
 extras=[]
 if any(metrics(x)['qstd']>15 for x in eligible):
  for x in eligible:
   for ai in (8,5):
    key=x['profile'].replace('AI10',f'AI{ai}');PROFILES[key]=dict(PROFILES[x['profile']],ai=ai/1000);extras.append(make('ai',key))
  (P/'PROFILES.json').write_text(json.dumps(PROFILES,indent=2));batch(extras);specs+=extras
 candidates=sorted([x for x in specs if PROFILES[x['profile']]['dec']>2],key=rank)[:2]
 shortlist=[x['profile']for x in candidates]
 probes=[make('probe',k,seed=42)for k in shortlist];batch(probes);specs+=probes
 def robust(k):
  rs=[metrics(x)for x in specs if x['profile']==k]
  return (any(r['out']<396 for r in rs),any(r['pfc']for r in rs),max(r['qstd']for r in rs),-min(r['jain']for r in rs))
 chosen=min(shortlist,key=robust);cfg=PROFILES[chosen]
 (P/'SELECTION.json').write_text(json.dumps(dict(chosen=chosen,profile=cfg,shortlist=shortlist,scores={k:robust(k)for k in shortlist},criterion='Prefer egress>=396/noPFC, then minimum worst queue std across screening seeds; long validation still required'),indent=2))
 print('SELECTED',chosen,flush=True)
 val=[make('validate',chosen,s,q,seed,100100 if q==1 else 50100)for s,q in [(4,1),(2,10),(4,10)]for seed in (41,42)]
 # Keep95, 2us decrease with the same T/AI isolates the longer decrease interval.
 control='same_T_AI_D2';PROFILES[control]=dict(cfg,dec=2)
 val += [make('control',control,seed=seed,end=50100)for seed in (41,42)]
 # If AI was lowered, retain a long-horizon AI10 comparison at the selected T/D.
 if cfg['ai']<.01:
  PROFILES['same_T_D_AI10']=dict(cfg,ai=.01);val.append(make('control','same_T_D_AI10',end=50100))
 (P/'PROFILES.json').write_text(json.dumps(PROFILES,indent=2));(P/'VALIDATION_CASES.json').write_text(json.dumps(val,indent=2));batch(val);specs+=val
 (P/'CASES.json').write_text(json.dumps(specs,indent=2));print('ALL COMPLETE',len(specs),flush=True)
