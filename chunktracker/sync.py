"""Synchro en ligne (Supabase) des données d'équipe.

Principe : l'app continue de travailler avec des fichiers locaux, un par joueur
(<dossier>/<serveur>/<monde>/<pseudo>.json, <dossier>/inventaire/prix/<pseudo>.json…).
Ce fil de fond :
  * envoie MES fichiers dès qu'ils changent (une ligne par fichier dans la table) ;
  * télécharge ceux des coéquipiers et les écrit à côté des miens.
La fusion des données reste donc exactement la même qu'avec un dossier partagé.
"""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .storage import read_json, safe_name, write_json

TABLE = "paladium_sync"
ROLES_VIEW = "paladium_equipe"
ROLES_FILE = ".roles.json"
EDITOR_ROLES = ("chef", "admin")


class SyncError(Exception):
    pass


class NoTable(Exception):
    pass


def load_roles(root: Path) -> dict | None:
    """Rôles de l'équipe reçus du serveur. None = pas de rôles : tout le monde peut tout modifier."""
    d = read_json(Path(root) / ROLES_FILE)
    if not isinstance(d, dict) or not any(r in EDITOR_ROLES for r in d.values()):
        return None          # liste vide ou sans chef : on ne bloque personne
    return {str(k).lower(): str(v) for k, v in d.items()}


def can_edit(roles: dict | None, player: str) -> bool:
    return roles is None or roles.get(safe_name(player).lower()) in EDITOR_ROLES


class AuthError(SyncError):
    pass


def _http(url: str, method: str, headers: dict, body=None, timeout: float = 10):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
        return json.loads(raw) if raw else None


class Auth:
    """Compte joueur (Supabase Auth, e-mail + mot de passe).

    Le mot de passe n'est jamais enregistré : seuls l'e-mail et le « jeton de renouvellement »
    (refresh token) sont gardés dans config.json ; le jeton d'accès (1 h) est renouvelé tout seul."""

    def __init__(self, url: str, key: str, email: str = "", refresh_token: str = "",
                 on_change=None, timeout: float = 10):
        self.base = url.strip().rstrip("/") + "/auth/v1"
        self.key = key.strip()
        self.email = email.strip()
        self.refresh_token = refresh_token
        self.access_token = ""
        self.expires_at = 0.0
        self.on_change = on_change        # appelé (email, refresh_token) quand la session change
        self.timeout = timeout
        self._lock = threading.Lock()

    @property
    def logged_in(self) -> bool:
        return bool(self.refresh_token)

    def _call(self, method: str, path: str, body=None, bearer: str = ""):
        headers = {"apikey": self.key, "Content-Type": "application/json", "Accept": "application/json"}
        if bearer:
            headers["Authorization"] = f"Bearer {bearer}"
        try:
            return _http(self.base + path, method, headers, body, self.timeout)
        except urllib.error.HTTPError as e:
            try:
                info = json.loads(e.read().decode("utf-8", "replace") or "{}")
            except ValueError:
                info = {}
            msg = str(info.get("error_description") or info.get("msg") or info.get("message")
                      or info.get("error") or "").lower()
            code = str(info.get("error_code") or "")
            if "invalid login" in msg or code == "invalid_credentials":
                raise AuthError("E-mail ou mot de passe incorrect.")
            if "not confirmed" in msg or code == "email_not_confirmed":
                raise AuthError("Compte pas encore confirmé (demande à l'admin de cocher « Auto Confirm »).")
            if code == "weak_password" or "weak" in msg or "should be at least" in msg or "password should" in msg:
                raise AuthError("Mot de passe trop faible : au moins 8 caractères, lettres et chiffres.")
            if code == "same_password" or ("same" in msg and "password" in msg):
                raise AuthError("Le nouveau mot de passe doit être différent de l'ancien.")
            if e.code in (400, 401, 403):
                raise AuthError("Connexion refusée : reconnecte-toi. " + msg[:150])
            raise SyncError(f"Erreur {e.code} : {msg[:200]}")
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise SyncError(f"Pas de connexion au serveur ({getattr(e, 'reason', e)})")

    def _set(self, res: dict):
        self.access_token = res.get("access_token", "")
        self.refresh_token = res.get("refresh_token", "") or self.refresh_token
        self.expires_at = time.time() + float(res.get("expires_in") or 3600)
        user = res.get("user") or {}
        self.email = user.get("email") or self.email
        if self.on_change:
            self.on_change(self.email, self.refresh_token)

    def login(self, email: str, password: str):
        with self._lock:
            self.email = email.strip()
            self._set(self._call("POST", "/token?grant_type=password",
                                 {"email": self.email, "password": password}) or {})

    def token(self) -> str:
        """Jeton d'accès valide (renouvelé si besoin)."""
        with self._lock:
            if not self.refresh_token:
                raise AuthError("Non connecté : ouvre « Équipe / partage » et connecte-toi.")
            if not self.access_token or time.time() > self.expires_at - 60:
                try:
                    res = self._call("POST", "/token?grant_type=refresh_token",
                                     {"refresh_token": self.refresh_token})
                except AuthError:
                    self.access_token, self.refresh_token = "", ""
                    if self.on_change:
                        self.on_change(self.email, "")
                    raise AuthError("Session expirée : reconnecte-toi dans « Équipe / partage ».")
                self._set(res or {})
            return self.access_token

    def change_password(self, new_password: str):
        if len(new_password) < 8:
            raise AuthError("Mot de passe trop court (8 caractères minimum).")
        self._call("PUT", "/user", {"password": new_password}, bearer=self.token())

    def logout(self):
        with self._lock:
            tok, self.access_token, self.refresh_token = self.access_token, "", ""
        if tok:
            try:
                self._call("POST", "/logout", bearer=tok)
            except SyncError:
                pass
        if self.on_change:
            self.on_change(self.email, "")


