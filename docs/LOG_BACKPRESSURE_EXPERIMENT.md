# Merged-worker logging: checkpoint, not a release gate

Scope: eight workers, 32-byte static file, normal HTTP/1.1 over loopback.
The app control is 1273f12 (main 141339e plus a canonical std import and a
test-only change). Both candidates were built LLVM release-fast against the
same e47c12aa Linux SCI static runtime. This source has four outcome slots
per worker; numbers do not apply to a separate 16-slot implementation.

## What was observed

With eight workers on server CPUs 0–6 and wrk 4.1.0 on CPUs 7–8, each worker
spent 2.386–2.414 seconds waiting at the log ring before completing its first
8,192 requests (separate instrumented run). The accept histogram put about
94% of successful accept calls below 25 microseconds. Writing the access log
to /dev/null doesn't remove the ring handshake.

The candidate preserves the single writer, record contents, slot ownership,
and socket timeouts. It shortens only the active-writer polling interval to
125 us, backs off a blocked worker after four short retries, and uses original
1 ms sleeps when idle. Exit reports and the watchdog keep their own monotonic
deadlines. No per-request channel allocation or unbounded spin is introduced.

## Matched result and release gates

Three rotated 6-second wrk runs per arm (-t2 -c50, 1-second warm-up; sendfile
enabled, access logs to /dev/null on all arms). All HTTP status codes matched.
Numbers are paired measurements on one cloud host, not older native baselines.

| arm | median req/s [min–max] | p99 ms in run order | wrk timeouts / completed |
|---|---:|---|---:|
| control | 24,928 [24,860–25,662] | 390 / 590 / 1,060 | 16 / 452,870 |
| adaptive | 86,199 [81,819–86,306] | 19 / 1,230 / 27 | 41 / 1,535,161 |
| nginx 1.26.3 | 249,761 [228,859–252,953] | 0.51 / 0.94 / 0.98 | 0 / 4,414,142 |

The gain is repeatable in throughput, not in worst-case latency. This did not
meet the project's native parity targets. Do not promote the experiment
based on its median alone. The persistent real-log test below also exposed
ordinary keep-alive disconnections on both the unchanged runtime and the
candidate. It checks request/response content and an exact multiset of access
records; it does not retry disconnected requests.

    python3 tests/log_backpressure.py /absolute/path/to/slanginx --work-dir /path/on/workdisk

Before release: pass that check at one and multiple workers, verify ordinary
new sessions can make progress alongside existing sessions, and repeat the
saturated comparison (throughput, p99, socket timeouts, HTTP errors). Keep
control, runtime-only, application-only, combined and native arms distinct.
