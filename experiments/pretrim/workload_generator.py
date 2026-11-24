"""HPCC ns-3 CDF traffic model adapted to htsim's explicit payload CSV.

See cdfs/README.md for provenance and differences from the upstream script.
"""
import argparse
import heapq
import math
import random
from pathlib import Path
from traffic import ecmp, write

CDF_DIR = Path(__file__).resolve().parent / 'cdfs'


class CDF:
    def __init__(self, points):
        self.points = [(float(x), float(y)) for x, y in points]
        p = self.points
        if (len(p) < 2 or p[0][1] != 0 or p[-1][1] != 100 or p[0][0] < 0
                or any(not math.isfinite(v) for pair in p for v in pair)
                or any(x <= a or y <= b for (a, b), (x, y) in zip(p, p[1:]))):
            raise ValueError('CDF requires increasing nonnegative sizes and percentiles from 0 to 100')
        self.mean = sum((a + x) * (y - b) / 200 for (a, b), (x, y) in zip(p, p[1:]))

    @classmethod
    def read(cls, path):
        return cls([line.split() for line in Path(path).read_text().splitlines() if line.strip()])

    def quantile(self, percentile):
        if not 0 <= percentile <= 100:
            raise ValueError('percentile must be in [0, 100]')
        for (a, b), (x, y) in zip(self.points, self.points[1:]):
            if percentile <= y:
                return a + (x - a) * (percentile - b) / (y - b)


def generate(cdf, seed=41, hosts=128, load=.3, duration_us=1000,
             start_us=100, bandwidth_gbps=400, name='WebSearch'):
    if not isinstance(hosts, int) or not 2 <= hosts <= 128:
        raise ValueError('hosts must be 2..128 for leaf8x16')
    if (any(not math.isfinite(v) for v in (load, duration_us, start_us, bandwidth_gbps))
            or not 0 < load <= 1 or duration_us <= 0 or start_us < 0 or bandwidth_gbps <= 0):
        raise ValueError('require 0 < load <= 1, positive duration/bandwidth, nonnegative start')
    rng = random.Random(seed)
    # Payload bytes per ns = Gbps / 8. Same normalization as HPCC.
    mean_ns = cdf.mean * 8 / (bandwidth_gbps * load)
    def interval():
        return -math.log1p(-rng.random()) * mean_ns
    end = (start_us + duration_us) * 1000
    pending = [(start_us * 1000 + interval(), src) for src in range(hosts)]
    heapq.heapify(pending)
    rows = []
    while pending:
        t, src = heapq.heappop(pending)
        if t >= end:
            break
        dst = rng.randrange(hosts)
        while dst == src:
            dst = rng.randrange(hosts)
        size = max(1, int(cdf.quantile(rng.random() * 100)))
        rows.append(dict(flow=f'{name}-{len(rows)}', role='background',
                         communication_group=name, src=src, dst=dst,
                         spine=ecmp(seed, src, dst), payload_bytes=size,
                         start_us=format(t / 1000, '.9f'), qp_wire_pacing_gbps=bandwidth_gbps))
        heapq.heappush(pending, (t + interval(), src))
    return rows


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--workload', choices=['WebSearch', 'AliStorage2019'], default='WebSearch')
    p.add_argument('--seed', type=int, default=41)
    p.add_argument('--hosts', type=int, default=128)
    p.add_argument('--load', type=float, default=.3)
    p.add_argument('--duration-us', type=float, default=1000)
    p.add_argument('--start-us', type=float, default=100)
    p.add_argument('--output', type=Path, required=True)
    a = p.parse_args()
    cdf = CDF.read(CDF_DIR / (a.workload + '.txt'))
    rows = generate(cdf, seed=a.seed, hosts=a.hosts, load=a.load,
                    duration_us=a.duration_us, start_us=a.start_us, name=a.workload)
    write(a.output, rows)
    print(f'{len(rows)} flows, {sum(r["payload_bytes"] for r in rows)} payload bytes; CDF mean {cdf.mean:g} B')

if __name__ == '__main__':
    main()
