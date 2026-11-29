import json, threading, datetime, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
ROWS = {}
LOCK = threading.Lock()
# comptes (Supabase Auth simulé) : équipes protégées = celles dont le nom commence par « secu »
USERS = {"alice@test.fr": "motdepasse-A1"}
ACCESS = {}      # jeton d'accès -> email
REFRESH = {}     # jeton de renouvellement -> email (usage unique)
COUNTER = [0]
EQUIPE = None    # liste [{"pseudo":..,"role":..}] servie par la vue paladium_equipe ; None = vue absente
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _json(self, code, obj):
        out = json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(out)
    def _session(self, email):
        COUNTER[0] += 1
        a, r = f"acc{COUNTER[0]}", f"ref{COUNTER[0]}"
        ACCESS[a] = email; REFRESH[r] = email
        return {"access_token": a, "refresh_token": r, "expires_in": 3600, "user": {"email": email}}
    def _user(self):
        h = self.headers.get("Authorization", "")
        return ACCESS.get(h[7:]) if h.startswith("Bearer ") else None
    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n)) if n else {}
    def _auth(self, method):
        if self.headers.get("apikey") != "cle-test":
            return self._json(401, {"message": "Invalid API key"})
        path = self.path[len("/auth/v1"):]
        body = self._body()
        with LOCK:
            if method == "POST" and path == "/token?grant_type=password":
                if USERS.get(body.get("email")) != body.get("password"):
                    return self._json(400, {"code": 400, "error_code": "invalid_credentials", "msg": "Invalid login credentials"})
                return self._json(200, self._session(body["email"]))
            if method == "POST" and path == "/token?grant_type=refresh_token":
                email = REFRESH.pop(body.get("refresh_token"), None)
                if not email:
                    return self._json(400, {"code": 400, "error_code": "refresh_token_not_found", "msg": "Invalid Refresh Token"})
                return self._json(200, self._session(email))
            user = self._user()
            if not user:
                return self._json(401, {"msg": "invalid JWT"})
            if method == "PUT" and path == "/user":
                if len(body.get("password", "")) < 8:
                    return self._json(422, {"error_code": "weak_password", "msg": "Password should be at least 8 characters."})
                USERS[user] = body["password"]
                return self._json(200, {"email": user})
            if method == "POST" and path == "/logout":
                for d in (ACCESS, REFRESH):
                    for k in [k for k, v in d.items() if v == user]:
                        d.pop(k)
                self.send_response(204); self.end_headers(); return
        self._json(404, {})
    def _check(self):
        if self.headers.get("apikey") != "cle-test":
            self.send_response(401); self.end_headers(); self.wfile.write(b'{"message":"Invalid API key"}'); return False
        if not self.path.startswith("/rest/v1/paladium_sync"):
            self.send_response(404); self.end_headers(); return False
        if "team=eq.secu" in self.path or getattr(self, "_secu", False):
            if not self._user():
                self._json(401, {"code": "42501", "message": "permission denied for table paladium_sync"}); return False
        return True
    def do_PUT(self):
        if self.path.startswith("/auth/v1"): return self._auth("PUT")
    def do_POST(self):
        if self.path.startswith("/auth/v1"): return self._auth("POST")
        n = int(self.headers["Content-Length"]); raw = self.rfile.read(n)
        self._secu = b'"team": "secu' in raw
        if not self._check(): return
        body = json.loads(raw)
        assert "on_conflict=team,kind,scope,player" in self.path and "merge-duplicates" in self.headers["Prefer"]
        with LOCK:
            for r in body:
                r["updated_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
                ROWS[(r["team"], r["kind"], r["scope"], r["player"])] = r
        self.send_response(201); self.end_headers()
    def do_GET(self):
        if self.path.startswith("/rest/v1/paladium_equipe"):
            if EQUIPE is None:
                return self._json(404, {"code": "42P01", "message": "relation does not exist"})
            if not self._user():
                return self._json(401, {"code": "42501", "message": "permission denied"})
            return self._json(200, EQUIPE)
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
