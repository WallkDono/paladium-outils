"""Sauvegardes automatiques des données (une par jour, 30 jours gardés) et restauration.

Les sauvegardes sont des .zip dans donnees/sauvegardes/<nom du dossier de données>/AAAA-MM-JJ.zip :
tous les fichiers .json de l'équipe (les miens et ceux des coéquipiers), tels qu'ils étaient ce jour-là.
"""
from __future__ import annotations

import datetime as dt
import shutil
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path

KEEP_DAYS = 30
SKIP = {".synchro.json", ".roles.json"}


@dataclass
class Backup:
    path: Path
    day: str
    files: int
    size: int

    @property
    def label(self) -> str:
        d = self.path.stem
        try:
            nice = dt.datetime.strptime(d[:10], "%Y-%m-%d").strftime("%d/%m/%Y")
        except ValueError:
            nice = d
        if len(d) >= 16 and d[10] == "_":
            nice += " à " + d[11:16]
        if "avant-restauration" in d:
            nice += " (juste avant une restauration)"
        return nice


def backup_dir(local_dir: Path, data_dir: Path) -> Path:
    return Path(local_dir) / "sauvegardes" / (Path(data_dir).name or "donnees")


def _json_files(data_dir: Path):
    data_dir = Path(data_dir)
    for f in sorted(data_dir.rglob("*.json")):
        rel = f.relative_to(data_dir)
        if f.name in SKIP or ".corrompu-" in f.name or (rel.parts and rel.parts[0] in ("sauvegardes", "equipes")):
            continue
        yield f, rel.as_posix()


def make_backup(data_dir: Path, dest: Path, name: str | None = None) -> Path | None:
    files = list(_json_files(data_dir))
    if not files:
        return None
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / f"{name or dt.date.today().isoformat()}.zip"
    tmp = target.with_suffix(".tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for f, rel in files:
            try:
                z.write(f, rel)
            except OSError:
                pass
    tmp.replace(target)
    return target


def daily_backup(data_dir: Path, dest: Path, keep_days: int = KEEP_DAYS) -> Path | None:
    """Fait la sauvegarde du jour si elle n'existe pas encore, et efface les trop vieilles."""
    today = Path(dest) / f"{dt.date.today().isoformat()}.zip"
    made = None if today.exists() else make_backup(data_dir, dest)
    limit = time.time() - keep_days * 86400
    for z in Path(dest).glob("*.zip") if Path(dest).exists() else []:
        try:
            if z.stat().st_mtime < limit:
                z.unlink()
        except OSError:
            pass
    return made


def list_backups(dest: Path) -> list[Backup]:
    out = []
    for z in sorted(Path(dest).glob("*.zip"), reverse=True) if Path(dest).exists() else []:
        try:
            with zipfile.ZipFile(z) as f:
                n = len(f.namelist())
            out.append(Backup(z, z.stem[:10], n, z.stat().st_size))
        except (OSError, zipfile.BadZipFile):
            continue
    return out


def restore(backup: Path, data_dir: Path, player_file: str, dest: Path) -> int:
    """Remet les données de la sauvegarde.

    * mes fichiers (<pseudo>.json) : remplacés par ceux de la sauvegarde ; la synchro en ligne les renvoie
      donc à toute l'équipe (c'est ce qui annule, par exemple, une remise à zéro faite par erreur) ;
    * ceux des coéquipiers : remis seulement s'ils ont disparu de ce PC (ce sont leurs données, la synchro
      les garde à jour).
    Une sauvegarde de l'état actuel est faite juste avant. Renvoie le nombre de fichiers remis."""
    data_dir = Path(data_dir)
    make_backup(data_dir, dest, time.strftime("%Y-%m-%d_%Hh%M") + "_avant-restauration")
    n = 0
    with zipfile.ZipFile(backup) as z:
        for rel in z.namelist():
            parts = Path(rel).parts
            if not rel.endswith(".json") or rel.startswith("/") or ".." in parts:
                continue
            target = data_dir.joinpath(*parts)
            mine = target.name == player_file
            if not mine and target.exists():
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_suffix(".restaure")
            with z.open(rel) as src, open(tmp, "wb") as out:
                shutil.copyfileobj(src, out)
            tmp.replace(target)
            n += 1
    return n
