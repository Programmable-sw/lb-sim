import concurrent.futures,json
import run
run.PROFILES={f'T{t}':dict(run.BASELINE,T=t)for t in (20,30,40,60)}
specs=[x for x in json.loads((run.P/'CASES.json').read_text())if x['senders']==4 and x['qps']==10 and x['seed']==42 and x['profile']in ('T30','T40')]
with concurrent.futures.ThreadPoolExecutor(max_workers=2)as pool:list(pool.map(run.execute,specs))
