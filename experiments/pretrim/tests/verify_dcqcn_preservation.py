"""Compare complete old-protocol traces against a pre-change binary."""
import argparse,hashlib,json,subprocess
from pathlib import Path
BASE=Path(__file__).resolve().parents[1]
def main():
 p=argparse.ArgumentParser();p.add_argument('--before',type=Path,required=True);p.add_argument('--after',type=Path,default=BASE/'.build/htsim_pretrim');p.add_argument('--output',type=Path,required=True);a=p.parse_args();result={}
 for proto in ('ops','mprdma','reps'):
  fixture=json.loads((BASE/'tests/fixtures'/f'{proto}.json').read_text());args=fixture['args'];args[args.index('--traffic-csv')+1]=str(BASE/'tests/fixtures/reliability.csv');outputs=[]
  for exe in (a.before,a.after):outputs.append(subprocess.check_output([str(exe.resolve())]+args,text=True))
  events=[json.loads(l)for l in outputs[0].splitlines()];s=next(e for e in events if e['event']=='summary')
  result[proto]=dict(exact_stdout_identical=outputs[0]==outputs[1],preexisting_margin_bytes=s['min_xoff_margin_bytes'],fixture_margin_bytes=fixture['expected']['summary'][0]['min_xoff_margin_bytes'],sha256=hashlib.sha256(outputs[0].encode()).hexdigest())
  assert outputs[0]==outputs[1],proto
 a.output.write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result,indent=2))
if __name__=='__main__':main()
