"""Mises à jour automatiques depuis les « Releases » GitHub.

Au lancement, l'app demande à GitHub la dernière version publiée. Si elle est plus récente,
elle télécharge le zip Windows, puis un petit script remplace les fichiers de l'app
(sans toucher à `donnees\\` ni à `config.json`) et relance l'app.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from .version import UPDATE_REPO, VERSION

ASSET_NAME = "PaladiumOutils-windows.zip"
EXE_NAME = "PaladiumOutils.exe"


def parse_version(v: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", v or "")
    return tuple(int(n) for n in nums[:3]) or (0,)


def is_newer(remote: str, local: str = VERSION) -> bool:
    return parse_version(remote) > parse_version(local)


def _get(url: str, timeout: float = 10):
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json",
                                               "User-Agent": "PaladiumOutils-updater"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def check(repo: str = "") -> dict | None:
    """Renvoie {"version", "url", "notes"} si une version plus récente existe, sinon None."""
    repo = (repo or UPDATE_REPO).strip()
    if not repo or not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        return None
    data = json.loads(_get(f"https://api.github.com/repos/{repo}/releases/latest"))
    tag = data.get("tag_name", "")
    if not is_newer(tag):
        return None
    for a in data.get("assets", []):
        if a.get("name") == ASSET_NAME:
            return {"version": tag.lstrip("v"), "url": a["browser_download_url"], "notes": data.get("body") or ""}
    return None


def can_self_update() -> bool:
    return sys.platform == "win32" and getattr(sys, "frozen", False)


def download_and_install(info: dict, progress=None) -> None:
    """Télécharge, prépare le remplacement et lance le script ; l'app doit se fermer juste après."""
    app_dir = Path(sys.executable).resolve().parent
    tmp = Path(tempfile.mkdtemp(prefix="paladium-maj-"))
    zpath = tmp / ASSET_NAME
    req = urllib.request.Request(info["url"], headers={"User-Agent": "PaladiumOutils-updater"})
    with urllib.request.urlopen(req, timeout=60) as r, open(zpath, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = r.read(256 * 1024)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if progress and total:
                progress(done / total)
    new = tmp / "nouveau"
    with zipfile.ZipFile(zpath) as z:
        for m in z.namelist():           # protection contre les chemins « ../ »
            if m.startswith("/") or ".." in Path(m).parts:
                raise RuntimeError("Archive de mise à jour invalide")
        z.extractall(new)
    exes = list(new.rglob(EXE_NAME))
    if not exes:
        raise RuntimeError("Archive de mise à jour invalide (pas de PaladiumOutils.exe)")
    src = exes[0].parent
    bat = tmp / "maj.bat"
    bat.write_text(f"""@echo off
chcp 65001 >nul
title Mise a jour de Paladium Outils
echo Mise a jour en cours, ne ferme pas cette fenetre...
:attente
tasklist /FI "PID eq {os.getpid()}" 2>nul | find "{os.getpid()}" >nul
if not errorlevel 1 (
  timeout /t 1 /nobreak >nul
  goto attente
)
robocopy "{src}" "{app_dir}" /E /XD donnees /XF config.json /R:5 /W:1 /NFL /NDL /NJH /NJS /NP >nul
start "" "{app_dir / EXE_NAME}"
""", encoding="utf-8")
    flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
    subprocess.Popen(["cmd", "/c", str(bat)], creationflags=flags, close_fds=True)
