#!/usr/bin/env python3
"""Normal GET + stop/restart check for the staged exit-notification experiment.
Does not claim graceful completion of requests interrupted by SIGTERM.
"""
import argparse, http.client, os, re, signal, socket, subprocess, tempfile, threading, time
from pathlib import Path

def run(exe, work):
    repo = Path(__file__).resolve().parents[2]
    body = (repo/'www/hello.txt').read_bytes()
    with tempfile.TemporaryDirectory(prefix='nginx-exit-wake-', dir=work) as wd:
        wd = Path(wd)
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        txt = (repo/'slanginx.toml').read_text()
        for pat, val in [(r'^port = .*$', f'port = {port}'), (r'^# workers = 8$', 'workers = 4'), (r'^# serve_model = "merged"$', 'serve_model = "merged"'), (r'^access_log = .*$', f'access_log = "{wd}/access.log"')]:
            txt, n = re.subn(pat, val, txt, flags=re.M)
            assert n == 1, pat
        (wd/'s.toml').write_text(txt)
        env = dict(os.environ, SLANGINX_CONFIG=str(wd/'s.toml'))
        def get():
            c = http.client.HTTPConnection('127.0.0.1',port,timeout=2)
            try:
                c.request('GET','/hello.txt',headers={'User-Agent':'lifecycle-normal'})
                z=c.getresponse()
                assert z.status==200 and z.read()==body
            finally:
                c.close()
        for busy in (True, False):
            with (wd/'server.log').open('ab') as output:
                p = subprocess.Popen([str(exe)],cwd=repo,env=env,stdout=output,stderr=output,start_new_session=True)
                stopped = threading.Event(); attempts=[]; failures=[]
                def caller():
                    while not stopped.is_set():
                        try:
                            get()
                            attempts.append(1)
                        except (AssertionError,OSError,http.client.HTTPException) as err:
                            if not stopped.is_set(): failures.append(repr(err))
                            return
                workers=[]
                try:
                    limit=time.monotonic()+4
                    while True:
                        try:
                            get()
                            break
                        except ConnectionRefusedError:
                            if p.poll() is not None or time.monotonic()>limit: raise
                            time.sleep(.02)
                    if busy:
                        workers=[threading.Thread(target=caller) for _ in range(4)]
                        for t in workers:t.start()
                        limit=time.monotonic()+3
                        while len(attempts)<64 and time.monotonic()<limit: time.sleep(.002)
                        assert len(attempts)>=64 and not failures, failures
                    # Stop accepting new client work immediately before signaling;
                    # previously in-flight client calls may naturally end on close.
                    stopped.set()
                    p.terminate()
                    assert p.wait(timeout=5)==-signal.SIGTERM
                    try: os.killpg(p.pid,0)
                    except ProcessLookupError: pass
                    else: raise AssertionError('server process group survived shutdown')
                    print('PASS', 'busy' if busy else 'idle same-port restart', 'completed_client_calls=',len(attempts))
                finally:
                    stopped.set()
                    for t in workers:t.join(3)
                    if p.poll() is None:
                        os.killpg(p.pid,signal.SIGKILL);p.wait()
if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('binary',type=Path)
    ap.add_argument('--work-dir',type=Path,default=Path.cwd())
    args=ap.parse_args();run(args.binary.resolve(),args.work_dir.resolve())
