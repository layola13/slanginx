# Experimental: prompt notification of ordinary merged-worker exits

This directory does **not change the default executable** at
[2f9f8e2d](https://github.com/layola13/slanginx/commit/2f9f8e2d75fabd8d469aec1ccbce1f861c42e280).
The patch applies to it, using the same SCI runtime. It is retained as a
separate checkpoint because the 4-worker latency finding is strong but
16-worker p99 was mixed. Do not combine this experiment with proactive
cross-pool handoff or reduced watchdog/HTTP timeouts.

The merged worker exits normally after at most 20,000 completed requests.
The monitor already enqueues one exit report; the supervisor normally polls
for it at most once every 100 ms. The patch increments one atomic epoch
**after** the send, once per lifetime, never per request. Each logging
sweep can detect a changed epoch and drain the reports without waiting for
the next 100 ms tick. The original periodic check stays active to handle
a close, or a missed/coalesced signal. The epoch is only a cue: the channel
still carries all payloads in order. Sampling the epoch before draining
means a newer signal is observed on a later sweep. Request budgets, trap
accounting, one-second watchdog scans and access-record ordering are unchanged.

## Matched real-file results

Three rotated rounds, 6 s each after 1 s warmup, 32 B sendfile over keep-alive,
wrk 4.1.0 -t2 -c50, server CPUs 0–6 and client CPUs 7–8. Real files used the
same buffered access format. All measured arms had zero HTTP/socket errors
and ended on complete log lines. See [raw results](results.json) for native,
baseline, notification, and a separate non-retained staggered-budget control.

| workers | arm | median req/s | corrected wrk p99 in trial order (ms) |
| --- | --- | ---: | --- |
| 4 | baseline | 149,900 | 30.81 / 32.66 / 42.99 |
| 4 | notify | 156,930 | 2.92 / 1.84 / 0.90 |
| 4 | native nginx | 260,772 | 1.17 / 1.60 / 2.60 |
| 16 | baseline | 208,126 | 3.63 / 4.68 / 5.13 |
| 16 | notify | 237,192 | 4.03 / 4.00 / 6.92 |
| 16 | native nginx | 230,413 | 0.474 / 0.388 / 0.484 |

Normal tests: one worker crossed the incarnation boundary (21,000 responses
and 21,001 matching real log lines). Sixteen workers handled 6,000 mixed
GET/HEAD/404 with 6,001 correct lines. On both control and candidate, after
successful normal traffic SIGTERM stopped the process group, then the same
endpoint immediately accepted a new server, also tested while idle. This
does **not** establish graceful draining of requests interrupted by SIGTERM.
The standalone model also checked 90 producer/supervisor interleavings;
it is not a replacement for those live tests.

## Try on a separate worktree

    git apply --check experiments/exit-wake/exit-wake.patch
    git apply experiments/exit-wake/exit-wake.patch
    sa build-exe src/main.sla --release-fast -o /path/on/workdisk/nginx-exit-wake
    python3 experiments/exit-wake/signal_model.py
    python3 experiments/exit-wake/lifecycle.py /path/on/workdisk/nginx-exit-wake --work-dir /path/on/workdisk
    python3 tests/log_backpressure.py /path/on/workdisk/nginx-exit-wake --work-dir /path/on/workdisk --workers 1 --clients 1 --count 21000
    python3 tests/log_backpressure.py /path/on/workdisk/nginx-exit-wake --work-dir /path/on/workdisk --workers 16 --clients 40 --count 150

For matched native flags and CPU placement see
[the original checkpoint](../../docs/IDLE_ONLY_CHECKPOINT.md).
