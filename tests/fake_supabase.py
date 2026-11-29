import json, threading, datetime, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
ROWS = {}
LOCK = threading.Lock()
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _check(self):
        if self.headers.get("apikey") != "cle-test":
            self.send_response(401); self.end_headers(); self.wfile.write(b'{"message":"Invalid API key"}'); return False
        if not self.path.startswith("/rest/v1/paladium_sync"):
            self.send_response(404); self.end_headers(); return False
        return True
    def do_POST(self):
        if not self._check(): return
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert "on_conflict=team,kind,scope,player" in self.path and "merge-duplicates" in self.headers["Prefer"]
        with LOCK:
            for r in body:
                r["updated_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
                ROWS[(r["team"], r["kind"], r["scope"], r["player"])] = r
        self.send_response(201); self.end_headers()
    def do_GET(self):
        if not self._check(): return
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(self.path).query))
        team = q["team"][3:]
        with LOCK:
            rows = [r for r in ROWS.values() if r["team"] == team]
        if "updated_at" in q:
            since = q["updated_at"][3:]; rows = [r for r in rows if r["updated_at"] > since]
        rows.sort(key=lambda r: r["updated_at"])
        out = json.dumps(rows).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(out)
def start(port=8765):
    srv = ThreadingHTTPServer(("127.0.0.1", port), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv
