"""Réglages de l'application, stockés dans config.json à côté de l'exécutable."""
from __future__ import annotations

import json
import sys
from pathlib import Path


def app_dir() -> Path:
    """Dossier de l'app (à côté du .exe une fois packagé, sinon racine du projet)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def default_player() -> str:
    import getpass
    try:
        return getpass.getuser()
    except Exception:
        return "joueur"


DEFAULTS = {
    "auto_update": True,            # vérifie les nouvelles versions au lancement
    "update_repo": "",              # vide = dépôt prévu dans version.py
    "player": "",                   # pseudo (vide = nom de session Windows) : nom du fichier de données
    "shared_dir": "",               # dossier partagé avec l'équipe (Google Drive, OneDrive…) ; vide = local
    "sync": {                       # synchro en ligne (Supabase), prioritaire sur le dossier partagé
        "enabled": False,
        "url": "",                  # https://xxxx.supabase.co
        "key": "",                  # clé « anon public » / « publishable »
        "team": "",                 # code d'équipe, le même pour tous les joueurs
        "email": "",                # compte du joueur (Supabase Auth) ; vide = sans compte
        "session": "",              # jeton de renouvellement (jamais le mot de passe)
    },
    "game_only": True,              # l'app ne capture / n'affiche / ne réagit que si Paladium est au premier plan
    "game_title": "Paladium - ",    # début du titre de la fenêtre du jeu (« Paladium - <pseudo> »), pas le launcher
    "server": "Paladium",
    "world": "Faction",
    # zone de l'écran où lire les coordonnées : None = moitié gauche/haut de l'écran principal
    "region": None,                 # {"left":..,"top":..,"width":..,"height":..}
    "interval_ms": 700,             # fréquence de lecture
    "confirm_reads": 2,             # nb de lectures identiques avant d'enregistrer un chunk
    "visit_radius": 0,              # 0 = seulement le chunk où tu marches ; 1 = + les 8 autour, etc.
    "ocr_engine": "auto",           # auto | tesseract | windows
    "tesseract_path": "",           # vide = détection auto
    "text_filter": "auto",          # auto | ombre | blanc | aucun
    "overlay": {
        "visible": True,
        "corner": "haut-droite",    # haut-gauche | haut-droite | bas-gauche | bas-droite
        "margin_x": 20,
        "margin_y": 60,
        "size": 260,                # taille en pixels
        "cells": 21,                # nb de chunks affichés par côté (impair)
        "opacity": 0.80,
        "show_coords": True,
    },
    "inventory": {
        "zones": {},                # nom -> {"left","top","width","height"} (cases du coffre/inventaire)
        "zone": "Coffre",
        "hotkey": "Ctrl+F6",        # scanner sans quitter le jeu
        "delay_s": 3,
        "shop_hotkey": "Ctrl+F7",   # active / coupe la lecture des prix dans le shop
        "shop_price": "vente",      # vente | achat : quel prix garder
        "shop_mode": "clic",        # clic (lit l'écran après un clic sur un item) | souris (infobulle) | zone
        "shop_zone": None,
        "shop_add_new": True,       # ajouter les items qui ne sont pas encore dans la liste
    },
    "treasury": {
        "zone": None,               # zone du chat / de la banque de faction à lire
        "auto": False,              # lecture en jeu activée
    },
    "hotkeys": {                    # touches globales (n'utilise pas de hook clavier)
        "mark_cycle": "F6",         # base trouvée -> à revoir -> rien ici -> (aucune)
        "toggle_overlay": "F7",
        "pause": "F9",
        "zoom": "F10",
    },
}


def _merge(base: dict, extra: dict) -> dict:
    out = dict(base)
    for k, v in extra.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


class Config:
    def __init__(self, path: Path | None = None):
        self.path = path or app_dir() / "config.json"
        self.data = json.loads(json.dumps(DEFAULTS))
        if self.path.exists():
            try:
                self.data = _merge(self.data, json.loads(self.path.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                pass

    def __getitem__(self, k):
        return self.data[k]

    def __setitem__(self, k, v):
        self.data[k] = v

    def get(self, k, default=None):
        return self.data.get(k, default)

    def save(self) -> None:
        try:
            self.path.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass

    @property
    def player(self) -> str:
        return (self.data.get("player") or "").strip() or default_player()

    @property
    def local_dir(self) -> Path:
        return app_dir() / "donnees"

    @property
    def sync_ok(self) -> bool:
        sy = self.data.get("sync") or {}
        return bool(sy.get("enabled") and sy.get("url") and sy.get("key") and (sy.get("team") or "").strip())

    @property
    def data_dir(self) -> Path:
        """Synchro en ligne > dossier partagé > dossier local."""
        if self.sync_ok:
            from .storage import safe_name
            return self.local_dir / "equipes" / safe_name(self.data["sync"]["team"])
        shared = (self.data.get("shared_dir") or "").strip()
        if shared and Path(shared).is_dir():
            return Path(shared) / "PaladiumOutils"
        return self.local_dir

    @property
    def shared_ok(self) -> bool:
        shared = (self.data.get("shared_dir") or "").strip()
        return bool(shared) and Path(shared).is_dir()
