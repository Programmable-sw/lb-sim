"""HPCC simulation/run.py --cc dcqcn parameters, scaled to NIC bandwidth.

Keep this named profile separate from the historical project defaults.
Transport, MTU, topology and ECN thresholds are selected by the experiment.
"""
def flags(bandwidth_gbps=400):
    if bandwidth_gbps<=0:raise ValueError('bandwidth must be positive')
    values={'--dcqcn-model':'mlx','--ecn-scope':'all',
        '--dcqcn-feedback':'ack-ce','--dcqcn-pacing':'qp','--dcqcn-g':'0.00390625',
        '--dcqcn-alpha-us':'1','--dcqcn-decrease-us':'4',
        '--dcqcn-recovery-us':'300','--dcqcn-fast-cycles':'1',
        '--dcqcn-ai-gbps':format(5*bandwidth_gbps/25/1000,'.12g'),
        '--dcqcn-hai-gbps':format(50*bandwidth_gbps/25/1000,'.12g'),
        '--dcqcn-min-gbps':'1','--dcqcn-first-cnp-rate':'1',
        '--dcqcn-clamp-target':'off'}
    return [v for pair in values.items() for v in pair]
