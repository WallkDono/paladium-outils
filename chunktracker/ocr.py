"""Capture d'une zone de l'écran + nettoyage de l'image + OCR.

Rien n'est lu dans la mémoire du jeu : on fait une capture d'écran, exactement
comme un logiciel d'enregistrement vidéo.
"""
from __future__ import annotations

import asyncio
import os
import shutil
from pathlib import Path
from typing import Optional

import numpy as np


def _mss_new():
    import mss
    return getattr(mss, "MSS", mss.mss)()

from PIL import Image

# ------------------------------------------------------------------ capture


def default_region() -> dict:
    """Quart haut-gauche de l'écran principal (là où s'affiche le F3)."""
    with _mss_new() as sct:
        mon = sct.monitors[1]
    return {"left": mon["left"], "top": mon["top"],
            "width": max(200, mon["width"] // 2), "height": max(150, int(mon["height"] * 0.4))}


class Grabber:
    """Un objet mss par thread (mss n'est pas thread-safe)."""

    def __init__(self):
        self.sct = _mss_new()

    def grab(self, region: dict) -> Image.Image:
        shot = self.sct.grab(region)
        return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")

    def close(self):
        try:
            self.sct.close()
        except Exception:
            pass


# ------------------------------------------------------------------ nettoyage

def _shift(a: np.ndarray, dy: int, dx: int) -> np.ndarray:
    """out[y, x] = a[y+dy, x+dx] (zéro en dehors)."""
    out = np.zeros_like(a)
    h, w = a.shape[:2]
    ys, yd = (slice(dy, h), slice(0, h - dy)) if dy >= 0 else (slice(0, h + dy), slice(-dy, h))
    xs, xd = (slice(dx, w), slice(0, w - dx)) if dx >= 0 else (slice(0, w + dx), slice(-dx, w))
    out[yd, xd] = a[ys, xs]
    return out


def _dilate(mask: np.ndarray, r: int) -> np.ndarray:
    out = mask.copy()
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            if dy or dx:
                out |= _shift(mask, dy, dx)
    return out


def shadow_seeds(a: np.ndarray) -> tuple[np.ndarray, int]:
    """Pixels de texte Minecraft : leur ombre, décalée de s pixels en bas à droite,
    a exactement la couleur du texte divisée par 4. Marche pour toutes les couleurs."""
    ai = a.astype(np.int16)
    bright = ai.max(axis=2) > 110
    best, best_n, best_s = np.zeros(a.shape[:2], bool), 0, 2
    for s in (1, 2, 3, 4):
        q = _shift(ai, s, s)
        seed = bright & (np.abs(q - ai // 4).max(axis=2) <= 7)
        # le pixel ombré ne doit pas lui-même ressembler au texte (sinon c'est un aplat)
        seed &= q.max(axis=2) < 90
        n = int(seed.sum())
        if n > best_n:
            best, best_n, best_s = seed, n, s
    return best, best_s


def preprocess(img: Image.Image, mode: str = "ombre") -> tuple[Image.Image, int]:
    """Isole le texte du jeu. Renvoie (image noir sur blanc agrandie, échelle GUI estimée).

    mode « ombre » : on repère le texte grâce à son ombre (couleur/4, décalée d'un pixel GUI),
    ce qui élimine la neige, le ciel, le quartz… ; mode « blanc » : simple seuil sur le blanc ;
    mode « aucun » : niveaux de gris bruts.
    """
    a = np.asarray(img.convert("RGB"))
    scale = 2
    if mode == "aucun":
        mask = np.asarray(img.convert("L")) > 150
    elif mode == "sombre":
        # texte foncé sur fond clair (menus du jeu : texte gris foncé sur fond gris clair)
        mask = np.asarray(img.convert("L")) < 100
    elif mode == "blanc":
        ai = a.astype(np.int16)
        mn, mx = ai.min(axis=2), ai.max(axis=2)
        mask = (mn > 170) & ((mx - mn) < 45)
    else:
        seed, scale = shadow_seeds(a)
        if seed.sum() < 10:
            mask = seed
        else:
            # couleurs dominantes du texte (quantifiées), puis tous les pixels de ces couleurs
            # proches d'un pixel « graine »
            q = (a[seed] // 8).astype(np.int32)
            codes = q[:, 0] * 1024 + q[:, 1] * 32 + q[:, 2]
            vals, counts = np.unique(codes, return_counts=True)
            keep = vals[counts >= max(3, 0.03 * len(codes))]
            allq = (a // 8).astype(np.int32)
            allc = allq[..., 0] * 1024 + allq[..., 1] * 32 + allq[..., 2]
            same_color = np.isin(allc, keep)
            mask = same_color & _dilate(seed, 2 * scale)
    out = np.where(mask, 0, 255).astype(np.uint8)
    pil = Image.fromarray(out, "L")
    # vise ~32 px de hauteur de caractère (police MC = 8 pixels GUI)
    factor = max(1, round(4 / max(1, scale)))
    if factor > 1:
        pil = pil.resize((pil.width * factor, pil.height * factor), Image.NEAREST)
    padded = Image.new("L", (pil.width + 40, pil.height + 40), 255)
    padded.paste(pil, (20, 20))
    return padded, scale


# ------------------------------------------------------------------ moteurs OCR

TESS_WHITELIST = "0123456789-.:/()xyzXYZcCbBlokBhunf "


def find_tesseract(custom: str = "") -> Optional[str]:
    from .config import app_dir
    cands = [custom] if custom else []
    cands += [
        str(app_dir() / "Tesseract-OCR" / "tesseract.exe"),   # copie fournie avec le .exe
        shutil.which("tesseract") or "",
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe"),
        os.path.expandvars(r"%LOCALAPPDATA%\Tesseract-OCR\tesseract.exe"),
    ]
    for c in cands:
        if c and Path(c).is_file():
            return c
    return None


class TesseractEngine:
    name = "Tesseract"

    def __init__(self, path: str):
        import pytesseract
        # Tesseract lance plusieurs threads par défaut : ça ralentit énormément quand on lit
        # plusieurs fois par seconde. Un seul thread = bien plus rapide ici.
        os.environ.setdefault("OMP_THREAD_LIMIT", "1")
        pytesseract.pytesseract.tesseract_cmd = path
        self.pt = pytesseract
        self.cfg = f"--psm 6 -c tessedit_char_whitelist={TESS_WHITELIST.replace(' ', '')} -c preserve_interword_spaces=1"

    def read(self, img: Image.Image) -> str:
        return self.pt.image_to_string(img, lang="eng", config=self.cfg, timeout=8)

    def read_text(self, img: Image.Image) -> str:
        """Texte libre (noms d'items, prix) : français si la langue est installée."""
        if not hasattr(self, "_lang"):
            try:
                langs = set(self.pt.get_languages(config=""))
            except Exception:
                langs = {"eng"}
            self._lang = "fra+eng" if "fra" in langs else "eng"
        return self.pt.image_to_string(img, lang=self._lang, config="--psm 6", timeout=8)

    def read_digits(self, img: Image.Image, psm: int = 7) -> str:
        return self.pt.image_to_string(img, lang="eng", timeout=8,
                                       config=f"--psm {psm} -c tessedit_char_whitelist=0123456789")

    def read_digits_modes(self):
        """Plusieurs façons de lire un petit nombre : on garde celle qui a le bon nb de chiffres."""
        return [lambda im, p=p: self.read_digits(im, p) for p in (7, 8, 10, 13)]


class WindowsEngine:
    """OCR intégré à Windows 10/11 (aucune installation en plus)."""
    name = "Windows OCR"

    def __init__(self):
        from winrt.windows.media.ocr import OcrEngine  # noqa: F401
        from winrt.windows.globalization import Language
        self.OcrEngine = OcrEngine
        eng = OcrEngine.try_create_from_language(Language("en-US"))
        if eng is None:
            eng = OcrEngine.try_create_from_user_profile_languages()
        if eng is None:
            raise RuntimeError("Aucune langue OCR installée dans Windows")
        self.engine = eng
        self.loop = asyncio.new_event_loop()

    def read(self, img: Image.Image) -> str:
        from winrt.windows.graphics.imaging import SoftwareBitmap, BitmapPixelFormat, BitmapAlphaMode
        from winrt.windows.storage.streams import DataWriter
        rgba = img.convert("RGBA")
        writer = DataWriter()
        writer.write_bytes(rgba.tobytes())
        bmp = SoftwareBitmap.create_copy_from_buffer(
            writer.detach_buffer(), BitmapPixelFormat.RGBA8, rgba.width, rgba.height, BitmapAlphaMode.STRAIGHT)

        async def run():
            return await self.engine.recognize_async(bmp)

        res = self.loop.run_until_complete(run())
        return "\n".join(line.text for line in res.lines)

    def read_digits(self, img: Image.Image) -> str:
        return self.read(img)

    def read_text(self, img: Image.Image) -> str:
        return self.read(img)


def make_engine(kind: str = "auto", tesseract_path: str = ""):
    """Renvoie (moteur, message d'erreur)."""
    errors = []
    if kind in ("auto", "tesseract"):
        p = find_tesseract(tesseract_path)
        if p:
            try:
                return TesseractEngine(p), ""
            except Exception as e:  # pragma: no cover
                errors.append(f"Tesseract : {e}")
        else:
            errors.append("Tesseract introuvable")
    if kind in ("auto", "windows"):
        try:
            return WindowsEngine(), ""
        except Exception as e:
            errors.append(f"OCR Windows : {e}")
    return None, " / ".join(errors)


def read_image(engine, img: Image.Image, filter_mode: str = "auto"):
    """OCR d'une capture. En mode auto, essaie le filtre « ombre » puis « blanc » si rien n'est trouvé.
    Renvoie (texte, image nettoyée, position ou None)."""
    from .parser import parse_position
    modes = ["ombre", "blanc"] if filter_mode == "auto" else [filter_mode]
    text, clean = "", img
    for m in modes:
        clean, _ = preprocess(img, m)
        text = engine.read(clean)
        pos = parse_position(text)
        if pos is not None:
            return text, clean, pos
    return text, clean, None
