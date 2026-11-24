# Ingress-margin absolute threshold: frozen design and execution plan

Approved 2026-11-18: do not add current egress occupancy to the threshold.

Goal: evaluate a third threshold policy without changing CC, NACK, RX, PFC,
the two existing threshold policies, or historical results.

## Frozen design

- Parent: `results/adaptive-immediate-gate-20261110/source_snapshot` and its
  library SHA256; not the mutable working-tree simulator or ECN ablation.
- Single modeled lossless data priority is PG3. All ingress ports of the
  destination Leaf contribute to the same-priority minimum. Unused PGs have
  zero occupancy; reserve and shared accounting remain unchanged.
- At full-packet admission, read actual `F`, `I_i` and
  `X=8192+floor(F/8)`; `m=min_i(X-I_i)`.
- `K=floor(rho*max(0,m)/(1+1/8))`, no addition of `q_j`.
- Trim iff actual downstream PAUSE is active and `q_j+packet.memory>K`.
  Use exact existing memory-byte accounting; retain existing Header path.
- Read/decision is instantaneous per admission, no new polling or event.
  Previous shared-derived policy retains its 2us updates and immediate gate.
- rho has six-decimal precision (integer millionths), strictly between 0 and 1.
  Five frozen scan values: .05, .10, .15, .20, .25.
- A positive margin during XOFF hysteresis does not invent an extra zero
  threshold rule. Existing-XOFF and nonpositive-margin decisions are logged.
- This is an absolute queue-depth heuristic derived from remaining margin,
  not an additional-budget guarantee. Record current margin, danger PG,
  current packet PG, threshold, egress occupancy, resident contributions to
  multiple paused egresses, and the ordering relative to actual XOFF.

## Execution (inline, independent source snapshot; no git changes/commits)

- [x] Write a C++ arithmetic/gate test and observe failure before implementation.
  Test positive/zero/negative margins, five rho values, no q addition,
  packet boundary, PAUSE gate, minimum across PGs, empty PGs, invalid rho.
- [x] Implement pure threshold helper, then wire only the independent snapshot.
  Preserve command defaults; reject conflicting shared-gamma and ingress-rho.
- [x] Compile with the frozen library, hash all source and binary artifacts.
- [x] Run real-NIC-PFC integration test, check per-event formula, gate,
  delivery/drain/accounting and absence of unrelated mechanism changes.
- [x] Replay B0, fixed S100 and shared-gamma .05 on representative frozen
  inputs. Require identical per-flow CSVs and network metrics to the parent.
- [x] Freeze 90 new points: OPS/seed41, Victim 0/200G x 50/100/200us;
  permutation 300/200/100/0G x 100/200/400us; five rho values each.
  Run a severe Victim and permutation pilot first; abort on correctness
  errors, retain negative performance and resource-pressure observations.
- [ ] Run remaining points using a persistent systemd user service, independent
  per-point output/status. Reuse only complete_valid, exited-zero results.
- [ ] Compare with frozen B0, S100, shared .05/.15/.25 and immediate-zero.
  Verify workload and non-threshold flags; separate timing assumptions.
- [ ] Report all six Victim completion metrics, permutation blocked FCT,
  Fabric PAUSE, Trim/repeated Trim, retransmit, NACK, RTO, metadata,
  threshold distributions and first-XOFF evidence. Recommend rho only from
  the fixed scan, with counterexamples and single-seed limitation.

No ECN exemption, no new CC, no dynamic rho, no new traffic, no LB expansion.
Stop after these results. This document is the approved design recorded in
the repository, not an instruction to commit the user's dirty working tree.
