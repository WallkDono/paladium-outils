"""Couleurs et petits widgets communs à tous les modules."""
from __future__ import annotations

import tkinter as tk

BG = "#16181d"
PANEL = "#1f232b"
PANEL_HI = "#2a2f3a"
FG = "#e8e8ea"
MUTED = "#9aa0ab"
ACCENT = "#f5b301"      # jaune « Paladium »
GOOD = "#3fbf6f"
BAD = "#ff5a5a"
FONT = ("Segoe UI", 10)
FONT_B = ("Segoe UI", 10, "bold")
FONT_T = ("Segoe UI", 16, "bold")
FONT_S = ("Segoe UI", 9)
MONO = ("Consolas", 9)


def style_window(w: tk.Misc, title: str | None = None, main: bool = False) -> None:
    """`main=True` pour la fenêtre principale d'un module. Toutes les autres fenêtres (réglages,
    historique…) restent rattachées à leur fenêtre parente : pas d'entrée en plus dans la barre des
    tâches, elles restent devant et se ferment avec elle."""
    w.configure(bg=BG)
    if title and hasattr(w, "title"):
        w.title(title)
    if not main and isinstance(w, tk.Toplevel) and w.master is not None:
        try:
            w.transient(w.master.winfo_toplevel())
        except tk.TclError:
            pass


def button(parent, text, command, primary=False, width=None, **kw) -> tk.Button:
    b = tk.Button(parent, text=text, command=command, relief="flat", bd=0, cursor="hand2",
                  bg=ACCENT if primary else PANEL_HI, fg="#111" if primary else FG,
                  activebackground="#ffd24d" if primary else "#384052",
                  activeforeground="#111" if primary else FG,
                  font=FONT_B if primary else FONT, padx=12, pady=6, **kw)
    if width:
        b.configure(width=width)
    return b


def label(parent, text="", muted=False, font=None, **kw) -> tk.Label:
    bg = kw.pop("bg", parent.cget("bg"))
    fg = kw.pop("fg", MUTED if muted else FG)
    return tk.Label(parent, text=text, bg=bg, fg=fg, font=font or FONT, **kw)


def panel(parent, **kw) -> tk.Frame:
    return tk.Frame(parent, bg=PANEL, padx=kw.pop("padx", 12), pady=kw.pop("pady", 10), **kw)


def entry(parent, var, width=18) -> tk.Entry:
    return tk.Entry(parent, textvariable=var, width=width, bg=PANEL_HI, fg=FG, insertbackground=FG,
                    relief="flat", font=FONT)
