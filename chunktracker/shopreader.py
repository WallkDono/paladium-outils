"""Lecture des prix dans le shop : on lit l'infobulle (nom + prix) de l'item survolé.

Comme le reste de l'app, on ne fait que des captures d'écran : rien n'est lu dans le jeu.
"""
from __future__ import annotations

import difflib
import re
import sys
import unicodedata
from dataclasses import dataclass
from typing import Optional

import numpy as np
from PIL import Image

# ------------------------------------------------------------------ souris & zone de capture


def cursor_pos(tk_widget=None) -> tuple[int, int]:
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        pt = wintypes.POINT()
        ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
        return pt.x, pt.y
    if tk_widget is not None:
        return tk_widget.winfo_pointerxy()
    return 0, 0


def mouse_down() -> bool:
    """État du bouton gauche de la souris (simple lecture d'état, pas de hook)."""
    if sys.platform != "win32":
        return False
    import ctypes
    return bool(ctypes.windll.user32.GetAsyncKeyState(0x01) & 0x8000)


def center_region(screen: dict) -> dict:
    """Zone par défaut du mode clic : le centre de l'écran, où s'ouvrent les menus du jeu."""
    w, h = int(screen["width"] * 0.6), int(screen["height"] * 0.75)
    return {"left": screen["left"] + (screen["width"] - w) // 2, "top": screen["top"] + (screen["height"] - h) // 2,
            "width": w, "height": h}


