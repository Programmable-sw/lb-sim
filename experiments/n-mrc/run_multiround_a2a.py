"""Completion-barrier A2A rounds, independent per-source P lanes, periodic incast."""
import argparse
import concurrent.futures
import csv
import hashlib
import json
import re
import subprocess
from collections import defaultdict
from pathlib import Path
import run_a2a_p4_periodic_incast as work


def traffic_text(nodes=128, rounds=4, parallel=8, mib_per_source=64,
                 seed=13, incast_end_us=40000):
    if not (nodes >= 2 and rounds >= 1 and 1 <= parallel < nodes):
        raise ValueError('invalid nodes/rounds/parallel')
    per_round = nodes*(nodes-1)
    total_a2a = rounds*per_round
    barriers = [total_a2a+r+1 for r in range(rounds-1)]
    flow_bytes = (mib_per_source << 20)//(nodes-1)
    plan = work.common.alltoall_plan(nodes,nodes,parallel,flow_bytes,0,seed)
    by_source = defaultdict(list)
    for record in work.common.iter_alltoall_connections(plan):
        by_source[record.src].append(record.dst)
    lines=[]; triggers=[]
    for r in range(rounds):
        ordinal=0
        for src, destinations in by_source.items():
            for i,dst in enumerate(destinations):
                fid=r*per_round+ordinal+1; ordinal+=1
                line=f'{src}->{dst} id {fid}'
                if i < parallel:
                    line+=f' trigger {barriers[r-1]}' if r else ' start 0'
                else:
                    line+=f' trigger {fid}'
                    triggers.append(f'trigger id {fid} oneshot')
                line+=f' size {flow_bytes}'
                if i+parallel < len(destinations):
                    line+=f' send_done_trigger {fid+parallel}'
                elif r+1 < rounds:
                    line+=f' send_done_trigger {barriers[r]}'
                lines.append(line)
    for b in barriers:
        triggers.append(f'trigger id {b} barrier count {nodes*parallel}')
    # Preserve the previous 8-to-1 pattern, extending its periodic schedule.
    leaves=8; nics=nodes//leaves
    fid=total_a2a
    starts=list(range(100,incast_end_us+1,100))
    for wave,start in enumerate(starts):
        destination=(wave%leaves)*nics
        remote=[leaf for leaf in range(leaves) if leaf != wave%leaves]
        for i in range(8):
            src=remote[i%7]*nics+i//7
            fid+=1
            lines.append(f'{src}->{destination} id {fid} start {start*1000000} '
                         f'size {64<<10} lb ecmp cc dcqcn')
    text='\n'.join([f'Nodes {nodes}',f'Connections {len(lines)}',
                     f'Triggers {len(triggers)}',*lines,*triggers,''])
    meta={'nodes':nodes,'rounds':rounds,'parallel':parallel,
          'mib_per_source_per_round':mib_per_source,'flow_bytes':flow_bytes,
          'flows_per_round':per_round,'barriers':barriers,
          'a2a_ids':(1,total_a2a),'incast_ids':(total_a2a+1,fid),
          'incast_flows':fid-total_a2a,'incast_end_us':incast_end_us}
    return text,meta


def round_results(output, rounds, per_round, root_count=None):
    starts=[]; done={}
    pattern=re.compile(r'^startflow\s+(Roce_\d+_\d+)\s+at\s+([0-9.]+)$|'
                       r'^\.*Flow\s+(Roce_\d+_\d+)\s+\d+\s+finished at\s+([0-9.]+)'
                       r'.*flowid\s+(\d+)$',re.MULTILINE)
    for m in pattern.finditer(output):
        if m.group(1):
            starts.append(float(m.group(2)))
        else:
            fid=int(m.group(5))
            if fid <= rounds*per_round:
                if fid in done: raise AssertionError('duplicate flow completion')
                done[fid]=float(m.group(4))
    rows=[]
    for r in range(rounds):
        entries=[done[f] for f in range(r*per_round+1,(r+1)*per_round+1) if f in done]
        start=(rows[-1]['finish_us'] if rows[-1]['completed']==per_round else None) if rows else 0.0
        end=max(entries,default=None)
        rows.append({'round':r+1,'completed':len(entries),'start_us':start,
                     'finish_us':end,'cct_us':end-start if len(entries)==per_round and start is not None else None,
                     'barrier_roots_observed':start is not None and (root_count is None or
                         sum(abs(t-start)<=0.001 for t in starts)>=root_count)})
    return rows


def run_cell(cell):
    command=cell['command']
    cell['log'].parent.mkdir(parents=True,exist_ok=True)
    with cell['log'].open('w') as log:
        try:
            result=subprocess.run(command,cwd=work.ROOT,stdout=log,
                                  stderr=subprocess.STDOUT,timeout=1800)
            returncode=result.returncode
        except subprocess.TimeoutExpired:
            returncode=124
            print('RunStatus wall_timeout_s=1800 returncode=124',file=log)
    output=cell['log'].read_text()
    return parse_cell(output,cell,returncode)


