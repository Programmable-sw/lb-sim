from pathlib import Path
import json,subprocess,sys
import run
run.PROFILES=json.loads((run.P/'PROFILES.json').read_text())
specs=[run.make('extra_control','same_T_D_AI10',seed=42,end=50100)]
for x in specs:run.execute(x)
subprocess.run([sys.executable,str(Path(__file__).with_name('analyze.py'))],check=True)
(run.P/'EXTRA_CONTROL_CASES.json').write_text(json.dumps(specs,indent=2));print('EXTRA CONTROL COMPLETE',flush=True)
