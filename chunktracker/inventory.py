"""Logique du calcul de valeur d'inventaire : prix, découpage des cases, reconnaissance des icônes.

Les icônes ne sont pas fournies avec l'app : l'utilisateur montre chaque item une fois
(« apprentissage ») et l'app compare ensuite les cases à ces exemples.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np
from PIL import Image

# Prix de l'admin shop donnés par Mathis (prix à l'unité). None = prix inconnu.
DEFAULT_PRICES: dict[str, Optional[float]] = {
    "Champignon rouge": 1.5, "Charbon": 2, "Redstone": 0.5, "Oeuf": 0.04, "Ficelle": None,
    "Pomme de terre": 0.03, "Obsidienne": 4, "Cactus": 0.38, "Laine": 3.97, "Lingot de paladium": 25,
    "Pomme": 7, "Boule de slime": 0.16, "Quartz du nether": 2.56, "Champignon marron": 1.75,
    "Larme de ghast": 11.93, "Oeil d'araignée fermenté": 4, "Tête de wither": None, "Silex": 0.56,
    "Graine de blé": 0.23, "Plume": 0.03, "Terre": 0.2, "Bois de chêne": 1.38, "Poche d'encre": 1,
    "Verrue du nether": 0.18, "Carotte": 0.4, "Bâton de blaze": None, "Os": 0.01, "Sable": 0.3,
    "Perle du néant": None, "Pastèque": 0.27, "Steak cuit": 1.67, "Poudre à canon": 0.02,
    "Poudre de pierre lumineuse": 0.26, "Canne à sucre": 0.23, "Oeil d'araignée": 0.43, "Cuir": 0.68,
    "Diamant": 6.47, "Pierre": 0.18, "Lingot de fer": 2.5, "Sable des âmes": 0.58, "Lingot d'or": 0.19,
    "Émeraude": 20, "Lingot d'améthyste": 3.97, "Findium": 67.37,
}


def parse_price(text: str) -> Optional[float]:
    t = (text or "").strip().replace(" ", "").replace(",", ".").replace("$", "").replace("€", "")
    if not t or t in ("...", "…", "-", "?"):
        return None
    try:
        v = float(t)
    except ValueError:
        return None
    return v if v >= 0 else None


def fmt_price(v: Optional[float]) -> str:
    if v is None:
        return "?"
    s = f"{v:,.2f}".replace(",", " ").replace(".", ",")
    return s


class TeamFolder:
    """Un dossier où chaque joueur a son fichier <pseudo>.json ; on écrit le sien, on lit tous les autres."""

    def __init__(self, folder: Path, player: str):
        from .storage import safe_name
        self.folder = Path(folder)
        self.player = safe_name(player)
        self.path = self.folder / f"{self.player}.json"
        self._mtimes: dict[str, float] = {}

    def own(self, default):
        from .storage import read_json
        return read_json(self.path, default) if self.path.exists() else default

    def write(self, data):
        from .storage import write_json
        write_json(self.path, data)

    def others(self) -> dict[str, dict]:
        from .storage import read_json
        out = {}
        if self.folder.exists():
            for f in self.folder.glob("*.json"):
                if f.stem != self.player:
                    d = read_json(f)
                    if d is not None:
                        out[f.stem] = d
        return out

    def changed(self) -> bool:
        """True si un fichier de coéquipier a changé depuis le dernier appel."""
        cur = {}
        if self.folder.exists():
            for f in self.folder.glob("*.json"):
                if f.stem != self.player:
                    try:
                        cur[f.stem] = f.stat().st_mtime
                    except OSError:
                        pass
        ch = cur != self._mtimes
        self._mtimes = cur
        return ch


class PriceBook:
    """Prix partagés : chaque joueur enregistre ses changements datés, le plus récent gagne."""

    def __init__(self, folder: Path, player: str = "moi", legacy: Optional[Path] = None):
        self.team = TeamFolder(folder, player)
        self.player = self.team.player
        self.mine: dict[str, dict] = self.team.own({}).get("prices", {}) if self.team.path.exists() else {}
        if not self.team.path.exists() and legacy is not None and Path(legacy).exists():
            self._import_legacy(Path(legacy))
        self.prices: dict[str, Optional[float]] = {}
        self.meta: dict[str, dict] = {}
        self.team.changed()
        self._merge()

    def _import_legacy(self, legacy: Path):
        try:
            old = json.loads(legacy.read_text(encoding="utf-8"))
            at = legacy.stat().st_mtime
        except (OSError, ValueError):
            return
        for item, p in old.items():
            if item not in DEFAULT_PRICES or DEFAULT_PRICES[item] != p:
                self.mine[item] = {"p": p, "at": at, "src": "manuel"}
        self.save()

    def _merge(self):
        entries: dict[str, dict] = {k: {"p": v, "at": 0, "src": "origine", "by": ""} for k, v in DEFAULT_PRICES.items()}
        sources = [(self.player, self.mine)] + [(n, d.get("prices", {})) for n, d in self.team.others().items()]
        for who, prices in sources:
            for item, e in prices.items():
                if item not in entries or e.get("at", 0) > entries[item].get("at", 0):
                    entries[item] = {**e, "by": who}
        self.meta = {k: e for k, e in entries.items() if not e.get("del")}
        self.prices = {k: e.get("p") for k, e in self.meta.items()}

    def refresh(self) -> bool:
        if self.team.changed():
            self._merge()
            return True
        return False

    def save(self):
        self.team.write({"player": self.player, "prices": self.mine})

    def items(self) -> list[str]:
        return sorted(self.prices, key=lambda s: s.lower())

    def get(self, item: str) -> Optional[float]:
        return self.prices.get(item)

    def set(self, item: str, price: Optional[float], source: str = "manuel"):
        self.mine[item] = {"p": price, "at": time.time(), "src": source}
        self.save()
        self._merge()

    def remove(self, item: str):
        self.mine[item] = {"p": None, "at": time.time(), "src": "manuel", "del": True}
        self.save()
        self._merge()

    def reset_defaults(self):
        now = time.time()
        for k, v in DEFAULT_PRICES.items():
            self.mine[k] = {"p": v, "at": now, "src": "origine"}
        self.save()
        self._merge()

    def updated_text(self, item: str) -> str:
        e = self.meta.get(item)
        if not e or not e.get("at"):
            return ""
        when = time.strftime("%d/%m %H:%M", time.localtime(e["at"]))
        who = e.get("by") or ""
        return f"{when} ({e.get('src', '')}{', ' + who if who and who != self.player else ''})"


def total(quantities: dict[str, int], book: PriceBook) -> tuple[float, list[str]]:
    """Renvoie (total, items sans prix)."""
    s, missing = 0.0, []
    for item, q in quantities.items():
        if q <= 0:
            continue
        p = book.get(item)
        if p is None:
            missing.append(item)
        else:
            s += p * q
    return s, missing


# ------------------------------------------------------------------ grille de cases

@dataclass
class Slot:
    index: int
    row: int
    col: int
    box: tuple[int, int, int, int]  # left, top, right, bottom dans l'image capturée


def split_grid(width: int, height: int, cols: int = 9) -> tuple[list[Slot], float]:
    """Découpe la zone en cases Minecraft (18 pixels GUI chacune).

    Gère l'espace de 4 pixels GUI entre l'inventaire et la barre rapide si la zone l'inclut.
    Renvoie (cases, échelle GUI).
    """
    S = width / cols
    g = S / 18
    n = height / S
    gap_rows: set[int] = set()
    rows = max(1, round(n))
    if abs(n - round(n)) > 0.12:
        n2 = (height - 4 * g) / S
        if abs(n2 - round(n2)) <= 0.12 and round(n2) >= 2:
            rows = round(n2)
            gap_rows = {rows - 1}       # la barre rapide est la dernière ligne
    slots = []
    for r in range(rows):
        top = r * S + (4 * g if r in gap_rows else 0)
        for c in range(cols):
            left = c * S
            slots.append(Slot(len(slots), r, c, (round(left), round(top), round(left + S), round(top + S))))
    return slots, g


SIG = 16  # taille de la signature d'icône


def icon_signature(slot_img: Image.Image) -> np.ndarray:
    """Icône 16x16 (sans le bord de la case), en float."""
    w, h = slot_img.size
    g = w / 18
    icon = slot_img.crop((round(g), round(g), round(g + 16 * g), round(g + 16 * g)))
    return np.asarray(icon.convert("RGB").resize((SIG, SIG), Image.BOX), dtype=np.float32)


# zone comparée : on ignore le coin bas-droit où s'affiche la quantité
_MASK = np.ones((SIG, SIG), dtype=bool)
_MASK[9:, 5:] = False


def is_empty(sig: np.ndarray) -> bool:
    """Une case vide est un aplat gris (≈ 139,139,139) : très peu de variation."""
    return float(sig.reshape(-1, 3).std(axis=0).max()) < 6.0


def distance(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.abs(a - b)[_MASK].mean())


class IconLibrary:
    """Exemples d'icônes appris (par toi et par tes coéquipiers)."""

    def __init__(self, folder: Path, player: str = "moi", legacy: Optional[Path] = None):
        self.team = TeamFolder(folder, player)
        own = self.team.own({})
        if not self.team.path.exists() and legacy is not None and Path(legacy).exists():
            try:
                own = {"samples": [{**e, "at": 1} for e in json.loads(Path(legacy).read_text(encoding="utf-8"))]}
            except (OSError, ValueError):
                own = {}
        self.mine: list[dict] = own.get("samples", [])
        self.forgotten: dict[str, float] = own.get("forgotten", {})
        self.samples: list[tuple[str, np.ndarray]] = []
        self.team.changed()
        self._merge()

    def _merge(self):
        forgotten = dict(self.forgotten)
        others = self.team.others()
        for d in others.values():
            for it, t in d.get("forgotten", {}).items():
                forgotten[it] = max(forgotten.get(it, 0), t)
        out = []
        for entries in [self.mine] + [d.get("samples", []) for d in others.values()]:
            for e in entries:
                try:
                    if e.get("at", 0) < forgotten.get(e["item"], -1):
                        continue
                    out.append((e["item"], np.array(e["sig"], dtype=np.float32).reshape(SIG, SIG, 3)))
                except (KeyError, ValueError):
                    pass
        self.samples = out

    def refresh(self) -> bool:
        if self.team.changed():
            self._merge()
            return True
        return False

    def save(self):
        self.team.write({"samples": self.mine, "forgotten": self.forgotten})

    def learn(self, item: str, sig: np.ndarray):
        # pas de doublon quasi identique
        for it, s in self.samples:
            if it == item and distance(s, sig) < 3:
                return
        self.mine.append({"item": item, "sig": np.round(sig).astype(int).flatten().tolist(), "at": time.time()})
        self.samples.append((item, sig.astype(np.float32)))
        self.save()

    def forget(self, item: str):
        self.mine = [e for e in self.mine if e.get("item") != item]
        self.forgotten[item] = time.time()
        self.save()
        self._merge()

    def known_items(self) -> set[str]:
        return {it for it, _ in self.samples}

    def match(self, sig: np.ndarray, threshold: float = 8.0) -> tuple[Optional[str], float]:
        best, best_d = None, 1e9
        for it, s in self.samples:
            d = distance(s, sig)
            if d < best_d:
                best, best_d = it, d
        return (best, best_d) if best_d <= threshold else (None, best_d)


