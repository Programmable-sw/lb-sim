"""Symmetric saturated ten-QP fluid experiment. Run directly to print the sweep."""
from collections import deque
from statistics import mean


def simulate(target, mode, dt=0.1, ramp=0):
    # Gbit/s * microseconds * 125 = bytes. One shared sender pacer.
    rate = 400.
    rx = leaf = trimmed = consumed = sent = 0.
    paused = False
    feedback = deque()
    first = None
    tail = []
    for step in range(round(2000 / dt)):
        t = step * dt
        fraction = min(1., max(0., (t - 129) / ramp)) if ramp else float(t >= 129)
        capacity = 400 - (400 - target) * fraction
        while feedback and feedback[0][0] <= step:
            _, sample = feedback.popleft()
            rate = max(0., rate * 0.8) if mode == 'bit' else sample
        if mode == 'bit':
            rate = min(400., rate + 0.1 * dt)
        incoming = rate * 125 * dt
        sent += incoming
        # One bit/sample per pause episode, emitted on its first actual trim.
        if not paused and rx >= 256 * 1024:
            paused = True
            signalled = False
        if paused and rx <= 192 * 1024:
            paused = False
        cut = min(incoming, max(0., leaf + incoming - 100 * 1024)) if paused else 0.
        if cut > 0 and not signalled:
            first = t if first is None else first
            feedback.append((step + round(8 / dt), capacity))
            signalled = True
        trimmed += cut
        leaf += incoming - cut
        out = 0. if paused else min(leaf, 400 * 125 * dt)
        leaf -= out
        rx += out
        drain = min(rx, capacity * 125 * dt)
        rx -= drain
        consumed += drain
        if t >= 1500:
            tail.append(rate)
    assert abs(sent - consumed - rx - leaf - trimmed) < 0.1
    return first, min(tail), mean(tail), max(tail), trimmed / 1024


if __name__ == '__main__':
    print('target ramp_us mode first_trim_us tail_min tail_mean tail_max trimmed_KiB')
    for ramp in (0, 100):
        for target in (300, 200, 100):
            for mode in ('bit', 'capacity'):
                print(target, ramp, mode, *(round(v, 2) for v in simulate(target, mode, ramp=ramp)))
