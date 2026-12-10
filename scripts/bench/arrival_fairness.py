#!/usr/bin/env python3
"""Check how long ordinary incoming HTTP sessions wait beside existing keep-alives.

Start a local server serving this repository's www/hello.txt; then run this
script once per binary under otherwise identical conditions. Reports full
samples, not a client-dependent pass/fail time limit. This diagnostic is not
a throughput benchmark. Only loopback is used.
"""
import argparse
import asyncio
import json
from pathlib import Path
import re
import subprocess
import time

CONTENT = (Path(__file__).resolve().parents[2] / "www" / "hello.txt").read_bytes()


async def request(port):
    start = time.perf_counter()
    reader, writer = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port), 5)
    connected = time.perf_counter()
    try:
        writer.write(b"GET /hello.txt HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
        await writer.drain()
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 8)
        if not re.match(rb"HTTP/1\.[01] 200 ", head):
            raise RuntimeError(f"unexpected HTTP status: {head.splitlines()[0]!r}")
        length = re.search(rb"\r\ncontent-length:\s*(\d+)", head, re.I)
        if not length or int(length[1]) != len(CONTENT):
            raise RuntimeError("wrong Content-Length")
        if await asyncio.wait_for(reader.readexactly(len(CONTENT)), 5) != CONTENT:
            raise RuntimeError("wrong response body")
        return {"connect_ms": (connected-start)*1000, "reply_ms": (time.perf_counter()-connected)*1000}
    finally:
        writer.close()
        await writer.wait_closed()


async def main(wrk, port):
    await request(port)
    cmd = [wrk, "-t2", "-c25", "-d4s", "--latency", f"http://127.0.0.1:{port}/hello.txt"]
    client = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        await asyncio.sleep(.65)
        if client.poll() is not None:
            raise RuntimeError("background client exited before admission measurement")
        samples = await asyncio.gather(*(request(port) for _ in range(20)))
        text, _ = client.communicate(timeout=8)
        if client.returncode:
            raise RuntimeError(text.decode())
    finally:
        if client.poll() is None:
            client.terminate()
            client.wait(timeout=5)
    delays = sorted(s["reply_ms"] for s in samples)
    print(json.dumps({"samples": samples, "p50_ms": (delays[9] + delays[10])/2,
                      "p95_ms": delays[18], "max_ms": delays[-1], "background": text.decode()}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--wrk", default="wrk")
    args = parser.parse_args()
    asyncio.run(main(args.wrk, args.port))
