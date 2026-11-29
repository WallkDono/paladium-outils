"""Sauvegarde des chunks visités et des marques, partagée entre plusieurs joueurs.

Chaque joueur écrit UNIQUEMENT son propre fichier :
    <dossier>/<serveur>/<monde>/<pseudo>.json
et l'app lit les fichiers de tous les autres pour afficher la carte commune.
Comme personne n'écrit dans le fichier d'un autre, un dossier synchronisé (Google Drive,
OneDrive, Dropbox…) suffit : aucun conflit de synchronisation possible.

Fusion :
  * chunks visités = union de tous les joueurs (moins ceux « dé-visités » plus récemment) ;
  * marques = la plus récente gagne (une marque retirée est gardée comme « effacée » datée).
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path

MARKS = {
    "base": {"label": "Base trouvée", "color": "#ff3b3b"},
    "revoir": {"label": "À revoir", "color": "#ffa500"},
    "vide": {"label": "Rien ici", "color": "#5a7dff"},
}
MARK_CYCLE = [None, "base", "revoir", "vide"]


def safe_name(name: str) -> str:
    name = re.sub(r"[^\w\- ]+", "_", (name or "").strip(), flags=re.UNICODE)
    return name or "defaut"


_safe = safe_name


def key(cx: int, cz: int) -> str:
    return f"{cx},{cz}"


def unkey(k: str) -> tuple[int, int]:
    a, b = k.split(",")
    return int(a), int(b)


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, path)


def read_json(path: Path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


class ChunkStore:
    def __init__(self, data_dir: Path, server: str, world: str, player: str = "moi"):
        self.data_dir = Path(data_dir)
        self.server = server
        self.world = world
        self.player = safe_name(player)
        self.folder = self.data_dir / safe_name(server) / safe_name(world)
        self.path = self.folder / f"{self.player}.json"
        self.legacy_path = self.data_dir / safe_name(server) / f"{safe_name(world)}.json"  # ancienne version
        # mes données
        self.visited: dict[str, dict] = {}
        self.unvisited: dict[str, int] = {}
        self.marks: dict[str, dict] = {}
        # données des autres joueurs (lecture seule) : pseudo -> (mtime, données)
        self.others: dict[str, tuple[float, dict]] = {}
        self.lock = threading.RLock()
        self.dirty = False
        self._merged = None
        self.load()

    # ---------- fichiers ----------
    def load(self) -> None:
        with self.lock:
            data = None
            if self.path.exists():
                data = read_json(self.path)
                if data is None:   # fichier abîmé : on le garde de côté
                    try:
                        self.path.rename(self.path.with_name(self.path.stem + f".corrompu-{int(time.time())}.bak"))
                    except OSError:
                        pass
            elif self.legacy_path.exists():
                data = read_json(self.legacy_path)   # reprise des données de la 1re version
                if data is not None:
                    self.dirty = True
            data = data or {}
            self.visited = data.get("visited", {})
            self.unvisited = data.get("unvisited", {})
            self.marks = data.get("marks", {})
            for m in self.marks.values():
                m.setdefault("at", 0)
                m.setdefault("by", self.player)
            self.refresh_others(force=True)
            self._merged = None

    def refresh_others(self, force: bool = False) -> bool:
        """Relit les fichiers des coéquipiers qui ont changé. Renvoie True si quelque chose a changé."""
        changed = False
        seen = set()
        if self.folder.exists():
            for f in self.folder.glob("*.json"):
                name = f.stem
                if name == self.player:
                    continue
                seen.add(name)
                try:
                    mt = f.stat().st_mtime
                except OSError:
                    continue
                if force or name not in self.others or self.others[name][0] != mt:
                    d = read_json(f)
                    if d is not None:
                        self.others[name] = (mt, d)
                        changed = True
        for gone in set(self.others) - seen:
            del self.others[gone]
            changed = True
        if changed:
            with self.lock:
                self._merged = None
        return changed

    def save(self, force: bool = False) -> None:
        with self.lock:
            if not (self.dirty or force):
                return
            write_json(self.path, {
                "player": self.player, "server": self.server, "world": self.world,
                "saved_at": int(time.time()),
                "visited": self.visited, "unvisited": self.unvisited, "marks": self.marks,
            })
            self.dirty = False

    # ---------- fusion ----------
    def merged(self) -> tuple[dict, dict]:
        """(visités, marques) de toute l'équipe. visités[k]["by"] = premier joueur passé là."""
        with self.lock:
            if self._merged is not None:
                return self._merged
            sources = [(self.player, {"visited": self.visited, "unvisited": self.unvisited, "marks": self.marks})]
            sources += [(p, d) for p, (_, d) in self.others.items()]
            visited: dict[str, dict] = {}
            unvisited: dict[str, int] = {}
            marks: dict[str, dict] = {}
            for p, d in sources:
                for k, t in (d.get("unvisited") or {}).items():
                    unvisited[k] = max(unvisited.get(k, 0), int(t))
            for p, d in sources:
                for k, v in (d.get("visited") or {}).items():
                    if unvisited.get(k, -1) >= v.get("last", 0):
                        continue
                    cur = visited.get(k)
                    if cur is None:
                        visited[k] = {**v, "by": p, "mine": p == self.player}
                    else:
                        if p == self.player:
                            cur["mine"] = True
                        cur["direct"] = cur.get("direct", True) or v.get("direct", True)
                        if v.get("first", 0) < cur.get("first", 0):
                            cur["first"], cur["by"] = v["first"], p
                        cur["last"] = max(cur.get("last", 0), v.get("last", 0))
                for k, m in (d.get("marks") or {}).items():
                    if k not in marks or m.get("at", 0) > marks[k].get("at", 0):
                        marks[k] = {**m, "by": m.get("by", p)}
            marks = {k: m for k, m in marks.items() if m.get("type")}
            self._merged = (visited, marks)
            return self._merged

    def snapshot(self) -> tuple[dict, dict]:
        v, m = self.merged()
        return dict(v), dict(m)

    def players(self) -> list[str]:
        return [self.player] + sorted(self.others)

    # ---------- chunks ----------
    def visit(self, cx: int, cz: int, radius: int = 0) -> int:
        """Marque le chunk (et ceux autour si radius > 0) comme visité. Renvoie le nb de chunks nouveaux
        pour l'équipe."""
        now = int(time.time())
        new = 0
        own_new = False
        with self.lock:
            team, _ = self.merged()
            for dx in range(-radius, radius + 1):
                for dz in range(-radius, radius + 1):
                    k = key(cx + dx, cz + dz)
                    center = dx == 0 and dz == 0
                    if k not in team:
                        new += 1
                    entry = self.visited.get(k)
                    if entry is None:
                        self.visited[k] = {"first": now, "last": now, "n": 1, "direct": center}
                        own_new = True
                    elif center:
                        entry["last"] = now
                        entry["n"] = entry.get("n", 0) + 1
                        entry["direct"] = True
            self.dirty = True
            if own_new or self._merged is None:
                self._merged = None
            else:
                # mise à jour légère sans tout refusionner
                self._merged[0].get(key(cx, cz), {})["last"] = now
        return new

    def unvisit(self, cx: int, cz: int) -> None:
        with self.lock:
            k = key(cx, cz)
            self.visited.pop(k, None)
            self.unvisited[k] = int(time.time())
            self.dirty = True
            self._merged = None

    def is_visited(self, cx: int, cz: int) -> bool:
        return key(cx, cz) in self.merged()[0]

    def visited_by(self, cx: int, cz: int) -> str | None:
        v = self.merged()[0].get(key(cx, cz))
        return v.get("by") if v else None

    def mark(self, cx: int, cz: int, kind: str | None, note: str = "") -> None:
        with self.lock:
            # toujours enregistré dans MON fichier, avec l'heure : la marque la plus récente gagne
            self.marks[key(cx, cz)] = {"type": kind, "note": note if kind else "", "at": time.time(),
                                       "by": self.player}
            self.dirty = True
            self._merged = None

    def get_mark(self, cx: int, cz: int) -> str | None:
        m = self.merged()[1].get(key(cx, cz))
        return m["type"] if m else None

    def get_mark_info(self, cx: int, cz: int) -> dict | None:
        return self.merged()[1].get(key(cx, cz))

    def cycle_mark(self, cx: int, cz: int) -> str | None:
        cur = self.get_mark(cx, cz)
        idx = MARK_CYCLE.index(cur) if cur in MARK_CYCLE else 0
        nxt = MARK_CYCLE[(idx + 1) % len(MARK_CYCLE)]
        self.mark(cx, cz, nxt)
        return nxt

    def clear(self) -> None:
        """Efface MES données (les coéquipiers gardent les leurs)."""
        with self.lock:
            self.visited.clear()
            self.unvisited.clear()
            self.marks.clear()
            self.dirty = True
            self._merged = None

    def stats(self) -> dict:
        visited, marks = self.merged()
        counts = {k: 0 for k in MARKS}
        for m in marks.values():
            counts[m.get("type")] = counts.get(m.get("type"), 0) + 1
        mine = sum(1 for v in visited.values() if v.get("mine"))
        return {"visited": len(visited), "mine": mine, "players": len(self.others) + 1, **counts}

    def export_csv(self, out: Path) -> None:
        visited, marks = self.merged()
        lines = ["chunk_x;chunk_z;bloc_x_min;bloc_z_min;bloc_x_max;bloc_z_max;premiere_visite;visite_par;"
                 "marque;marque_par;note"]
        for k in sorted(set(visited) | set(marks), key=unkey):
            cx, cz = unkey(k)
            v = visited.get(k, {})
            m = marks.get(k, {})
            first = time.strftime("%Y-%m-%d %H:%M", time.localtime(v["first"])) if v else ""
            note = (m.get("note") or "").replace(";", ",")
            lines.append(f"{cx};{cz};{cx*16};{cz*16};{cx*16+15};{cz*16+15};{first};{v.get('by', '')};"
                         f"{m.get('type', '')};{m.get('by', '') if m else ''};{note}")
        Path(out).write_text("\n".join(lines), encoding="utf-8-sig")


def list_profiles(data_dir: Path) -> list[tuple[str, str]]:
    out = set()
    d = Path(data_dir)
    if d.exists():
        for server in (p for p in d.iterdir() if p.is_dir() and p.name != "inventaire"):
            for w in server.iterdir():
                if w.is_dir():
                    out.add((server.name, w.name))
                elif w.suffix == ".json" and ".corrompu-" not in w.name:
                    out.add((server.name, w.stem))
    return sorted(out)