def region_around(x: int, y: int, screen: dict, w: int = 900, h: int = 420) -> dict:
    """L'infobulle de Minecraft s'affiche à droite de la souris (ou à gauche près du bord de l'écran) :
    on capture une large bande centrée sur la souris."""
    left = max(screen["left"], x - w // 2)
    top = max(screen["top"], y - h // 3)
    right = min(screen["left"] + screen["width"], left + w)
    bottom = min(screen["top"] + screen["height"], top + h)
    return {"left": int(left), "top": int(top), "width": int(right - left), "height": int(bottom - top)}


def find_tooltip(img: Image.Image) -> Optional[tuple[int, int, int, int]]:
    """Repère le cadre sombre violacé des infobulles Minecraft. Renvoie (gauche, haut, droite, bas) ou None."""
    a = np.asarray(img.convert("RGB")).astype(np.int16)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    # fond des infobulles Minecraft : violet très sombre (16, 0, 16) presque opaque -> vert quasi nul
    dark = (r < 40) & (b < 40) & (g < 16) & (r >= g) & (b >= g) & (np.abs(r - b) < 12)
    if dark.sum() < 400:
        return None
    rows = dark.sum(axis=1)
    cols = dark.sum(axis=0)
    rmask = rows > max(20, rows.max() * 0.4)
    cmask = cols > max(8, cols.max() * 0.4)

    def longest(mask):
        best, cur, start, bs = 0, 0, 0, 0
        for i, v in enumerate(mask):
            if v:
                if cur == 0:
                    start = i
                cur += 1
                if cur > best:
                    best, bs = cur, start
            else:
                cur = 0
        return bs, bs + best

    y0, y1 = longest(rmask)
    x0, x1 = longest(cmask)
    if (y1 - y0) < 12 or (x1 - x0) < 40:
        return None
    pad = 4
    return (max(0, x0 - pad), max(0, y0 - pad), min(img.width, x1 + pad), min(img.height, y1 + pad))


# ------------------------------------------------------------------ texte de l'infobulle

NUM = r"(\d{1,3}(?:[  .']\d{3})*(?:[.,]\d{1,2})?|\d+(?:[.,]\d+)?)"
# mots-clés tolérants aux erreurs d'OCR (« Wente », « emte », « Achal »…)
SELL_RE = re.compile(r"ven|[vw]?[e3]n?[mn]te\b|vend|sell|revente|rachat", re.I)
BUY_RE = re.compile(r"acha|ach[e3]t|chat\b|buy|co[uû]t", re.I)
SELL_WORDS = ("vente", "vendre", "vends", "sell", "revente")
BUY_WORDS = ("achat", "acheter", "achete", "buy")


def _has_word(line: str, words) -> bool:
    """Un mot de la ligne ressemble à l'un des mots-clés (tolère 1 lettre mal lue)."""
    for w in re.findall(r"[a-z0-9]{3,}", line):
        for k in words:
            if difflib.SequenceMatcher(None, w, k).ratio() >= 0.8:
                return True
    return False


# mots qui ne sont jamais un nom d'item (titres et libellés des menus)
NOT_NAME_RE = re.compile(r"achet|vend|shop|boutique|prix|price|quantit|total|confirm|annul|retour|"
                         r"clic|page|categor|catégor|solde|argent|money", re.I)


def _num(s: str) -> Optional[float]:
    """« 1 234,56 », « 1.234,56 », « 1234.56 », « 1,5 » -> float."""
    s = s.replace("\u00a0", " ").strip()
    m = re.fullmatch(r"(.*?)(?:[.,](\d{1,2}))?", s)
    whole, dec = m.group(1), m.group(2)
    whole = re.sub(r"[ .',]", "", whole)
    if not whole.isdigit():
        return None
    return float(whole + ("." + dec if dec else ""))


def strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def norm_name(s: str) -> str:
    s = strip_accents(s.lower())
    s = s.replace("œ", "oe")
    return re.sub(r"[^a-z0-9]+", "", s)


@dataclass
class ShopReading:
    name: str
    sell: Optional[float] = None
    buy: Optional[float] = None
    other: Optional[float] = None   # prix sans mention vente/achat
    per: int = 1          # prix affiché pour combien d'items (ex. « x64 »)
    raw: str = ""

    def price(self, which: str = "vente") -> Optional[float]:
        """Jamais de mélange : si on veut la vente et que seul l'achat est lisible, on ne renvoie rien."""
        p = self.sell if which == "vente" else self.buy
        if p is None and self.sell is None and self.buy is None:
            p = self.other
        if p is None:
            return None
        return p / max(1, self.per)


def _clean_line(line: str) -> str:
    return re.sub(r"\s+", " ", line).strip(" .:-|>»«*•")


def parse_tooltip(text: str, known: Optional[list[str]] = None) -> Optional[ShopReading]:
    """Nom + prix. Si `known` est donné, une ligne qui correspond à un item connu est prise comme nom
    (utile sur un écran d'achat où la 1re ligne est un titre)."""
    lines = [_clean_line(l) for l in (text or "").splitlines()]
    lines = [l for l in lines if l]
    if not lines:
        return None
    name = None
    if known:
        for l in lines:
            cand = re.sub(r"\s*[x×]\s*\d+$", "", l)
            if not re.search(r"\d+\s*[$€]|prix|price", cand, re.I) and match_item(cand, known, 0.85):
                name = match_item(cand, known, 0.85)
                break
    # sinon : première ligne qui contient des lettres et pas de prix
    for l in ([] if name else lines):
        if re.search(r"[A-Za-zÀ-ÿ]{3,}", l) and not re.search(r"\d+\s*[$€]", l) and not NOT_NAME_RE.search(l):
            name = re.sub(r"\s*[x×]\s*\d+$", "", l)
            name = re.sub(r"[^\wÀ-ÿ' \-]+", "", name)          # restes d'OCR (&, |, ®…)
            name = re.sub(r"\s+", " ", name).strip(" -'")
            break
    if not name:
        return None
    rd = ShopReading(name=name, raw=text)
    for l in lines:
        low = strip_accents(l.lower())
        m = re.search(NUM + r"\s*(?:\$|€|coins?|pieces?|po\b)", l, re.I) or \
            (re.search(r"(?:prix|price|ente|chat|sell|buy|:)[^0-9]*" + NUM, l, re.I))
        if not m:
            continue
        v = _num(m.group(1))
        if v is None:
            continue
        per = re.search(r"(?:x|×|par|/|pour)\s*(\d{1,4})\b(?!\s*[$€])", low[m.end():] if m else low)
        if _has_word(low, BUY_WORDS) or BUY_RE.search(low):
            rd.buy = v
        elif _has_word(low, SELL_WORDS) or SELL_RE.search(low):
            rd.sell = v
        elif rd.other is None:
            rd.other = v
        if per and int(per.group(1)) > 1:
            rd.per = int(per.group(1))
    if rd.sell is None and rd.buy is None and rd.other is None:
        return None
    return rd


def match_item(name: str, known: list[str], cutoff: float = 0.78) -> Optional[str]:
    """Retrouve l'item de la liste malgré les erreurs d'OCR et les accents."""
    n = norm_name(name)
    if not n:
        return None
    table = {norm_name(k): k for k in known}
    if n in table:
        return table[n]
    best = difflib.get_close_matches(n, list(table), n=1, cutoff=cutoff)
    return table[best[0]] if best else None
