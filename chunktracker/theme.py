"""Couleurs et petits widgets communs à tous les modules."""
from __future__ import annotations

import tkinter as tk

BG = "#101217"
PANEL = "#181b22"
PANEL_HI = "#232834"
HOVER = "#2d3341"
BORDER = "#2a2f3b"
FG = "#eceef2"
MUTED = "#8d95a3"
ACCENT = "#f5b301"      # jaune « Paladium »
ACCENT_HI = "#ffc933"
ACCENT_DIM = "#3a3218"  # fond jaune très sombre (sélection)
GOOD = "#36c97d"
BAD = "#ff6464"
BAD_BG = "#3a1f24"
FONT = ("Segoe UI", 10)
FONT_B = ("Segoe UI Semibold", 10)
FONT_T = ("Segoe UI Semibold", 17)
FONT_H = ("Segoe UI Semibold", 12)
FONT_S = ("Segoe UI", 9)
MONO = ("Consolas", 9)

_ttk_done = False


def setup(root: tk.Misc) -> None:
    """Style commun (tableaux, listes déroulantes, onglets, barres de défilement), une fois pour toute l'app."""
    global _ttk_done
    if _ttk_done:
        return
    _ttk_done = True
    from tkinter import ttk
    st = ttk.Style(root)
    try:
        st.theme_use("clam")
    except tk.TclError:
        pass
    st.configure(".", background=BG, foreground=FG, font=FONT, bordercolor=BORDER, focuscolor=ACCENT)
    st.configure("Treeview", background=PANEL, fieldbackground=PANEL, foreground=FG, rowheight=28,
                 borderwidth=0, relief="flat", font=FONT)
    st.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])     # sans bordure blanche
    st.configure("Treeview.Heading", background=PANEL_HI, foreground=MUTED, font=FONT_B, relief="flat",
                 borderwidth=0, padding=(8, 6))
    st.map("Treeview.Heading", background=[("active", HOVER)], foreground=[("active", FG)])
    st.map("Treeview", background=[("selected", ACCENT_DIM)], foreground=[("selected", ACCENT_HI)])
    for o in ("Vertical", "Horizontal"):
        st.configure(f"{o}.TScrollbar", background=PANEL_HI, troughcolor=PANEL, bordercolor=PANEL,
                     arrowcolor=MUTED, lightcolor=PANEL_HI, darkcolor=PANEL_HI, gripcount=0, relief="flat")
        st.map(f"{o}.TScrollbar", background=[("active", HOVER)])
    st.configure("TCombobox", fieldbackground=PANEL_HI, background=PANEL_HI, foreground=FG, arrowcolor=MUTED,
                 bordercolor=BORDER, lightcolor=PANEL_HI, darkcolor=PANEL_HI, padding=(6, 4),
                 selectbackground=PANEL_HI, selectforeground=FG, insertcolor=FG)
    st.map("TCombobox", fieldbackground=[("readonly", PANEL_HI), ("disabled", PANEL)],
           foreground=[("disabled", MUTED)], bordercolor=[("focus", ACCENT)], arrowcolor=[("active", ACCENT)])
    st.configure("TNotebook", background=BG, borderwidth=0, tabmargins=(0, 0, 0, 0), bordercolor=BORDER,
                 lightcolor=BORDER, darkcolor=BORDER)
    st.configure("TNotebook.Tab", background=PANEL, foreground=MUTED, padding=(16, 8), borderwidth=0,
                 font=FONT_B, bordercolor=BORDER, lightcolor=PANEL, darkcolor=PANEL, focuscolor=PANEL_HI)
    st.map("TNotebook.Tab", background=[("selected", PANEL_HI), ("active", HOVER)],
           foreground=[("selected", ACCENT), ("active", FG)],
           lightcolor=[("selected", PANEL_HI)], expand=[("selected", (0, 0, 0, 0))])
    # listes déroulantes des Combobox et menus
    root.option_add("*TCombobox*Listbox.background", PANEL_HI)
    root.option_add("*TCombobox*Listbox.foreground", FG)
    root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
    root.option_add("*TCombobox*Listbox.selectForeground", "#111")
    root.option_add("*TCombobox*Listbox.font", FONT)
    for w in ("Radiobutton", "Checkbutton"):
        root.option_add(f"*{w}.highlightThickness", 0)
        root.option_add(f"*{w}.borderWidth", 0)
    root.option_add("*Menu.background", PANEL_HI)
    root.option_add("*Menu.foreground", FG)
    root.option_add("*Menu.activeBackground", ACCENT)
    root.option_add("*Menu.activeForeground", "#111")


