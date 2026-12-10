#!/usr/bin/env python3
"""Verify each completed merged-worker request produces exactly one complete access record.

Usage: python3 tests/log_backpressure.py /path/to/slanginx --work-dir /path/to/workdisk
Uses only valid HTTP traffic on loopback; the temporary config and real access log are
created under --work-dir (the current directory by default).
"""
import argparse
import collections
import concurrent.futures
import http.client
import sys
import os
from pathlib import Path
import re
import socket
import subprocess
import tempfile
import time


def exercise(binary, work_dir, workers, clients, count):
    project = Path(__file__).resolve().parent.parent
    body = (project / "www/hello.txt").read_bytes()
    with tempfile.TemporaryDirectory(prefix="nginx-log-check-", dir=work_dir) as folder:
        folder = Path(folder)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        log, config = folder / "access.log", folder / "server.toml"
        text = (project / "slanginx.toml").read_text()
        for pattern, replacement in (
            (r'^port = .*$', f'port = {port}'),
            (r'^access_log = .*$', f'access_log = "{log}"'),
            (r'^# workers = 8$', f'workers = {workers}'),
            (r'^# serve_model = "merged"$', 'serve_model = "merged"'),
        ):
            text, matches = re.subn(pattern, replacement, text, flags=re.M)
            assert matches == 1, pattern
        config.write_text(text)
        with open(folder / "server.log", "wb") as output:
            server = subprocess.Popen([str(binary)], cwd=project, env=dict(os.environ, SLANGINX_CONFIG=str(config)), stdout=output, stderr=output)
            try:
                for _ in range(100):
                    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
                    try:
                        conn.request("GET", "/hello.txt", headers={"User-Agent": "readiness"})
                        result = conn.getresponse()
                        assert result.status == 200 and result.read() == body
                        break
                    except ConnectionRefusedError:
                        if server.poll() is not None:
                            raise RuntimeError((folder / "server.log").read_text())
                        time.sleep(.02)
                    finally:
                        conn.close()
                else:
                    raise RuntimeError("server not ready")

                def run(client):
                    expected = []
                    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=8)
                    try:
                        for seq in range(count):
                            is_head = seq % 4 == 0
                            missing = seq % 4 == 1
                            method = "HEAD" if is_head else "GET"
                            path = "/not-present.txt" if missing else "/hello.txt"
                            status = 404 if missing else 200
                            content = b"not found\n" if missing else body
                            tag = f"log-regression-{client}-{seq}"
                            conn.request(method, path, headers={"User-Agent": tag})
                            try:
                                response = conn.getresponse()
                            except (OSError, http.client.HTTPException) as error:
                                raise AssertionError(f"{tag} {method} {path}: {error}") from error
                            assert response.status == status, (tag, response.status)
                            assert int(response.getheader("Content-Length")) == len(content)
                            received = response.read()
                            assert received == (b"" if is_head else content), tag
                            expected.append((tag, method, path, status, len(received)))
                    finally:
                        conn.close()
                    return expected

                with concurrent.futures.ThreadPoolExecutor(max_workers=clients) as threads:
                    expected = collections.Counter(x for xs in threads.map(run, range(clients)) for x in xs)
                deadline = time.monotonic() + 3
                while True:
                    lines = log.read_text().splitlines()
                    if sum('"log-regression-' in l for l in lines) >= clients * count or time.monotonic() >= deadline:
                        break
                    time.sleep(.02)
                actual = collections.Counter()
                for line in lines:
                    match = re.fullmatch(r'(\S+) (\S+) (\S+) (\d+) (\d+) "([^"]*)"', line)
                    assert match, ("partial or interleaved log line", line)
                    peer, method, path, status, size, tag = match.groups()
                    assert peer != "-"
                    if tag != "readiness":
                        actual[(tag, method, path, int(status), int(size))] += 1
                assert len(lines) == clients * count + 1
                assert actual == expected, (list((expected-actual).items())[:2], list((actual-expected).items())[:2])
                print(f"PASS workers={workers} clients={clients} verified_responses={clients * count} exact_access_lines={len(lines)}")
            except Exception:
                print("server exit:", server.poll(), "output:", (folder / "server.log").read_text()[-800:], file=sys.stderr)
                if log.exists():
                    print("last access records:", log.read_text().splitlines()[-3:], file=sys.stderr)
                raise
            finally:
                server.terminate()
                server.wait(timeout=5)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--work-dir", type=Path, default=Path.cwd())
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--clients", type=int, default=20)
    parser.add_argument("--count", type=int, default=128)
    args = parser.parse_args()
    exercise(args.binary.resolve(), args.work_dir.resolve(), args.workers, args.clients, args.count)