def parse_cell(output,cell,returncode=0):
    meta=cell['metadata']
    metrics=work.parse_result(output,meta)
    rounds=round_results(output,meta['rounds'],meta['flows_per_round'],
                        meta['nodes']*meta['parallel'])
    # Start lines contain endpoint names, not flow IDs. Incast can overlap an
    # A2A QP with the same endpoints, so never pair these lines by name/FIFO.
    finishes={int(fid):float(t) for t,fid in re.findall(
        r'^\.*Flow\s+Roce_\d+_\d+\s+\d+\s+finished at\s+([0-9.]+).*flowid\s+(\d+)$',
        output,re.MULTILINE)}
    a2a_fcts=[]; incast_fcts=[]
    for fid,finish in finishes.items():
        if fid <= meta['a2a_ids'][1]:
            ordinal=(fid-1)%meta['flows_per_round']
            r=(fid-1)//meta['flows_per_round']
            position=ordinal%(meta['nodes']-1)
            start=(rounds[r]['start_us'] if position<meta['parallel'] else
                   finishes.get(fid-meta['parallel'],finish))
            a2a_fcts.append(finish-start)
        else:
            start=100*(1+(fid-meta['incast_ids'][0])//8)
            incast_fcts.append(finish-start)
    for label,fcts in [('a2a',a2a_fcts),('incast',incast_fcts)]:
        metrics[f'{label}_mean_fct_us']=sum(fcts)/len(fcts) if fcts else 0
        metrics[f'{label}_p99_fct_us']=work._percentile(fcts,.99)
        metrics[f'{label}_max_fct_us']=max(fcts,default=0)
    metrics['incast_p50_fct_us']=work._percentile(incast_fcts,.5)
    progress=work._diag(output,'ProgressDiag')
    complete=(returncode==0 and all(r['completed']==meta['flows_per_round'] for r in rounds)
              and progress.get('reason')=='foreground_complete')
    incast_started=max(0,len(re.findall(r'^startflow\s+Roce_\d+_\d+\s+at\s+',output,re.MULTILINE))
                         - meta['rounds']*meta['flows_per_round'])
    barrier_ok=all(r['barrier_roots_observed'] for r in rounds)
    observed_finish=metrics['a2a_cct_us']
    covered=complete and observed_finish <= meta['incast_end_us']
    if not complete:metrics['a2a_cct_us']=None
    metrics.update(buffer_mib=cell['buffer_mib'],scheme=cell['scheme'],
                   cc=work.SCHEMES[cell['scheme']]['cc'],
                   returncode=returncode,stop_time_us=progress.get('sim_time_us',0),
                   a2a_observed_last_finish_us=observed_finish,
                   incast_scheduled=meta['incast_flows'],incast_started=incast_started,
                   incast_unfinished_at_cutoff=incast_started-metrics['incast_completed'],
                   complete=complete,barrier_ok=barrier_ok,incast_covered=covered)
    for r in rounds:
        metrics[f'round{r["round"]}_cct_us']=r['cct_us']
    print(cell['buffer_mib'],cell['scheme'],metrics['a2a_cct_us'],
          [r['cct_us'] for r in rounds],f'complete={complete} barrier={barrier_ok} coverage={covered}',flush=True)
    return metrics,[dict(buffer_mib=cell['buffer_mib'],scheme=cell['scheme'],**r) for r in rounds]


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--buffers',type=int,nargs='+',default=[20,40])
    p.add_argument('--schemes',nargs='+',choices=tuple(work.SCHEMES),default=list(work.SCHEMES))
    p.add_argument('--parallel',type=int,default=8)
    p.add_argument('--rounds',type=int,default=4)
    p.add_argument('--mib-per-source',type=int,default=64)
    p.add_argument('--workers',type=int,default=3)
    args=p.parse_args()
    args.output.mkdir(parents=True,exist_ok=False)
    content,meta=traffic_text(rounds=args.rounds,parallel=args.parallel,
                              mib_per_source=args.mib_per_source)
    traffic=args.output/'traffic.cm';traffic.write_text(content)
    cells=[]
    for buffer in args.buffers:
        for scheme in args.schemes:
            log=args.output/str(buffer)/scheme/'logout.log'
            cmd=work.build_command(work.DEFAULT_BINARY,work.TOPOLOGIES[128]['path'],
                                   traffic,log.with_suffix('.dat'),13,scheme,128)
            cmd[cmd.index('-shared_buffer_mb')+1]=str(buffer)
            cmd[cmd.index('-end')+1]='100000'
            cmd+=['-stop_when_flows_complete']
            cells.append({'buffer_mib':buffer,'scheme':scheme,'log':log,
                          'metadata':meta,'command':cmd})
    manifest={'source_commit':subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip(),
              'binary_sha256':hashlib.sha256(work.DEFAULT_BINARY.read_bytes()).hexdigest(),
              'traffic_sha256':hashlib.sha256(content.encode()).hexdigest(),
              'topology_sha256':hashlib.sha256(work.TOPOLOGIES[128]['path'].read_bytes()).hexdigest(),
              'metadata':meta,'commands':[c['command'] for c in cells]}
    (args.output/'manifest.json').write_text(json.dumps(manifest,indent=2))
    results=[]; round_rows=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        for future in concurrent.futures.as_completed([pool.submit(run_cell,c) for c in cells]):
            metrics,rounds=future.result();results.append(metrics);round_rows.extend(rounds)
            # Retain completed cells even if a later cell fails/timeouts.
            for path,rows in [(args.output/'results.csv',results),(args.output/'rounds.csv',round_rows)]:
                with path.open('w',newline='') as handle:
                    writer=csv.DictWriter(handle,fieldnames=rows[0].keys(),lineterminator='\n')
                    writer.writeheader();writer.writerows(rows)
    if not all(r['complete'] and r['barrier_ok'] and r['incast_covered'] for r in results):
        raise RuntimeError('incomplete run, incorrect barrier, or insufficient incast coverage; see CSV')

if __name__=='__main__':main()
