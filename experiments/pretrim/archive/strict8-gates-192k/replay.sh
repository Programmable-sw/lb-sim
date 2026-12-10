#!/usr/bin/env bash
set -eu
case "$1" in
 Egress) policy=tx-margin;;
 Ingress-XON) policy=ingress1;;
 *) echo 'usage: replay.sh Egress|Ingress-XON seed NIC56_Gbps binary' >&2; exit 2;;
esac
exec env -u EXIT_ON_RESUME_ONLY -u CHECK_ATTRIBUTION EXP_SEED="$2" NIC_RATE="$3" POLL_US=1 STRICT8_MARGIN_BYTES=196608 "$4" 2 "$policy" sendonly
