# Scaling an incast to 8,000 senders

Each sender starts a 270,000-byte transfer to the same receiver. The experiment varies the sender count from 1 to 8,000 and the NDP initial window across 1, 10 and 23 packets. Small windows can leave the link idle with few senders. With many senders, the header queue can fill and packets bounce back.

From this directory, run `bash run.sh` with Python and gnuplot. The sweep produces two figures (NDP SIGCOMM 2017, Figures 20a and 20b).

- `incast_sensitivity.pdf` shows the last flow's completion time relative to the ideal time.
- `incast_overhead.pdf` splits retransmissions by NACK and returned packet.
