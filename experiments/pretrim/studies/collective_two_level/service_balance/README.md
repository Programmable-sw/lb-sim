# Service-balance supplement

The even-NIC all-to-all sends 256 KiB per directed pair and the odd-NIC all-to-all sends 1 MiB per pair. NIC56 consumes at 100 Gbit/s after 50 µs. [The frozen plan](PLAN.md) specifies the eight comparisons and application completion rule.

Run these commands from the repository root after building the primary `collective_two_level` study. The supplement links its own driver to that study's exact `backend.o`. The output directory holds the frozen plan, primary network audit snapshot, build manifest and trace digests. Existing successful points are validated when the runner resumes.

```sh
study=experiments/pretrim/studies/collective_two_level/service_balance
out=experiments/pretrim/results/collective-two-level-20261207/service_balance
mkdir -p "$out"
cp -n "$study/PLAN.md" "$out/PLAN.md"
python3 "$study/run_balance.py" --jobs 2
python3 "$study/verify_balance.py"
```

`RESULTS.csv` gives each group's last destination-host DATA completion from t=0. `max_jct_us` is the later of the two values. `PAIRED.csv` reports candidate minus reference. `VERIFIED.json` records the final critical message for each group and every trace's digest. To check a completed point without writing tables, pass `--point a2a-service-balance__s137__full100__off` to the verifier.
