"""Lecture de l'historique de la banque de faction (menu Faction → Banque de Paladium).

Le tableau affiche, du plus récent au plus ancien :
    PERSONNE      GRADE      DATE              MONTANT
    TirixL2L      [leader]   29 nov., 2026     -10 000 $
    Wallkdono     [admin]    29 nov., 2026     +5 600 $
L'app capture les lignes visibles, les lit (OCR) et les raccorde à l'historique déjà connu
de l'équipe : seules les lignes nouvelles sont ajoutées. Il n'y a pas d'heure dans le tableau,
donc deux lignes identiques le même jour sont distinguées par leur position dans la liste.
"""
from __future__ import annotations

import datetime as dt
import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Optional


def _plain(s: str) -> str:
    s = unicodedata.normalize("NFD", s)
    return "".join(c for c in s if unicodedata.category(c) != "Mn").lower()


MONTHS = {"jan": 1, "fev": 2, "mar": 3, "avr": 4, "mai": 5, "juin": 6, "juil": 7, "aou": 8, "sep": 9,
          "oct": 10, "nov": 11, "dec": 12, "feb": 2, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8}

ROW_RE = re.compile(
    r"([A-Za-z0-9_]{3,16})\s*[\[(|]\s*([^\]\)|]{1,20}?)\s*[\])|]\s*"     # pseudo [grade]
    r"(\d{1,2})\s*([A-Za-zÀ-ÿ]{3,9})\.?\s*,?\s*(\d{4})\s*"              # 29 nov., 2026
    r"([+\-−–—~])?\s*(\d[\d\s.,]*?)\s*\$")                               # +20 000 $


@dataclass(frozen=True)
class BankRow:
    person: str
    grade: str
    day: str        # AAAA-MM-JJ
    amount: float   # signé : + dépôt, - retrait

    @property
    def key(self) -> tuple:
        return (self.person.lower(), self.day, self.amount)


def _month(word: str) -> Optional[int]:
    w = _plain(word)
    for k in sorted(MONTHS, key=len, reverse=True):
        if w.startswith(k):
            return MONTHS[k]
    return None


def _amount(num: str) -> Optional[float]:
    t = re.sub(r"\s", "", num)
    if "," in t and len(t.split(",")[-1]) <= 2:
        t = t.replace(".", "").replace(",", ".")
    else:
        t = t.replace(",", "").replace(".", "")
    try:
        v = float(t)
    except ValueError:
        return None
    return v if v > 0 else None


def parse_bank_line(line: str) -> Optional[BankRow]:
    m = ROW_RE.search(line)
    if not m:
        return None
    person, grade, d, mon, year, sign, num = m.groups()
    month = _month(mon)
    amount = _amount(num)
    if month is None or amount is None or sign is None or sign == "~":
        return None   # signe illisible : on ne devine pas dépôt / retrait
    try:
        day = dt.date(int(year), month, int(d))
    except ValueError:
        return None
    return BankRow(person, grade.strip(), day.isoformat(), -amount if sign != "+" else amount)


def parse_bank_text(text: str) -> list[BankRow]:
    """Lignes lues, dans l'ordre de l'écran (la plus récente en haut)."""
    return [r for r in (parse_bank_line(line) for line in text.splitlines()) if r is not None]


def preprocess_bank(img):
    """Texte clair (blanc, vert ou rouge) sur fond sombre -> texte noir sur blanc, agrandi x3."""
    import numpy as np
    from PIL import Image
    a = np.asarray(img.convert("RGB")).astype("int16")
    g = (255 - a.max(axis=2)).clip(0, 255).astype("uint8")
    out = Image.fromarray(g)
    return out.resize((out.width * 3, out.height * 3), Image.LANCZOS)


def similar_name(a: str, b: str) -> bool:
    """Pseudos égaux, ou presque (une lettre mal lue par l'OCR : « TirixL2b » pour « TirixL2L »)."""
    a, b = a.lower(), b.lower()
    return a == b or (abs(len(a) - len(b)) <= 1 and SequenceMatcher(None, a, b).ratio() >= 0.8)


def same_row(a: tuple, b: tuple) -> bool:
    return a[1] == b[1] and abs(a[2] - b[2]) < 0.005 and similar_name(a[0], b[0])


def align(known: list[tuple], seen: list[tuple]) -> Optional[int]:
    """Décalage s tel que seen[j] correspond à known[j + s] sur la partie commune. Les deux listes
    vont de la plus récente à la plus ancienne. s < 0 : les -s premières lignes vues sont nouvelles.
    Tolère une ligne mal lue sur 4 (au moins 2 lignes identiques, et toutes si moins de 3 en commun)."""
    if not known or not seen:
        return None
    best = None
    for s in range(-(len(seen) - 1), len(known)):
        pairs = [(j, j + s) for j in range(len(seen)) if 0 <= j + s < len(known)]
        if len(pairs) < min(2, len(seen), len(known)):
            continue
        ok = sum(same_row(seen[j], known[k]) for j, k in pairs)
        bad = len(pairs) - ok
        if bad > (0 if len(pairs) < 3 else len(pairs) // 4) or ok < min(2, len(pairs)):
            continue
        score = (ok, -bad, -abs(s))
        if best is None or score > best[0]:
            best = (score, s)
    return None if best is None else best[1]


def new_rows(known: list[tuple], seen: list[BankRow]) -> Optional[tuple[list[BankRow], list[BankRow]]]:
    """(nouvelles lignes au-dessus de l'historique connu, lignes plus anciennes en dessous),
    ou None si les lignes vues ne se raccordent pas à l'historique connu."""
    if not seen:
        return [], []
    if not known:
        return list(seen), []
    s = align(known, [r.key for r in seen])
    if s is None:
        return None
    top = seen[:-s] if s < 0 else []
    older = seen[len(known) - s:] if len(seen) + s > len(known) else []
    return top, older


def stitch(session: list[BankRow], seen: list[BankRow]) -> list[BankRow]:
    """Recolle les écrans successifs pendant que le joueur fait défiler la liste (banque ouverte) :
    renvoie la liste complète vue depuis l'ouverture, de la plus récente à la plus ancienne."""
    if not session:
        return list(seen)
    s = align([r.key for r in session], [r.key for r in seen])
    if s is None:
        return list(seen)          # saut dans la liste : on recommence à partir de cet écran
    out = list(seen[:-s]) + list(session) if s < 0 else list(session)
    if len(seen) > len(session) - s:          # lignes plus anciennes que la fin de la session
        out += seen[len(session) - s:]
    return out
