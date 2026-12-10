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

## SCI runtime follow-up: keep-alive correctness and fair admission

Do not deploy the application-only result above as a fix for disconnected
sessions. On the same control source the following independent SCI changes
were measured:

- [Fair admission of new and recycled clients](https://github.com/layola13/sci/commit/55dcb4d6428b6bb84519427eb4d0103fe0819290):
  when both classes are ready, alternate first choice. A stale first choice
  falls through. On 25 ongoing ordinary keep-alives plus 20 ordinary
  new sessions, three paired p95 first-response delays were 373/276/65 ms
  without the change, and 13.36/0.85/2.72 ms with it.
- [Bind poll readiness to its actual pool entry](https://github.com/layola13/sci/commit/f5ab175a3a5f99f5e6d9129a5e33053d90632223):
  re-check the identity and generation of the inspected connection under the
  pool lock instead of applying an event to a potentially different entry
  at the same list index. The real-log mixed GET/HEAD/404 test still dropped
  normal connections with fairness alone. With both changes, six runs at
  1/8/16 workers and 12–40 clients checked 17,440 HTTP responses plus
  17,446 exact on-disk access records (one readiness request per run).

With eight workers on both native and SLA servers, same loopback host, same
file and rotated 3×6s wrk windows, these are the measured medians:

| arm | req/s | p99 ms |
|---|---:|---:|
| adaptive app only | 79,450 | 513.6 |
| plus fair admission | 82,371 | 32.2 |
| plus pool identity | 81,899 | 9.32 |
| nginx 1.26.3 | 257,577 | 1.03 |

Zero socket and HTTP-status errors in this specific four-arm window. Earlier
runs did have timeouts; no universal zero-error claim. First result from
the combined arm was 56,845 req/s; the other two were above 81,000. The
combined eight-worker comparison still fails the project's T50 throughput and
latency gates. [Per-trial data](bench/merged-fair-admission.json) preserve
the variation; do not compare absolute rates across environments.

The late-client scenario can be repeated on each running local binary:

    python3 scripts/bench/arrival_fairness.py --port 18090 --wrk /path/to/wrk

For the same correctness gate, run tests/log_backpressure.py with 1, 8,
and 16 workers. The benchmark client must not run during a compiler job or
an instrumented pass.

### Equal worker counts, longer paired windows

With the same published combination, 2-second warm-up and 10-second measurement
per arm, -t2 -c50, host and response unchanged:

| workers both | slanginx req/s | nginx req/s | slanginx / nginx p99 ms |
|---:|---:|---:|---:|
| 8 | 84,296 | 256,137 | 3.75 / 0.698 |
| 16 | 130,818 | 236,655 | 3.04 / 0.737 |

Medians of three rounds; all 12 measured arms reported zero HTTP errors and
zero socket errors/timeouts. At the application default of 16 workers, the
three individual throughput ratios were 64.8%, 57.8%, 49.9%. The median
throughput clears 50%; the three trials do **not** clear it unanimously, and
none meets the 2× native p99 goal. This is a Linux cloud result, not WSL.

### Bounded log-only queue

Even after adaptive waits, an instrumented eight-worker run on the fixed
runtime attributed median 58 of 99 µs/worker-request to waiting for log
space, 16 to admission, 22 to handling, and 2 to recycling. Enlarging a
whole-handler scratch ring is neither necessary nor assumed to help. The
new single-producer/single-consumer handoff keeps one handler scratch per
worker and copies only the bounded method, path, peer, user agent, status,
and byte count to compact records. The release/acquire publication protects
complete lines across normal worker incarnation changes. No logging is
turned off, and the only writer remains the supervisor.

Default 16-workers: the old four whole outcomes, four compact records, and
16/32 compact records were directly compared against native nginx. Median
req/s / p99 ms: old 114,079 / 7.66; compact-4 119,324 / 10.01;
compact-16 142,104 / 1.43; compact-32 146,829 / 1.39;
native 243,904 / 0.483. All 15 arms reported zero HTTP/socket errors. The
16-to-32 difference is small and noisy; the supported finding is the gain
over four slots on this tree. At 32 slots the measured process RSS remained
below the original four full outcomes where both readings were available.
[Full trial data](bench/compact-log.json) include per-arm variability.

Unlike the earlier diagnostic window, this one used the same access-record
format and 8 KiB buffering on the native side. Before timing, both servers
produced the same 20 lines (900 bytes) in real files. The retained object
code also passed a state-only supervised-exit snapshot test, a 21,000
request single-worker run crossing the 20,000-request incarnation boundary,
and a 5,120-request/16-worker run: every HTTP response and every real
access record matched. Native throughput **and** p99 parity remain open.

## Listener-group handoff and the remaining latency gap

A pooled keep-alive connection is visible only to workers that service its
listener. To distinguish admission from general CPU cost, 16 workers were
split over **two** listener/connection pools. Two experimental arms used the
same ready-only probe and normal header/read deadlines, same binary runtime,
and same matched workload as above. The only difference between **own2**
and **steal2** was whether a worker got to probe the other pool when its own
had no ready request.

| arm | throughput, three windows (kreq/s) | wrk p99, same order (ms) |
| --- | --- | --- |
| fixed own group (own2) | 228 / 191 / 207 | 28.29 / 71.15 / 42.78 |
| work can move (steal2) | 234 / 219 / 236 | 4.33 / 3.31 / 5.12 |
| native nginx | 234 / 248 / 225 | 1.34 / 0.487 / 0.424 |

All 12 arms (including the blocking two-group control) had zero HTTP and
socket errors. Both exploratory programs separately completed 6,000 mixed
GET/HEAD/404 requests and exactly 6,001 correct lines in a regular log
(including the readiness check). This isolates one cause of long tails, not
all of them. The data do **not** establish nginx parity. A ready-only API
requires equivalent accept accounting before a release comparison: these
first arms do not update the existing aggregate accept counter. The current
production branch does not switch to the exploratory listener topology.

A separate two-thread client held 50 valid sessions open and checked every
32-byte body. Even allowing all 50 connections to finish a first exchange
before timing, one-private-listener-per-worker showed hundreds of steady
state (>100 ms) gaps in both uncontaminated rounds. The lag is not confined
to the initial SYN/accept. This client reports observed intervals; its
percentiles should not be mixed with wrk's corrected histogram.

**Rejected change:** removing the second zero-time readiness poll after a
generation-checked claim looked favorable in two short runs. Four rotated
runs with the false-watchdog-exit fixed contradicted it: median 139,431
vs 163,400 req/s with the poll; median p99 2.45 vs 1.12 ms. No errors; the
removal was not integrated. A failed control was discarded, never scored.
[Per-round evidence and controls](bench/nginx-scheduler-diagnosis.json).
