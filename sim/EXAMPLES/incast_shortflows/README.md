# Completion time of simultaneous short flows

Senders in a 432-node, 10 Gbit/s FatTree each send 450,000 bytes to one receiver at the same time. NDP uses 8-packet queues and a 23-packet initial window. As fan-in grows, the experiment measures the spread between the first and last flow to finish.

From this directory, run `bash run.sh` with Python and gnuplot. The script writes the minimum, median and maximum times to `incast_ndp_completion_times_23_450000size_all` and plots the minimum and maximum in `incast.pdf` (NDP SIGCOMM 2017, Figure 16).
