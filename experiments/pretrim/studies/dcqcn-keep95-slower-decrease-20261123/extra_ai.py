from pathlib import Path
import concurrent.futures,json,subprocess,sys
import run
run.PROFILES=json.loads((run.P/'PROFILES.json').read_text())
profiles={f'T20_D8_AI{ai}':dict(run.BASELINE,T=20,dec=8,keep=95,ai=ai/1000)for ai in (8,5)}
run.PROFILES.update(profiles)
specs=[run.make('extra_ai',k)for k in profiles]
(run.P/'EXTRA_AI_PROFILES.json').write_text(json.dumps(profiles,indent=2))
with concurrent.futures.ThreadPoolExecutor(max_workers=2)as pool:list(pool.map(run.execute,specs))
subprocess.run([sys.executable,str(Path(__file__).with_name('analyze.py'))],check=True)
(run.P/'EXTRA_AI_CASES.json').write_text(json.dumps(specs,indent=2));print('EXTRA AI COMPLETE',flush=True)
