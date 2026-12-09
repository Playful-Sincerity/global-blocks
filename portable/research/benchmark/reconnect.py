"""Compare verified revision walks and batches on an offline Linux loopback server."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from time import perf_counter_ns, sleep
from urllib.error import HTTPError
from urllib.request import urlopen

from portable.engine import Store, snapshot
from portable.hosted import cached, ingest, inspect_download, pull

GIST = "c" * 32
KEY = "blk_" + "E" * 26


def body(rev):
    return f"Port du Pré — départ {rev:03d}."


def record(rev):
    text = body(rev)
    block = dict(format="gb-hosted-trial-1", id=KEY, revision=rev, text=text,
                 digest=snapshot.digest(text), parent_digest=snapshot.digest(body(rev-1)) if rev>1 else None)
    doc = "Avant\r\n" + snapshot.encode(text, KEY, rev, "block.json") + "\r\nAprès.\r\n"
    return {"id":GIST, "files":{"block.json":{"content":json.dumps(block)},
                                "brief.md":{"content":doc}}}


class Authority:
    def __init__(self):
        self.records = [None, *(record(i) for i in range(1,66))]
        self.head = 1
        self.delay_ms = 0
        self.refuse = None
        self.calls = []
        self.base = ""

    def response(self, route):
        if self.refuse in {route, "*"}:
            raise ConnectionError("fixture outage")
        if route == "/latest":
            return dict(self.records[self.head],
                        history=[dict(version=f"{rev:040x}") for rev in range(self.head,0,-1)])
        if route.startswith("/rev/"):
            return self.records[int(route[5:],16)]
        if route.startswith("/after/"):
            return self.records[int(route[7:])+1:self.head+1]
        raise ValueError(route)

    def fetch(self, gist, commit=None):
        assert gist == GIST
        return self.get("/latest" if commit is None else "/rev/"+commit)

    def get(self, route):
        with urlopen(self.base+route,timeout=10) as response:
            return json.load(response)


@contextmanager
def serving(authority):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            sleep(authority.delay_ms/1000)
            try:
                payload = json.dumps(authority.response(self.path),separators=(",",":")).encode()
                status = 200
            except ConnectionError:
                status, payload = 503, b"fixture outage"
            authority.calls.append((self.path,status,len(payload)))
            self.send_response(status)
            self.send_header("Content-Length",str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
    with HTTPServer(("127.0.0.1",0), Handler) as server:
        authority.base = f"http://127.0.0.1:{server.server_port}"
        worker = Thread(target=server.serve_forever,daemon=True)
        worker.start()
        try:
            yield
        finally:
            server.shutdown()
            worker.join()


def fixture(root, authority):
    authority.head,authority.delay_ms,authority.refuse=1,0,None
    path=root/"replica.sqlite"
    assert pull(path,GIST,authority.fetch)==(1,"updated")
    _, saved=cached(path,GIST)
    clean=saved.encode()
    dirty=saved.replace(body(1),"Proposition locale — mardi.").encode()
    for name,data in (("clean.md",clean),("dirty.md",dirty)):
        (root/name).write_bytes(data)
    authority.refuse="*"
    try:
        pull(path,GIST,authority.fetch)
    except HTTPError as e:
        assert e.code==503
    else:
        raise AssertionError("Expected a refused lookup")
    assert cached(path,GIST)[1].encode()==clean
    authority.refuse=None
    return path,clean,dirty


def run(root, authority, missing, delay, arm):
    path,clean,dirty=fixture(root,authority)
    authority.head,authority.delay_ms=missing+1,delay
    authority.calls.clear()
    start=perf_counter_ns()
    if arm=="walk":
        result=pull(path,GIST,authority.fetch)
    else:
        store=Store(path)
        rev,_=cached(path,GIST)
        for r in authority.get(f"/after/{rev}"):
            result=ingest(store,GIST,r)
    elapsed=perf_counter_ns()-start
    assert result==(missing+1,"updated")
    store=Store(path)
    for rev in range(1,authority.head+1):
        assert store.read_block(KEY,rev)==(rev,body(rev))
    for name,data,state in (("clean.md",clean,"can-refresh"),("dirty.md",dirty,"review")):
        actual=(root/name).read_bytes()
        assert actual==data
        review=inspect_download(path,GIST,actual.decode())
        assert review["state"]==state and review["proposal"].encode()==data
        assert review["base"].encode()==clean and review["current_revision"]==authority.head
    return dict(missing=missing,delay_ms=delay,arm=arm,elapsed_ns=elapsed,
                requests=len(authority.calls),response_bytes=sum(x[2] for x in authority.calls),
                verified_revisions=missing+1,downloads_preserved=2)


def interrupted(root, authority):
    path,clean,dirty=fixture(root,authority)
    authority.head=9
    authority.refuse=f"/rev/{5:040x}"
    try:
        pull(path,GIST,authority.fetch)
    except HTTPError as e:
        assert e.code==503
    else:
        raise AssertionError("Missing injected transport failure")
    prefix,_=cached(path,GIST)
    assert prefix==4
    authority.refuse=None
    assert pull(path,GIST,authority.fetch)==(9,"updated")
    assert (root/"dirty.md").read_bytes()==dirty
    review=inspect_download(path,GIST,dirty.decode())
    assert review["state"]=="review" and review["base"].encode()==clean
    return dict(old=1,retained_prefix=prefix,retried=9,dirty_bytes_preserved=True)


def main():
    if not __debug__:
        raise SystemExit("Run with assertions enabled")
    authority=Authority()
    rows=[]
    with serving(authority):
        for missing in (1,8,64):
            for delay in (0,20):
                for pair in range(3):
                    for arm in (("walk","batch") if pair%2==0 else ("batch","walk")):
                        with TemporaryDirectory() as tmp:
                            rows.append(dict(pair=pair,**run(Path(tmp),authority,missing,delay,arm)))
        with TemporaryDirectory() as tmp:
            recovery=interrupted(Path(tmp),authority)
    print(json.dumps(dict(environment="container loopback, synthetic JSON authority",
                          rows=rows, interrupted_walk=recovery),indent=2))


if __name__=="__main__":
    main()
