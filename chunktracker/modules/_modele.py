"""MODÈLE de module : copie ce fichier pour créer une nouvelle fonctionnalité,
puis ajoute-le dans modules/__init__.py (liste MODULES)."""
import tkinter as tk

from .. import theme

ID = "mon_module"
NAME = "Mon module"
DESCRIPTION = "Ce que fait le module, en une phrase."
ICON = "★"
READY = True


def open(app):  # noqa: A001
    """`app` donne accès à app.root (fenêtre du menu) et app.config (réglages partagés)."""
    win = tk.Toplevel(app.root)
    theme.style_window(win, NAME, main=True)
    theme.label(win, "Bonjour !", font=theme.FONT_T).pack(padx=30, pady=30)
    return win
