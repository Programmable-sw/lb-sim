# A long flow alongside an incast

A long flow and 64 simultaneous short flows target two hosts on the same ToR in a 432-node, 10 Gbit/s FatTree. Compare NDP (8-packet queues, initial window 15) with DCTCP and DCTCP with PFC (100-packet queues). The lossless example uses window-based DCTCP over TCP with virtual ingress queues.

In the reference run, NDP's long flow returns to line rate after the initial trim feedback. Regular DCTCP experiences timeouts. PFC protects the incast from drops but pauses upstream ports shared by the long flow.

From this directory, run `bash run.sh` with Python and gnuplot. Compare `collateral_ndp.pdf`, `collateral_dctcp.pdf` and `collateral_dctcp_lossless.pdf` (NDP SIGCOMM 2017, Figure 19).
