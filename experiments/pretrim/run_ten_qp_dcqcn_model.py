"""Reuse the ten-QP observer build, changing only the sender CC configuration."""
import shutil
import run_ten_qp_dctcp_model as runner
import run_single_flow_model as m

OUT=runner.BASE/'results/ten-qp-dcqcn-model-20261123'
REF=runner.OUT

def main():
    OUT.mkdir(exist_ok=True)
    shutil.copy2(REF/'htsim_pretrim',OUT/'htsim_pretrim')
    m.save(OUT/'BUILD_REFERENCE.json',dict(directory=str(REF),binary_sha256=m.sha(OUT/'htsim_pretrim')))
    frozen=m.read(REF/'FROZEN.json');frozen.update(cc='dcqcn',initial_rate_gbps=400,reference=str(runner.REF))
    m.save(OUT/'FROZEN.json',frozen)
    runner.OUT=OUT;runner.OLD=runner.REF
    a=runner.run('main',True);b=runner.run('observer-off',False)
    for k in ('summary','budget_status','pause_summary','unordered_summary'):
        assert {x:y for x,y in a['checks'][k].items() if x!='group'}=={x:y for x,y in b['checks'][k].items() if x!='group'},k
    assert a['flows']==b['flows'] and a['paths']==b['paths']
    m.save(OUT/'EQUIVALENCE.json',dict(exact_flows_summary_budget_pause_paths=True))
    print('VERIFIED DCQCN',flush=True)

if __name__=='__main__':main()
