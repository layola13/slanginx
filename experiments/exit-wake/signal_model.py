#!/usr/bin/env python3
"""Check the ordering invariant; model only, complementary to live lifecycle tests."""
from itertools import permutations

def exercise(order):
    q=[];seen=epoch=0;out=[];started=False
    for event in order:
        if event in ('a','b'): q.append(event)
        elif event in ('A','B'): epoch+=1  # must be after the corresponding send
        elif event=='s':
            started=epoch!=seen
            if started:seen=epoch
        elif event=='d' and started:out.extend(q);q.clear()
    # A signal observed while draining remains visible on the next sweep.
    if epoch!=seen:out.extend(q);q.clear()
    assert sorted(out)==['a','b'] and not q,(order,out,q)
n=0
for events in permutations('aAbBsd'):
    if all(events.index(x)<events.index(y) for x,y in [('a','A'),('b','B'),('s','d')]):
        exercise(events);n+=1
assert n==90
# A channel close need not emit an epoch; the unmodified periodic poll must
# still be able to notice it. This is a logic assertion, not graceful shutdown.
last=now=5;deadline=7
assert not (now!=last or 6>=deadline)
assert (now!=last or 7>=deadline)
print('PASS',n,'two-report/drain interleavings plus unsignaled periodic fallback')
