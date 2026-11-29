"""Lecture des mouvements d'argent de la faction depuis l'écran du jeu (chat ou menu de la banque).

L'app capture une zone choisie par le joueur, lit le texte (OCR) et repère les lignes du genre :
    « Pseudo a déposé 1 500$ dans la banque de faction »   -> entrée
    « Vous avez déposé 2k$ »                               -> entrée (le joueur de l'app)
    « Pseudo a retiré 300$ de la banque »                  -> sortie
Le format exact de Paladium peut différer : les mots reconnus sont volontairement larges et la
fenêtre « Tester » montre le texte lu pour ajuster.
"""
from __future__ import annotations

import re
import time
import unicodedata
from dataclasses import dataclass
from typing import Optional


def _plain(s: str) -> str:
    s = unicodedata.normalize("NFD", s)
    return "".join(c for c in s if unicodedata.category(c) != "Mn").lower()


IN_WORDS = r"(?:depose|deposer|depot|ajoute|ajouter|verse|donne|envoye|transfere|deposit(?:ed)?|added)"
OUT_WORDS = r"(?:retire|retirer|retrait|preleve|withdr[ae]w(?:n)?|removed)"
AMOUNT = r"(\d[\d\s.,']*\d|\d)\s*([km]?)\s*(?:\$|dollars?|money|pieces?|coins?)?"
PSEUDO = r"([a-z0-9_]{3,16})"

# « Pseudo a déposé 1000$ » / « Pseudo vient de déposer 1000$ » / « Pseudo : dépôt de 1000$ »
RE_THIRD = re.compile(PSEUDO + r"\s*:?\s*(?:a|vient de|has|just)?\s*(?:" + IN_WORDS + r"|(" + OUT_WORDS + r"))"
                      r"\s*(?:de|d'|of)?\s*" + AMOUNT)
# « Vous avez déposé 1000$ » / « You deposited 1000$ »
RE_SELF = re.compile(r"(?:vous avez|tu as|you have|you)\s*(?:" + IN_WORDS + r"|(" + OUT_WORDS + r"))"
                     r"\s*(?:de|d'|of)?\s*" + AMOUNT)
NOT_PSEUDO = {"vous", "tu", "you", "faction", "banque", "bank", "argent", "joueur", "le", "la", "les", "un", "une",
              "a", "de", "du", "f", "info", "money"}


def parse_amount(num: str, suffix: str = "") -> Optional[float]:
    t = num.replace(" ", "").replace("'", "").replace(" ", "")
    if "," in t and "." in t:
        t = t.replace(",", "") if t.rfind(".") > t.rfind(",") else t.replace(".", "").replace(",", ".")
    elif "," in t:
        t = t.replace(",", ".") if len(t.split(",")[-1]) <= 2 else t.replace(",", "")
    elif t.count(".") > 1 or (t.count(".") == 1 and len(t.split(".")[-1]) == 3 and not suffix):
        t = t.replace(".", "")
    try:
        v = float(t)
    except ValueError:
        return None
    v *= {"k": 1_000, "m": 1_000_000}.get(suffix, 1)
    return round(v, 2) if v > 0 else None


@dataclass
class GameMove:
    kind: str     # "entree" | "sortie"
    member: str
    amount: float
    line: str


def parse_line(line: str, me: str = "") -> Optional[GameMove]:
    raw = line.strip()
    low = _plain(raw)
    m = RE_SELF.search(low)
    if m:
        amount = parse_amount(m.group(2), m.group(3))
        if amount:
            return GameMove("sortie" if m.group(1) else "entree", me, amount, raw)
    for m in RE_THIRD.finditer(low):
        who = m.group(1)
        if who in NOT_PSEUDO:
            continue
        amount = parse_amount(m.group(3), m.group(4))
        if not amount:
            continue
        # garde la casse d'origine du pseudo
        i = low.find(who)
        name = raw[i:i + len(who)] if i >= 0 and len(raw) == len(low) else who
        return GameMove("sortie" if m.group(2) else "entree", name, amount, raw)
    return None


def parse_text(text: str, me: str = "") -> list[GameMove]:
    out = []
    for line in text.splitlines():
        mv = parse_line(line, me)
        if mv:
            out.append(mv)
    return out


class Deduper:
    """Une ligne de chat reste affichée plusieurs secondes et est relue à chaque capture : on ne la
    compte qu'une fois. Une ligne identique n'est recomptée qu'après `hold` secondes sans la voir."""

    def __init__(self, hold: float = 90.0):
        self.hold = hold
        self.seen: dict[tuple, float] = {}

    def new(self, moves: list[GameMove], now: Optional[float] = None) -> list[GameMove]:
        now = time.time() if now is None else now
        fresh = []
        counts: dict[tuple, int] = {}
        for mv in moves:
            key = (mv.kind, mv.member.lower(), mv.amount)
            counts[key] = counts.get(key, 0) + 1
            k2 = key + (counts[key],)   # deux lignes identiques visibles en même temps = 2 mouvements
            last = self.seen.get(k2)
            if last is None or now - last > self.hold:
                fresh.append(mv)
            self.seen[k2] = now
        for k in [k for k, t in self.seen.items() if now - t > self.hold * 2]:
            del self.seen[k]
        return fresh
