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


class SyncError(Exception):
    pass


class SupabaseClient:
    def __init__(self, url: str, key: str, timeout: float = 10):
        self.base = url.strip().rstrip("/") + f"/rest/v1/{TABLE}"
        self.key = key.strip()
        self.timeout = timeout

    def _req(self, method: str, query: str = "", body=None, prefer: str = ""):
        headers = {"apikey": self.key, "Content-Type": "application/json", "Accept": "application/json"}
        if self.key.count(".") == 2:          # ancienne clé « anon » (format JWT)
            headers["Authorization"] = f"Bearer {self.key}"
        if prefer:
            headers["Prefer"] = prefer
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(self.base + query, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                raw = r.read()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:300]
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
    def __init__(self, root: Path, player: str, url: str, key: str, team: str, interval: float = 5.0):
        super().__init__(daemon=True)
        self.root = Path(root)
        self.player = safe_name(player)
        self.team = team.strip()
        self.client = SupabaseClient(url, key)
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
        write_json(self.state_path, {"team": self.team, "player": self.player, "since": self.since,
                                     "sent": self.sent})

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
