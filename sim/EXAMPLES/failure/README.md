# Permutation with a degraded core link

Each of 128 hosts sends to a unique peer. One pod-to-core link slows from 10 to 1 Gbit/s. The slow link queues headers and pulls, reducing the NDP receiver's ability to keep other paths busy. The path-penalty variant uses per-path NACK feedback to temporarily skip that link.

From this directory, `bash run.sh` runs the transport comparisons and uses Python and gnuplot to produce `failure.pdf`. The script expects the scenario binaries in `sim/datacenter/`. Corresponding legacy sources are in [old_tests](../../datacenter/old_tests/README).

The example follows NDP SIGCOMM 2017, Figure 22, with a 23-packet NDP initial window (15 in the paper).
