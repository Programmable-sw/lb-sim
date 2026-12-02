"""Saturated symmetric QPs, one representative per-QP state. Rates in Gbit/s."""
from collections import deque
from statistics import mean, quantiles


def simulate(cc, strength, capacity, dt=0.25, *, duration_us=6000, trace=None):
    n, mtu, rtt = 10, 4150, 8
    tick_bytes = 125 * dt
    window = 40 * 125 * rtt
    flight = rx = leaf = 0.
    rate = target = 40.  # matched pre-fault operating point, per QP
    dirty = True
    timer_stage = byte_stage = byte_count = 0
    next_recovery = round(30 / dt)
    last_cut = -round(4 / dt)
    paused = False
    pipe = deque([(0., 0., 0.)] * round(rtt / dt))
    nack_credit = 0.
    samples, drains = [], []
    sent = consumed = trimmed = 0.
    for step in range(round(duration_us / dt)):
        ack, marked, lost = pipe.popleft()  # bytes per QP
        flight = max(0., flight - ack - lost)
        if cc == 'window':
            window = min(416856*1.5, max(mtu, window + (ack-marked)*mtu/window - marked/4 - strength*lost))
            incoming = min(400*tick_bytes, n*max(0., window-flight))
        else:
            # Materialize one feedback event per MTU trimmed per QP.
            nack_credit += lost
            nacks, nack_credit = divmod(nack_credit, mtu)
            if nacks and strength and step-last_cut >= round(4/dt):
                if dirty:
                    target = rate
                rate = max(.001, rate*(1-strength))
                dirty = False
                last_cut = step
                timer_stage = byte_stage = byte_count = 0
                next_recovery = step + round(30/dt)
            timer = step == next_recovery
            byte = byte_count >= 2097088
            if timer:
                next_recovery += round(30/dt)
                timer_stage = min(2, timer_stage+1)
            if byte:
                byte_stage = min(2, byte_stage+1)
                byte_count -= 2097088
            for _ in range(int(timer)+int(byte)):
                target = min(400, target + (.05 if min(timer_stage,byte_stage)>1 else .02))
                rate = (rate+target)/2
                dirty = True
            incoming = min(400, n*rate)*tick_bytes
            byte_count += incoming/n
        flight += incoming/n
        if rx >= 256*1024:
            paused = True
        elif rx <= 192*1024:
            paused = False
        cut = min(incoming, max(0., leaf+incoming-100*1024)) if paused else 0.
        leaf += incoming-cut
        out = 0. if paused else min(leaf, 400*tick_bytes)
        leaf -= out
        # Expected post-dequeue marking for the window CC. DCQCN sweep
        # isolates the NACK path; its normal ECN threshold exceeds this gate.
        probability = min(1., max(0., (leaf-87150)/(336150-87150)))
        pipe.append((out/n, out*probability/n, cut/n))
        rx += out
        drain = min(rx, (400 if step*dt < 129 else capacity)*tick_bytes)
        rx -= drain
        sent += incoming
        consumed += drain
        trimmed += cut
        if trace is not None:
            trace.append((incoming/tick_bytes, drain/tick_bytes))
        if step*dt >= duration_us / 2:
            samples.append(incoming/tick_bytes)
            drains.append(drain/tick_bytes)
    assert abs(sent-consumed-trimmed-rx-leaf) < 1
    # Smooth over 10 us to avoid counting ACK-clock bursts as CC oscillations.
    size = round(10/dt)
    bins = [mean(samples[i:i+size]) for i in range(0,len(samples),size)]
    pct = quantiles(bins,n=100,method='inclusive')
    return mean(bins), pct[4], pct[94], mean(drains)


if __name__ == '__main__':
    print('cc strength capacity mean_tx p05_tx p95_tx mean_consume')
    for cc, strengths in [('window',(0,.5,1,2)), ('rate',(0,.12,.25,.5))]:
        for strength in strengths:
            for capacity in (100,200,300):
                print(cc,strength,capacity,*(round(x,1) for x in simulate(cc,strength,capacity)))