def stripe(tree, odd_bg: str = "#1c2028") -> None:
    """Une ligne sur deux légèrement plus claire (à appeler après avoir rempli le tableau)."""
    tree.tag_configure("impair", background=odd_bg)
    for i, iid in enumerate(tree.get_children()):
        tags = [t for t in tree.item(iid, "tags") if t != "impair"]
        if i % 2:
            tags.append("impair")
        tree.item(iid, tags=tags)


def style_window(w: tk.Misc, title: str | None = None, main: bool = False) -> None:
    """`main=True` pour la fenêtre principale d'un module. Toutes les autres fenêtres (réglages,
    historique…) restent rattachées à leur fenêtre parente : pas d'entrée en plus dans la barre des
    tâches, elles restent devant et se ferment avec elle."""
    w.configure(bg=BG)
    setup(w)
    if title and hasattr(w, "title"):
        w.title(title)
    if not main and isinstance(w, tk.Toplevel) and w.master is not None:
        try:
            w.transient(w.master.winfo_toplevel())
        except tk.TclError:
            pass


def button(parent, text, command, primary=False, width=None, danger=False, **kw) -> tk.Button:
    """Bouton plat avec survol. primary = action principale (jaune), danger = action qui efface (rouge)."""
    if primary:
        bg, fg, hov = ACCENT, "#111", ACCENT_HI
    elif danger:
        bg, fg, hov = BAD_BG, BAD, "#4a252b"
    else:
        bg, fg, hov = PANEL_HI, FG, HOVER
    b = tk.Button(parent, text=text, command=command, relief="flat", bd=0, cursor="hand2",
                  bg=bg, fg=fg, activebackground=hov, activeforeground=fg,
                  disabledforeground="#6e5a14" if primary else "#5d6472",
                  highlightthickness=0, font=FONT_B if primary else FONT, padx=14, pady=7, **kw)
    b._bg, b._hover = bg, hov

    def enter(_):
        if str(b.cget("state")) != "disabled":
            b.configure(bg=b._hover)

    def leave(_):
        if str(b.cget("state")) != "disabled":
            b.configure(bg=b._bg)
    b.bind("<Enter>", enter, add="+")
    b.bind("<Leave>", leave, add="+")
    if width:
        b.configure(width=width)
    return b


def label(parent, text="", muted=False, font=None, **kw) -> tk.Label:
    bg = kw.pop("bg", parent.cget("bg"))
    fg = kw.pop("fg", MUTED if muted else FG)
    return tk.Label(parent, text=text, bg=bg, fg=fg, font=font or FONT, **kw)


def panel(parent, **kw) -> tk.Frame:
    return tk.Frame(parent, bg=PANEL, padx=kw.pop("padx", 14), pady=kw.pop("pady", 12),
                    highlightthickness=1, highlightbackground=BORDER, highlightcolor=BORDER, **kw)


def entry(parent, var, width=18) -> tk.Entry:
    return tk.Entry(parent, textvariable=var, width=width, bg=PANEL_HI, fg=FG, insertbackground=FG,
                    relief="flat", bd=4, font=FONT, highlightthickness=1, highlightbackground=BORDER,
                    highlightcolor=ACCENT, disabledbackground=PANEL, disabledforeground=MUTED)


def heading(parent, text, sub: str = "", bg=None) -> tk.Frame:
    """Titre de section : barre jaune + titre (+ sous-titre discret)."""
    bg = bg or parent.cget("bg")
    f = tk.Frame(parent, bg=bg)
    tk.Frame(f, bg=ACCENT, width=3, height=16).pack(side="left", padx=(0, 8))
    tk.Label(f, text=text, bg=bg, fg=FG, font=FONT_B).pack(side="left")
    if sub:
        tk.Label(f, text=sub, bg=bg, fg=MUTED, font=FONT_S).pack(side="left", padx=(8, 0))
    return f
