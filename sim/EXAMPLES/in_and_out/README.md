# Simultaneous fan-out and fan-in

A sends to B, C, D and E. F also sends to E. With a 23-packet initial window and 8-packet switch queues, NDP's receiver pull scheduler shares the bottleneck at E. In the reference run A sends about 2.5 Gbit/s to each peer, while F sends 7.55 Gbit/s to E.

![Hosts and traffic directions](topology.png)

From this directory, run `bash run.sh` with Python. It expects `htsim_ndp_in_out` in `sim/datacenter/` and writes per-flow rates to `logfile.rates` (NDP SIGCOMM 2017, Figure 21).