# ------------------------------------------------------------------ quantités

def count_crop(slot_img: Image.Image) -> Image.Image:
    """Coin bas-droit de la case, où Minecraft écrit la quantité."""
    w, h = slot_img.size
    g = w / 18
    # chiffres entre x=4..16 et y=10..16 (pixels GUI) ; on exclut le bord clair de la case (17)
    return slot_img.crop((round(3 * g), round(9 * g), round(17 * g), round(17 * g)))


def has_count(slot_img: Image.Image) -> bool:
    from .ocr import shadow_seeds
    seed, _ = shadow_seeds(np.asarray(count_crop(slot_img).convert("RGB")))
    return int(seed.sum()) >= 3


def _unused_glyph_count(clean: Image.Image) -> int:
    """Nombre de chiffres = nombre de blocs de colonnes noires séparés (police à espacement fixe)."""
    a = np.asarray(clean) < 128
    cols = a.any(axis=0)
    n, prev = 0, False
    for v in cols:
        if v and not prev:
            n += 1
        prev = v
    return n


def glyphs(slot_img: Image.Image) -> list[np.ndarray]:
    """Découpe le nombre de la case en chiffres, chacun réduit à une petite grille 6x8."""
    from .ocr import preprocess
    clean, _ = preprocess(count_crop(slot_img), "ombre")
    a = np.asarray(clean) < 128
    cols = a.any(axis=0)
    out, x = [], 0
    while x < len(cols):
        if cols[x]:
            x0 = x
            while x < len(cols) and cols[x]:
                x += 1
            g = a[:, x0:x]
            rows = np.where(g.any(axis=1))[0]
            g = g[rows[0]:rows[-1] + 1]
            im = Image.fromarray((g * 255).astype(np.uint8)).resize((6, 8), Image.BOX)
            out.append(np.asarray(im) > 110)
        x += 1
    return out


