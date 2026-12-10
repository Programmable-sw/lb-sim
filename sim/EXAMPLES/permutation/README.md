# Full permutation on a FatTree

Each of 432 hosts sends to one other host and receives from one peer on 10 Gbit/s links. NDP sprays across paths with 8-packet queues and a 23-packet initial window. Single-path DCTCP uses 100-packet queues and can lose throughput when several flows hash onto one path. The script also runs an eight-subflow TCP comparison.

From this directory, run `bash run.sh` with Python and gnuplot. It writes per-flow rates, including `logfile.rates` for NDP and `dctcp_logfile.rates` for DCTCP, and plots `permutation.pdf` (NDP SIGCOMM 2017, Figure 14).
