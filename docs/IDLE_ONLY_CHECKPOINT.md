# Idle-only cross-pool checkpoint (not a release or full nginx parity)

This is the **exact** candidate built and measured in the four-round trial,
not the every-eighth-request handoff, explicit task yielding, or subsequent
log-writing experiments. A merged worker first checks its home listener;
only when the ready queue is empty can it service the other group. The
single-worker case has no second group. The dispatch model is unchanged.

Requires [SCI 75e091e2](https://github.com/layola13/sci/commit/75e091e2e3e48b58fc0cc7e4fd2ba816a0084205):
install its stdlib declarations and matching native runtime archive together.
All binaries here were built using the standard LLVM release-fast application
command, with the selected archive provided by the SDK (no manual relink):

    sa build-exe src/main.sla --release-fast -o /path/on/workdisk/slanginx-idle
    python3 tests/log_backpressure.py /path/on/workdisk/slanginx-idle --work-dir /path/on/workdisk --workers 16 --clients 40 --count 150

The acceptance gate checks the exact status, 32-byte body or HEAD/404
behavior, and associated access record for every completed request.
Actual: 6,000 correct responses, exactly 6,001 unbroken, matching lines
including the startup probe. SCI's five HTTP runtime tests also passed;
normal split headers get their original bounded parse time.

## Same-window comparison

Linux x86-64, AMD EPYC 9V74, 9 visible CPUs. Explicitly 16 workers in both
servers. Each server ran on CPUs 0–6, wrk 4.1.0 on 7–8, servers sequentially,
1 s warmup followed by 7 s timed for each arm. Four rotated rounds. Each
served the same 32-byte `www/hello.txt` with sendfile and keep-alive. For
the trial both formatted identical access records to /dev/null; the separate
acceptance above checked actual files. Native nginx 1.26.3 logging:

    log_format slabench '$remote_addr $request_method $uri $status $body_bytes_sent "$http_user_agent"';
    access_log /dev/null slabench buffer=8k flush=1ms;

Each server listened on loopback; keep-alive was verified by 51 passive
opens per timed arm. Native settings: worker_connections=1024,
keepalive_requests=100000, keepalive_timeout=65s. With each server up:

    taskset -c 7,8 wrk -t2 -c50 -d1s --latency -H 'User-Agent: sa-bench/1' http://127.0.0.1:18496/hello.txt
    taskset -c 7,8 wrk -t2 -c50 -d7s --latency -H 'User-Agent: sa-bench/1' http://127.0.0.1:18496/hello.txt

| | throughput median, req/s | corrected wrk p99 median |
| --- | ---: | ---: |
| slanginx idle-only | 227,350 | 4.485 ms |
| native nginx | 228,874 | 0.482 ms |

Median throughput ratio 0.993; per-round ratios 0.936, 1.010, 1.086 and
1.026. No HTTP or socket errors in any timed arm. The p99 gap (about 9.3x)
**remains open**. Listening on two groups requires the OS to permit another
listener to bind the same endpoint. This checkpoint is not a claim about
other platforms, workloads, or disk-log throughput.

[Exact per-round counts, latency, errors and CPU masks](bench/idle-only-checkpoint.json).