class DigitLibrary:
    """Chiffres appris quand l'utilisateur corrige une quantité (la police de Minecraft ne change pas,
    donc après quelques corrections la lecture devient exacte)."""

    def __init__(self, folder: Path, player: str = "moi", legacy: Optional[Path] = None):
        self.team = TeamFolder(folder, player)
        own = self.team.own({})
        if not self.team.path.exists() and legacy is not None and Path(legacy).exists():
            try:
                own = {"digits": json.loads(Path(legacy).read_text(encoding="utf-8"))}
            except (OSError, ValueError):
                own = {}
        self.mine: list[dict] = own.get("digits", [])
        self.samples: list[tuple[str, np.ndarray]] = []
        self.team.changed()
        self._merge()

    def _merge(self):
        out = []
        for entries in [self.mine] + [d.get("digits", []) for d in self.team.others().values()]:
            for e in entries:
                try:
                    out.append((e["d"], np.array(e["g"], dtype=bool).reshape(8, 6)))
                except (KeyError, ValueError):
                    pass
        self.samples = out

    def refresh(self) -> bool:
        if self.team.changed():
            self._merge()
            return True
        return False

    def save(self):
        self.team.write({"digits": self.mine})

    def learn(self, slot_img: Image.Image, value: int) -> bool:
        gs = glyphs(slot_img)
        txt = str(value)
        if len(gs) != len(txt):
            return False
        changed = False
        for ch, g in zip(txt, gs):
            if not any(d == ch and np.array_equal(s, g) for d, s in self.samples):
                self.samples.append((ch, g))
                self.mine.append({"d": ch, "g": g.astype(int).flatten().tolist()})
                changed = True
        if changed:
            self.save()
        return True

    def read(self, slot_img: Image.Image) -> Optional[int]:
        if not self.samples:
            return None
        gs = glyphs(slot_img)
        if not gs or len(gs) > 2:
            return None
        txt = ""
        for g in gs:
            best, bd = None, 99
            for d, s in self.samples:
                dist = int((s != g).sum())
                if dist < bd:
                    best, bd = d, dist
            if best is None or bd > 4:
                return None
            txt += best
        v = int(txt)
        return v if 1 <= v <= 64 else None


