"""Frozen small 16-node A/B/C fixtures. No performance-driven parameter search."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from collections import Counter, defaultdict
import run_multiround_a2a as rounds

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'sim/tests'))
from test_mrc_glb_protocol_smoke import TOPOLOGY
from analyze_glb_weight_audit import read,glb,selections,pfc,feedback,percentile,cv

def egress_bytes(data):
    groups=defaultdict(dict)
    for port in data['AuditPort']:
        groups[port['direction']][port['port']]=port['data_bytes']
    temporal=defaultdict(Counter)
    for row in data['AuditDataBin']:
        temporal[row['bin']][row['port']]+=row['bytes']
    return dict(by_direction={direction:dict(ports=ports,total_bytes=sum(ports.values()),
                    port_cv=cv(list(ports.values()))) for direction,ports in groups.items()},
                by_time_bin={str(t):dict(ports) for t,ports in temporal.items()})

def fixtures():
    base,meta=rounds.traffic_text(nodes=16,rounds=1,parallel=4,mib_per_source=8,incast_end_us=0)
    lines=base.splitlines();count=meta['flows_per_round']
    extra=[];fid=count
    for wave,t in enumerate((40,80,120)):
        for src in range(8):
            fid+=1;extra.append(f'{src}->8 id {fid} start {t*1000000} size 65536 lb ecmp cc dcqcn')
    for src in range(8):
        fid+=1;extra.append(f'{src}->8 id {fid} start 400000000 size 4096')
    mixed=lines[:3+count]+extra+lines[3+count:];mixed[1]=f'Connections {fid}'
    incast=[f'{src}->8 id {src*8+i+1} start 0 size 528416' for src in range(8) for i in range(8)]
    return {'a2a':(base,count,count),
            'hotspot':('Nodes 16\nConnections 64\n'+'\n'.join(incast)+'\n',64,64),
            'pulse_recovery':('\n'.join(mixed)+'\n',count,fid)}

def summary(text,main_count):
    done={int(fid):float(t) for t,fid in re.findall(r'finished at ([0-9.]+).* flowid (\d+)',text)}
    diag={tag:re.search('^'+tag+r' .*$',text,re.M).group(0) for tag in ('RoceDiag','SharedBufferDiag','PaperGlbDiag')}
    number=lambda key:int(re.search(r'\b'+key+r'=(\d+)',diag['RoceDiag']+' '+diag['SharedBufferDiag'])[1])
    return dict(main_completed=sum(fid<=main_count for fid in done),total_completed=len(done),
        main_cct_us=max(t for fid,t in done.items() if fid<=main_count),
        rtos=number('rtos'),rx_overflows=number('ooo_bitmap_overflows'),
        pfc=number('pfc_pause'),shared_overflows=number('overflows'))

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--include-d',action='store_true',help='Frozen D=B thresholds+C queue reference; no search')
    args=parser.parse_args()
    out=args.output.resolve();out.mkdir(parents=True,exist_ok=False)
    topo=out/'tiny.topo';topo.write_text(TOPOLOGY)
    binary=ROOT/'sim/datacenter/htsim_roce';digest=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
    manifest=dict(source_commit=subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip(),
        binary_sha256=digest(binary),topology_sha256=digest(topo),seed=13,cells=[])
    results=[];details={}
    profiles={'A_baseline':[], 'B_thresholds':['-glb_quality_profile','calibrated'],
              'C_queue_reference':['-glb_queue_reference_bytes','409600']}
    if args.include_d:
        profiles['D_combined']=['-glb_quality_profile','combined','-glb_queue_reference_bytes','409600']
    for scene,(traffic,main_count,expected) in fixtures().items():
        cm=out/f'{scene}.cm';cm.write_text(traffic)
        for profile,options in profiles.items():
            directory=out/scene/profile;directory.mkdir(parents=True)
            cmd=[str(binary),'-o',str(directory/'logout.dat'),'-tm',str(cm),'-topo',str(topo),
                 '-nodes','16','-tiers','2','-paths','8','-linkspeed','400000','-mtu','4096',
                 '-hop_latency','0.5','-switch_latency','0.5','-lb','glb','-cc','dctcp_variant',
                 '-roce_rx_mode','sp','-roce_sack_bitmap_bits','64','-queue_type','shared_buffer_ecn',
                 '-shared_buffer_mb','20','-shared_ingress_alpha','0.125','-shared_egress_alpha','1',
                 '-shared_xon_gap_bytes','32768','-lossless_ecn_bytes','102400','409600',
                 '-lossless_ecn_pmax','0.2','-pfc','on','-end','2000','-seed','13',
                 '-ar_granularity','packet','-glb_topk','4','-glb_factors','.35','.1','.35','.1','.1',
                 '-glb_update_us','1','-glb_gcn_update_us','15',*options]
            manifest['cells'].append(dict(scene=scene,profile=profile,command=cmd,traffic_sha256=digest(cm)))
            (out/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
            before=time.monotonic()
            with (directory/'logout.log').open('w') as log:
                run=subprocess.run(cmd,cwd=ROOT,env=dict(os.environ,HTSIM_FABRIC_AUDIT='1'),stdout=log,
                                   stderr=subprocess.STDOUT,timeout=90)
            text=(directory/'logout.log').read_text();assert run.returncode==0,text[-4000:]
            row=summary(text,main_count);assert row['main_completed']==main_count and row['total_completed']==expected,row
            row.update(scene=scene,profile=profile,wall_seconds=time.monotonic()-before)
            data=read(directory/'logout.log');distribution=data['GLB_AUDIT_DISTRIBUTION'][0]
            score=next(r for r in data['GLB_AUDIT_QUANTILES'] if r['metric']=='score')
            row.update(all_same_fraction=distribution['all_same']/distribution['decisions'],
                       score_p10=score['p10'],score_p50=score['p50'],score_p90=score['p90'],score_p99=score['p99'],
                       same_level_spread_p99=distribution['same_level_spread_p99'])
            pf=pfc(data['AuditPfc']);row['fabric_pfc']=pf.get('fabric',{}).get('episodes',0)
            details[f'{scene}/{profile}']=dict(summary=row,distribution=distribution,
                quantiles=data['GLB_AUDIT_QUANTILES'],path_stats=glb(data['GLB_AUDIT_PATH']),
                selection=selections(data['GLB_AUDIT_SELECT']),actual_egress_bytes=egress_bytes(data),
                pfc=pf,feedback=feedback(data['GLB_AUDIT_LOOKUP_AGE']),
                recovery_path_stats=glb([r for r in data['GLB_AUDIT_PATH'] if r['bin']>=4]) if scene=='pulse_recovery' else {})
            results.append(row)
            with (out/'results.csv').open('w',newline='') as f:
                w=csv.DictWriter(f,fieldnames=list(row));w.writeheader();w.writerows(results)
            (out/'details.json').write_text(json.dumps(details,indent=2)+'\n')
            print(json.dumps(row),flush=True)
    assert digest(binary)==manifest['binary_sha256']

if __name__=='__main__':main()
