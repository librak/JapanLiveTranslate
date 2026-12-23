"""Checks of the model choice and the download; needs no GPU or internet. Run: uv run test_launcher.py"""

import hashlib
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from launcher import download, suited

assert [suited(m) for m in (16303, 12288, 10240, 8188, 6144, 4096)] == ["7B", "7B", "7B", "1.8B", "1.8B", None]

DATA = bytes(range(256)) * 12000
ranges = []


class Site(BaseHTTPRequestHandler):
    def do_GET(self):
        asked = self.headers.get("Range")
        ranges.append(asked)
        start = int(asked[6:-1]) if asked and self.path != "/plain" else 0
        self.send_response(206 if start else 200)
        self.end_headers()
        self.wfile.write(DATA[start : 2_000_000 if self.path == "/cut" else None])

    def log_message(self, *_):
        pass


def fails(*args):
    try:
        download(*args)
    except OSError:
        return True


site = HTTPServer(("127.0.0.1", 0), Site)
threading.Thread(target=site.serve_forever, daemon=True).start()
url, sha = f"http://127.0.0.1:{site.server_port}", hashlib.sha256(DATA).hexdigest()
with tempfile.TemporaryDirectory() as d:
    path, seen = Path(d, "new", "model"), []
    # Cut off: no finished file; the next try goes on from there.
    assert fails(url + "/cut", path, len(DATA), sha, seen.append) and not path.exists()
    download(url + "/", path, len(DATA), sha, seen.append)
    assert path.read_bytes() == DATA and ranges == [None, "bytes=2000000-"], ranges
    assert seen == sorted(seen) and seen[-1] == len(DATA)
    # A server that ignores the range starts over instead of joining the wrong bytes.
    path.unlink()
    fails(url + "/cut", path, len(DATA), sha, seen.append)
    download(url + "/plain", path, len(DATA), sha, seen.append)
    assert path.read_bytes() == DATA
    # Wrong content is thrown away.
    path.unlink()
    assert fails(url + "/", path, len(DATA), "0" * 64, seen.append)
    assert not list(path.parent.iterdir())
print("ok")
