"""Completion times of the 64 destinations in the single-group dispatch."""
def expert_metrics(starts, ends, sizes):
    peers = {(src, dst) for src in range(64) for dst in range(64) if src != dst}
    if starts.keys() != peers or ends.keys() != peers or sizes.keys() != peers:
        raise ValueError("incomplete 64-rank dispatch")
    for src in range(64):
        outgoing = [sizes[src, dst] for dst in range(64) if dst != src]
        ordinary = [sizes[src, dst] for dst in range(64) if dst not in (56, src)]
        if sum(outgoing) != (248 << 20) // 64 or max(ordinary) - min(ordinary) > 1:
            raise ValueError("invalid per-source dispatch volume")
    hot = [sizes[src, 56] for src in range(64) if src != 56]
    if sum(hot) != 62 << 20 or max(hot) - min(hot) > 1:
        raise ValueError("invalid hotspot volume")
    origin = min(starts.values())
    experts = {dst: max(ends[src, dst] for src in range(64) if src != dst) - origin
               for dst in range(64)}
    ordinary = sorted(t for dst, t in experts.items() if dst != 56)
    return dict(total_us=max(experts.values()), hot_expert_cct_us=experts[56],
                healthy_expert_median_cct_us=ordinary[31], healthy_expert_p95_cct_us=ordinary[59],
                healthy_expert_max_cct_us=ordinary[-1], expert_cct_us_by_nic=experts)
