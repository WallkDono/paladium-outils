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
    r"([A-Za-z0-9_]{3,16}(?: [A-Za-z0-9_]{1,6})?)\s*[\[(|]\s*([^\]\)|]{1,20}?)\s*[\])|]\s*"  # pseudo [grade]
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
    person = person.replace(" ", "_")      # « vadami tv » : le _ lu comme une espace
    if len(person) > 16:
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


def plan_merge(known: list[tuple], seen: list[BankRow]) -> Optional[list[tuple[int, BankRow]]]:
    """Où placer les lignes vues qui manquent dans l'historique connu.

    Les deux listes vont de la plus récente à la plus ancienne. Renvoie [(index, ligne)] : la ligne
    va juste avant known[index] (index == len(known) : tout en bas), dans l'ordre de l'écran ;
    [] si rien de nouveau ; None si les lignes vues ne se raccordent pas (aucun repère sûr).

    Tolère les lignes sautées par l'OCR d'un côté comme de l'autre, et un recouvrement d'une seule
    ligne entre deux écrans quand la molette fait défiler presque une page entière."""
    if not seen:
        return []
    if not known:
        return [(0, r) for r in seen]
    names = {k[0] for k in known}

    def norm_seen(r: BankRow) -> tuple:
        name = r.person.lower()
        if name not in names:
            hits = [n for n in names if similar_name(n, name)]
            if len(hits) == 1:
                name = hits[0]
        return (name, r.day, round(r.amount, 2))

    kk = [(k[0], k[1], round(k[2], 2)) for k in known]
    sk = [norm_seen(r) for r in seen]
    blocks = [b for b in SequenceMatcher(None, kk, sk, autojunk=False).get_matching_blocks() if b.size]
    pairs = [(b.a + n, b.b + n) for b in blocks for n in range(b.size)]
    good = len(pairs) >= 2 and abs((pairs[-1][0] - pairs[0][0]) - (pairs[-1][1] - pairs[0][1])) <= 3
    if not good:
        # recouvrement d'une seule ligne, au bord : la molette a fait défiler presque une page
        if kk[-1] == sk[0]:
            return [(len(kk), r) for r in seen[1:]]
        if sk[-1] == kk[0]:
            return [(0, r) for r in seen[:-1]]
        return None
    (fa, fb), (la, lb) = pairs[0], pairs[-1]
    plan: list[tuple[int, BankRow]] = []
    # au-dessus du premier repère : seules les lignes en plus de celles déjà connues sont nouvelles
    extra_top = fb - fa
    if extra_top > 0:
        plan += [(0, seen[j]) for j in range(extra_top)]
    # entre deux repères : lignes que l'historique connu avait sautées
    for (pa, pb), (na, nb) in zip(pairs, pairs[1:]):
        if nb - pb > 1 and na - pa == 1:
            plan += [(na, seen[j]) for j in range(pb + 1, nb)]
    # sous le dernier repère : lignes plus anciennes que tout ce qui est connu
    known_after = len(kk) - la - 1
    seen_after = len(sk) - lb - 1
    if seen_after > known_after:
        plan += [(len(kk), seen[j]) for j in range(lb + 1 + known_after, len(sk))]
    return plan


def apply_plan(session: list[BankRow], plan: list[tuple[int, BankRow]]) -> list[BankRow]:
    out: list[BankRow] = []
    by_index: dict[int, list[BankRow]] = {}
    for idx, r in plan:
        by_index.setdefault(idx, []).append(r)
    for i in range(len(session) + 1):
        out += by_index.get(i, [])
        if i < len(session):
            out.append(session[i])
    return out


def stitch(session: list[BankRow], seen: list[BankRow]) -> list[BankRow]:
    """Recolle les écrans successifs pendant que le joueur fait défiler la liste (banque ouverte) :
    renvoie la liste complète vue depuis l'ouverture, de la plus récente à la plus ancienne."""
    if not session:
        return list(seen)
    plan = plan_merge([r.key for r in session], seen)
    if plan is None:
        return list(seen)          # saut dans la liste : on recommence à partir de cet écran
    return apply_plan(session, plan)


@dataclass
class Candidate:
    row: BankRow
    doubt: str = ""          # raison du doute (vide = ligne nouvelle sûre)


def find_known_start(known: list[tuple], session: list[BankRow]) -> Optional[int]:
    """Position, dans la liste lue (plus récente en haut), de la dernière donnée déjà enregistrée
    (known[0]), confirmée par la ligne suivante. Tolère une ligne sautée par l'OCR d'un côté ou de
    l'autre. None tant qu'elle n'est pas (encore) visible."""
    if not known:
        return None
    k = known
    for p, r in enumerate(session):
        nxt = session[p + 1].key if p + 1 < len(session) else None
        if same_row(r.key, k[0]):
            if len(k) == 1:
                return p
            if nxt is not None and (same_row(nxt, k[1]) or (len(k) > 2 and same_row(nxt, k[2]))):
                return p
        # known[0] sauté par l'OCR : la 1re ligne vue est known[1], suivie de known[2]
        if len(k) > 2 and same_row(r.key, k[1]) and nxt is not None and same_row(nxt, k[2]):
            if p == 0 or not same_row(session[p - 1].key, k[0]):
                return p
    return None


def candidates(known: list[tuple], session: list[BankRow]) -> tuple[list[Candidate], bool]:
    """Lignes à ajouter (dans l'ordre de l'écran, plus récente en premier) et si on a atteint les
    données déjà enregistrées (= on peut arrêter de défiler)."""
    stop = find_known_start(known, session)
    new = session if stop is None else session[:stop]
    out = []
    for i, r in enumerate(new):
        doubt = ""
        if any(same_row(r.key, k) for k in known):
            doubt = "identique à une ligne déjà enregistrée ce jour-là"
        elif any(same_row(r.key, o.key) for o in new[:i]):
            doubt = "identique à une ligne juste au-dessus"
        out.append(Candidate(r, doubt))
    return out, stop is not None
