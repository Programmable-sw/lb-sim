# HPCC workload CDFs

Data copied unchanged from Alibaba HPCC artifact commit
`9f4be2a9ead8a90e8bf732c66bd758c00e58e5be`:

- https://github.com/alibaba-edu/High-Precision-Congestion-Control/blob/9f4be2a9ead8a90e8bf732c66bd758c00e58e5be/traffic_gen/WebSearch_distribution.txt
- https://github.com/alibaba-edu/High-Precision-Congestion-Control/blob/9f4be2a9ead8a90e8bf732c66bd758c00e58e5be/traffic_gen/AliStorage2019.txt

Columns are flow size in bytes and cumulative percentage (0–100).
The generator follows the model in upstream `traffic_gen.py` and
`custom_rand.py`: linear inverse-CDF interpolation, independent exponential
interarrival times per source, uniform non-self destination selection.
It is a synthetic workload, not a replay of application dependencies or incast.

Our Python 3 implementation uses an isolated seeded RNG, retains fractional
nanoseconds, and includes every arrival within the half-open generation window.
Upstream truncates intervals to integer ns and discards the current arrival when
the next interval crosses the window end. RNG call order also differs; this is
model compatibility, not byte-for-byte reproduction of upstream random traces.

The sampled size becomes htsim payload bytes (minimum 1 byte). Packetization
remains MTU 4150 B, header 64 B, maximum payload 4086 B, with an exact short tail.
Load is expected offered payload rate per active source divided by 400 Gbps;
headers, ACKs and retransmissions add wire traffic. Finite samples need not
achieve the requested load exactly. Host IDs are 0..hosts-1 on leaf8x16; use all
128 hosts for whole-fabric studies. Smaller subsets may occupy only one leaf.

| CDF | Mean B | Median B | P95 B | P99 B |
| --- | ---: | ---: | ---: | ---: |
| WebSearch | 1,711,250 | 73,077 | 8,571,429 | 23,333,333 |
| AliStorage2019 | 40,870 | 6,340 | 93,037 | 1,293,927 |

Values integrate/interpolate the supplied continuous CDF, before integer
rounding. WebSearch has a much heavier long-flow tail. At equal offered byte
load AliStorage has about 41.87 times as many flows. Its frequent short flows
make startup/feedback delays more prominent; WebSearch's large flows generate
more sustained contention. Neither alone guarantees a specific queue depth.
