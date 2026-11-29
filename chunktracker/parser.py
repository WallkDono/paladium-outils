"""Lecture des coordonnées dans le texte renvoyé par l'OCR.

Formats reconnus :
  * F3 Minecraft 1.7.10 :  "x: -1234.56789 (-1235) // c: -78 (13)"  /  "z: 456.7 (456) // c: 28 (8)"
  * F3 récent :            "XYZ: -1234.567 / 64.000 / 456.789"  ou  "Block: -1235 64 456"
  * Modules de coordonnées : "X: -1234 Y: 64 Z: 456", "X -1234 | Y 64 | Z 456", "XYZ -1234 64 456"
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Optional

NUM = r"(-?\d+(?:\.\d+)?)"


@dataclass(frozen=True)
class Position:
    x: float
    z: float
    y: Optional[float] = None
    chunk_x: Optional[int] = None  # chunk lu directement (F3 1.7.10 "c:"), sinon calculé
    chunk_z: Optional[int] = None

    @property
    def block_x(self) -> int:
        return math.floor(self.x)

    @property
    def block_z(self) -> int:
        return math.floor(self.z)

    @property
    def chunk(self) -> tuple[int, int]:
        cx = self.chunk_x if self.chunk_x is not None else self.block_x >> 4
        cz = self.chunk_z if self.chunk_z is not None else self.block_z >> 4
        return cx, cz


# Confusions OCR fréquentes avec la police pixel de Minecraft
_CHAR_FIXES = {
    "—": "-", "–": "-", "~": "-", "_": "-", "−": "-",
    ",": ".", ";": ":", "|": " ",
    "O": "0", "o": "0", "Q": "0", "D": "0",
    "I": "1", "l": "1", "!": "1", "i": "1",
    "S": "5", "s": "5", "B": "8", "G": "6", "g": "9",
}


def _fix_number(token: str) -> str:
    return "".join(_CHAR_FIXES.get(ch, ch) for ch in token)


def normalize(text: str) -> str:
    """Normalise le texte OCR sans casser les lettres x / y / z / c."""
    t = text.replace("\r", "\n")
    for a, b in (("—", "-"), ("–", "-"), ("−", "-"), ("~", "-"), (";", ":"), (",", ".")):
        t = t.replace(a, b)
    # corrige les lettres prises pour des chiffres À L'INTÉRIEUR des nombres (ex: "12O4" -> "1204")
    t = re.sub(r"(?<=[\d\-.])[OoQDIl!SB](?=[\d.])|(?<=\d)[OoQDIl!SB]\b",
               lambda m: _fix_number(m.group(0)), t)
    t = re.sub(r"-\s+(?=\d)", "-", t)          # "- 123" -> "-123"
    t = re.sub(r"(?<=\d)\s*\.\s*(?=\d)", ".", t)  # "12 . 5" -> "12.5"
    return t


def _f(v: str) -> float:
    return float(v)


def parse_position(text: str) -> Optional[Position]:
    """Renvoie la position trouvée dans le texte OCR, ou None."""
    if not text:
        return None
    t = normalize(text)

    # 1) F3 1.7.10 : lignes séparées "x: ... (bloc) // c: chunk (local)"
    rx = re.search(r"(?im)^\s*x\s*:\s*" + NUM + r"(?:\s*\(\s*" + NUM + r"\s*\))?(?:\s*/+\s*c\s*:\s*(-?\d+))?", t)
    rz = re.search(r"(?im)^\s*z\s*:\s*" + NUM + r"(?:\s*\(\s*" + NUM + r"\s*\))?(?:\s*/+\s*c\s*:\s*(-?\d+))?", t)
    if rx and rz:
        x = _f(rx.group(2)) if rx.group(2) else _f(rx.group(1))
        z = _f(rz.group(2)) if rz.group(2) else _f(rz.group(1))
        ry = re.search(r"(?im)^\s*y\s*:\s*" + NUM, t)
        cx = int(rx.group(3)) if rx.group(3) else None
        cz = int(rz.group(3)) if rz.group(3) else None
        pos = Position(x=x, z=z, y=_f(ry.group(1)) if ry else None, chunk_x=cx, chunk_z=cz)
        return _sanity(pos)

    # 2) F3 récent : "XYZ: a / b / c"
    m = re.search(r"(?i)xyz\s*:?\s*" + NUM + r"\s*/?\s*" + NUM + r"\s*/?\s*" + NUM, t)
    if m:
        return _sanity(Position(x=_f(m.group(1)), y=_f(m.group(2)), z=_f(m.group(3))))

    # 3) "Block: x y z"
    m = re.search(r"(?i)block\s*:?\s*" + NUM + r"\s+" + NUM + r"\s+" + NUM, t)
    if m:
        return _sanity(Position(x=_f(m.group(1)), y=_f(m.group(2)), z=_f(m.group(3))))

    # 4) Modules type "X: 123 Y: 64 Z: -45" (sur une ou plusieurs lignes)
    mx = re.search(r"(?i)(?<![a-z])x\s*[:=]?\s*" + NUM, t)
    mz = re.search(r"(?i)(?<![a-z])z\s*[:=]?\s*" + NUM, t)
    if mx and mz:
        my = re.search(r"(?i)(?<![a-z])y\s*[:=]?\s*" + NUM, t)
        return _sanity(Position(x=_f(mx.group(1)), z=_f(mz.group(1)),
                                y=_f(my.group(1)) if my else None))
    return None


WORLD_LIMIT = 30_000_000


def _sanity(pos: Position) -> Optional[Position]:
    if abs(pos.x) > WORLD_LIMIT or abs(pos.z) > WORLD_LIMIT:
        return None
    cx, cz = pos.chunk
    # si le chunk lu sur F3 contredit le bloc lu, on fait confiance au bloc
    if pos.chunk_x is not None and pos.chunk_x != (pos.block_x >> 4):
        pos = Position(pos.x, pos.z, pos.y, None, pos.chunk_z)
    if pos.chunk_z is not None and pos.chunk_z != (pos.block_z >> 4):
        pos = Position(pos.x, pos.z, pos.y, pos.chunk_x, None)
    return pos