class SupabaseClient:
    def __init__(self, url: str, key: str, timeout: float = 10, auth: Auth | None = None):
        self.rest = url.strip().rstrip("/") + "/rest/v1/"
        self.base = self.rest + TABLE
        self.key = key.strip()
        self.timeout = timeout
        self.auth = auth

    def _req(self, method: str, query: str = "", body=None, prefer: str = "", table: str = TABLE):
        headers = {"apikey": self.key, "Content-Type": "application/json", "Accept": "application/json"}
        if self.auth is not None:
            headers["Authorization"] = f"Bearer {self.auth.token()}"
        elif self.key.count(".") == 2:          # ancienne clé « anon » (format JWT)
            headers["Authorization"] = f"Bearer {self.key}"
        if prefer:
            headers["Prefer"] = prefer
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(self.rest + table + query, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                raw = r.read()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:300]
            if table != TABLE and e.code == 404:
                raise NoTable(table)
            if e.code == 403 and "row-level security" in detail and method != "GET":
                raise AuthError("Écriture refusée : ton compte n'est pas relié à ce pseudo (demande au chef de "
                                "vérifier la liste des membres dans Supabase).")
            if e.code in (401, 403) and self.auth is not None:
                raise AuthError("Accès refusé : ton compte n'a pas accès aux données de l'équipe. " + detail)
            if e.code in (401, 403) and "42501" in detail:
                raise AuthError("Accès réservé aux membres connectés : renseigne ton e-mail et ton mot de passe.")
            if e.code in (401, 403):
                raise SyncError("Clé refusée : vérifie que c'est bien la clé « anon public » / « publishable ». "
                                + detail)
            if e.code == 404:
                raise SyncError("Table introuvable : as-tu bien lancé le script SQL dans Supabase ? " + detail)
            raise SyncError(f"Erreur {e.code} : {detail}")
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise SyncError(f"Pas de connexion au serveur ({getattr(e, 'reason', e)})")

    def upsert(self, rows: list[dict]):
        self._req("POST", "?on_conflict=team,kind,scope,player", rows,
                  prefer="resolution=merge-duplicates,return=minimal")

    def pull(self, team: str, since: str | None):
        q = {"team": f"eq.{team}", "select": "kind,player,data,updated_at", "order": "updated_at.asc",
             "limit": "1000"}
        if since:
            q["updated_at"] = f"gt.{since}"
        return self._req("GET", "?" + urllib.parse.urlencode(q)) or []

    def roles(self) -> dict | None:
        """{pseudo en minuscules: rôle}, ou None si l'équipe n'utilise pas les rôles."""
        try:
            rows = self._req("GET", "?select=pseudo,role", table=ROLES_VIEW) or []
        except NoTable:
            return None
        return {str(r.get("pseudo", "")).lower(): str(r.get("role", "membre")) for r in rows if r.get("pseudo")}

    def test(self, team: str) -> int:
        """Vérifie l'accès. Renvoie le nb de lignes de l'équipe."""
        return len(self._req("GET", "?" + urllib.parse.urlencode(
            {"team": f"eq.{team}", "select": "player", "limit": "1000"})) or [])