def read_count(engine, slot_img: Image.Image, digits: "DigitLibrary | None" = None
               ) -> tuple[Optional[int], str]:
    """Lit le nombre affiché sur la case. Renvoie (valeur, source) ; source = "sans" (pas de nombre
    affiché → 1), "appris" (chiffres reconnus, fiable), "ocr" (à vérifier) ou "" (illisible)."""
    if not has_count(slot_img):
        return 1, "sans"
    if digits is not None:
        v = digits.read(slot_img)
        if v is not None:
            return v, "appris"
    if engine is None:
        return None, ""
    from .ocr import preprocess
    clean, _ = preprocess(count_crop(slot_img), "ombre")
    n = len(glyphs(slot_img))
    tries = engine.read_digits_modes() if hasattr(engine, "read_digits_modes") else [engine.read_digits]
    seen = []
    for fn in tries:
        txt = fn(clean)
        d = re.sub(r"\D", "", txt.replace("O", "0").replace("o", "0").replace("l", "1").replace("I", "1"))
        if d:
            seen.append(d)
            if len(d) == n and 1 <= int(d) <= 64:
                return int(d), "ocr"
    return None, ""


@dataclass
class SlotResult:
    slot: Slot
    image: Image.Image
    sig: np.ndarray
    empty: bool
    item: Optional[str] = None
    dist: float = 0.0
    count: Optional[int] = None
    count_src: str = ""


def scan(img: Image.Image, engine, library: IconLibrary, digits: "DigitLibrary | None" = None,
         cols: int = 9) -> list[SlotResult]:
    slots, _ = split_grid(img.width, img.height, cols)
    out = []
    for s in slots:
        sub = img.crop(s.box)
        sig = icon_signature(sub)
        empty = is_empty(sig)
        r = SlotResult(s, sub, sig, empty)
        if not empty:
            r.item, r.dist = library.match(sig)
            try:
                r.count, r.count_src = read_count(engine, sub, digits)
            except Exception:
                r.count, r.count_src = None, ""
        out.append(r)
    return out


def summarize(results: list[SlotResult]) -> tuple[dict[str, int], int]:
    """Quantités par item, et nb de cases non reconnues."""
    q: dict[str, int] = {}
    unknown = 0
    for r in results:
        if r.empty:
            continue
        if r.item is None:
            unknown += 1
            continue
        q[r.item] = q.get(r.item, 0) + (r.count or 1)
    return q, unknown