def _kind_to_dir(root: Path, kind: str) -> Path | None:
    parts = [p for p in kind.split("/") if p]
    if not parts or any(p in (".", "..") or safe_name(p) != p for p in parts):
        return None          # chemin suspect envoyé par quelqu'un : ignoré
    return root.joinpath(*parts)


class SyncThread(threading.Thread):
    def __init__(self, root: Path, player: str, url: str, key: str, team: str, interval: float = 5.0,
                 auth: Auth | None = None):
        super().__init__(daemon=True)
        self.root = Path(root)
        self.player = safe_name(player)
        self.team = team.strip()
        self.auth = auth
        self.client = SupabaseClient(url, key, auth=auth)
        self.interval = interval
        self._stop = threading.Event()
        self._kick = threading.Event()
        self.state_path = self.root / ".synchro.json"
        st = read_json(self.state_path, {}) or {}
        if st.get("team") != self.team or st.get("player") != self.player:
            st = {}
        self.since: str | None = st.get("since")
        self.sent: dict[str, float] = st.get("sent", {})
        self.status = "Connexion…"
        self.ok = False
        self.last_ok = 0.0
        self.downloaded = 0
        self._roles_at = 0.0
        self.role = ""

    def stop(self):
        self._stop.set()
        self._kick.set()

    def kick(self):
        self._kick.set()

    def run(self):
        while not self._stop.is_set():
            try:
                self.cycle()
                self.ok = True
                self.last_ok = time.time()
                self.status = "Synchronisé à " + time.strftime("%H:%M:%S")
            except AuthError as e:
                self.ok = False
                self.status = str(e)
                if self.auth is not None and not self.auth.logged_in:
                    self.interval = max(self.interval, 60)   # inutile d'insister tant qu'on n'est pas reconnecté
            except SyncError as e:
                self.ok = False
                self.status = str(e)
            except Exception as e:  # ne jamais tuer le fil
                self.ok = False
                self.status = f"Erreur : {e}"
            self._kick.wait(self.interval)
            self._kick.clear()

    def cycle(self):
        self.push()
        self.pull()
        if time.time() - self._roles_at > 60:
            self.pull_roles()
        write_json(self.state_path, {"team": self.team, "player": self.player, "since": self.since,
                                     "sent": self.sent})

    def pull_roles(self):
        roles = self.client.roles()
        self._roles_at = time.time()
        path = self.root / ROLES_FILE
        if roles is None:
            self.role = ""
            if path.exists():
                path.unlink()
            return
        self.role = roles.get(self.player.lower(), "")
        if read_json(path) != roles:
            write_json(path, roles)

    def push(self):
        rows, pending = [], {}
        if not self.root.exists():
            return
        for f in self.root.rglob(f"{self.player}.json"):
            rel = f.parent.relative_to(self.root).as_posix()
            try:
                mt = f.stat().st_mtime
            except OSError:
                continue
            if self.sent.get(rel) == mt:
                continue
            data = read_json(f)
            if data is None:
                continue
            rows.append({"team": self.team, "kind": rel, "scope": "", "player": self.player, "data": data})
            pending[rel] = mt
        for i in range(0, len(rows), 20):
            self.client.upsert(rows[i:i + 20])
        self.sent.update(pending)

    def pull(self):
        while True:
            rows = self.client.pull(self.team, self.since)
            for r in rows:
                folder = _kind_to_dir(self.root, r.get("kind", ""))
                player = r.get("player", "")
                if folder is None or not player or safe_name(player) != player:
                    continue
                target = folder / f"{player}.json"
                if player == self.player:
                    # mes propres données : seulement si ce PC ne les a pas (nouvel ordinateur)
                    if target.exists():
                        continue
                write_json(target, r.get("data"))
                if player == self.player:
                    self.sent[folder.relative_to(self.root).as_posix()] = target.stat().st_mtime
                self.downloaded += 1
                self.since = r.get("updated_at") or self.since
            if len(rows) < 1000:
                break
