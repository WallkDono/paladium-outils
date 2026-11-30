"""Module « Traqueur de chunks » : enregistre les chunks visités pendant la recherche de bases."""
from __future__ import annotations

import os
import subprocess
import sys
import time
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from .. import ocr, theme, winutil
from ..storage import MARKS, ChunkStore, list_profiles, unkey
from ..tracker import TrackerThread

ID = "chunk_tracker"
NAME = "Traqueur de chunks"
DESCRIPTION = "Enregistre les chunks visités pendant la recherche de bases, avec mini-carte en jeu."
ICON = "▦"
READY = True

VISITED = "#2f9e5b"
VISITED_NEAR = "#1f5e3a"
TEAM = "#2b8fb0"          # visité par un coéquipier (pas par moi)
TEAM_NEAR = "#1d5a70"
CURRENT = "#ffe14d"
GRID = "#2b3038"
EMPTY = "#0e1013"


def open(app):  # noqa: A001
    return TrackerWindow(app)


# =============================================================== dessin commun

def draw_chunks(canvas: tk.Canvas, visited: dict, marks: dict, center: tuple[float, float],
                cell: float, w: int, h: int, current: tuple[int, int] | None, grid=True):
    """Dessine les chunks visibles. Nord (‑Z) en haut, Est (+X) à droite, comme sur la carte F3."""
    canvas.delete("chunks")
    ccx, ccz = center
    half_w, half_h = w / 2 / cell, h / 2 / cell
    x0, x1 = int(ccx - half_w) - 1, int(ccx + half_w) + 1
    z0, z1 = int(ccz - half_h) - 1, int(ccz + half_h) + 1

    def rect(cx, cz):
        px = (cx - ccx) * cell + w / 2
        pz = (cz - ccz) * cell + h / 2
        return px, pz, px + cell, pz + cell

    pad = 1 if cell >= 6 else 0
    for k, v in visited.items():
        cx, cz = unkey(k)
        if x0 <= cx <= x1 and z0 <= cz <= z1:
            a, b, c, d = rect(cx, cz)
            if v.get("mine", True):
                col = VISITED if v.get("direct", True) else VISITED_NEAR
            else:
                col = TEAM if v.get("direct", True) else TEAM_NEAR
            canvas.create_rectangle(a, b, c - pad, d - pad, fill=col, width=0, tags="chunks")
    for k, m in marks.items():
        cx, cz = unkey(k)
        if x0 <= cx <= x1 and z0 <= cz <= z1:
            a, b, c, d = rect(cx, cz)
            col = MARKS.get(m.get("type"), {}).get("color", "#fff")
            canvas.create_rectangle(a, b, c - pad, d - pad, fill=col, width=0, tags="chunks")
            if cell >= 14 and m.get("type") == "base":
                canvas.create_text((a + c) / 2, (b + d) / 2, text="B", fill="#fff",
                                   font=("Segoe UI", max(7, int(cell / 2.4)), "bold"), tags="chunks")
    if grid and cell >= 6:
        for cx in range(x0, x1 + 1):
            px = (cx - ccx) * cell + w / 2
            canvas.create_line(px - 0.5, 0, px - 0.5, h, fill=GRID, tags="chunks")
        for cz in range(z0, z1 + 1):
            pz = (cz - ccz) * cell + h / 2
            canvas.create_line(0, pz - 0.5, w, pz - 0.5, fill=GRID, tags="chunks")
    if current is not None:
        a, b, c, d = rect(*current)
        canvas.create_rectangle(a, b, c, d, outline=CURRENT, width=2, tags="chunks")


# =============================================================== overlay en jeu

class Overlay(tk.Toplevel):
    TRANSPARENT = "#ff00fe"

    def __init__(self, master, cfg: dict):
        super().__init__(master)
        self.cfg = cfg
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg=self.TRANSPARENT)
        try:
            self.attributes("-transparentcolor", self.TRANSPARENT)
        except tk.TclError:
            pass
        self.canvas = tk.Canvas(self, bg=self.TRANSPARENT, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.apply_geometry()
        winutil.make_click_through(self)

    def apply_geometry(self):
        o = self.cfg
        size = int(o["size"])
        foot = 22 if o.get("show_coords", True) else 0
        self.attributes("-alpha", float(o["opacity"]))
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        corner = o.get("corner", "haut-droite")
        x = o["margin_x"] if "gauche" in corner else sw - size - o["margin_x"]
        y = o["margin_y"] if "haut" in corner else sh - size - foot - o["margin_y"]
        self.geometry(f"{size}x{size + foot}+{int(x)}+{int(y)}")
        self.canvas.configure(width=size, height=size + foot)

    def render(self, visited, marks, current, status_text, paused=False):
        o = self.cfg
        size = int(o["size"])
        cells = max(5, int(o["cells"]) | 1)
        cell = size / cells
        c = self.canvas
        c.delete("all")
        c.create_rectangle(0, 0, size, size, fill=EMPTY, outline="", tags="bg")
        center = (current[0] + 0.5, current[1] + 0.5) if current else (0.5, 0.5)
        draw_chunks(c, visited, marks, center, cell, size, size, current, grid=True)
        c.create_rectangle(0, 0, size - 1, size - 1, outline=theme.ACCENT if not paused else theme.MUTED,
                           width=2)
        c.create_text(size / 2, 3, text="N", fill="#ffffff", anchor="n", font=("Segoe UI", 8, "bold"))
        if o.get("show_coords", True):
            c.create_rectangle(0, size, size, size + 22, fill=EMPTY, outline="")
            c.create_text(6, size + 11, text=status_text, fill=theme.FG if not paused else theme.MUTED,
                          anchor="w", font=("Segoe UI", 9, "bold"))


# =============================================================== sélection de zone

class RegionSelector(tk.Toplevel):
    """Grand voile semi-transparent : on trace un rectangle autour des coordonnées."""

    def __init__(self, master, on_done, message=None):
        super().__init__(master)
        with ocr._mss_new() as sct:
            v = sct.monitors[0]
        self.vx, self.vy = v["left"], v["top"]
        self.on_done = on_done
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.attributes("-alpha", 0.35)
        self.geometry(f"{v['width']}x{v['height']}+{v['left']}+{v['top']}")
        self.c = tk.Canvas(self, bg="black", highlightthickness=0, cursor="crosshair")
        self.c.pack(fill="both", expand=True)
        self.c.create_text(v["width"] // 2 - v["left"] if v["left"] < 0 else v["width"] // 2, 60,
                           text=message or "Trace un rectangle autour des lignes de coordonnées (x / y / z) — Échap pour annuler",
                           fill="white", font=("Segoe UI", 16, "bold"))
        self.start = None
        self.rect = None
        self.c.bind("<ButtonPress-1>", self._down)
        self.c.bind("<B1-Motion>", self._move)
        self.c.bind("<ButtonRelease-1>", self._up)
        self.bind("<Escape>", lambda e: self._finish(None))
        self.focus_force()

    def _down(self, e):
        self.start = (e.x, e.y)
        self.rect = self.c.create_rectangle(e.x, e.y, e.x, e.y, outline=theme.ACCENT, width=3)

    def _move(self, e):
        if self.start:
            self.c.coords(self.rect, self.start[0], self.start[1], e.x, e.y)

    def _up(self, e):
        if not self.start:
            return
        x0, y0 = self.start
        l, t, r, b = min(x0, e.x), min(y0, e.y), max(x0, e.x), max(y0, e.y)
        if r - l < 20 or b - t < 10:
            self._finish(None)
            return
        self._finish({"left": l + self.vx, "top": t + self.vy, "width": r - l, "height": b - t})

    def _finish(self, region):
        self.destroy()
        self.on_done(region)


# =============================================================== carte complète

class MapWindow(tk.Toplevel):
    def __init__(self, owner: "TrackerWindow"):
        super().__init__(owner)
        self.owner = owner
        theme.style_window(self, "Carte des chunks visités")
        self.geometry("900x650")
        self.cell = 12.0
        self.center = list(self._me())
        bar = tk.Frame(self, bg=theme.BG)
        bar.pack(fill="x", padx=8, pady=6)
        theme.button(bar, "Centrer sur moi", self.recenter).pack(side="left")
        theme.button(bar, "+", lambda: self.zoom(1.4)).pack(side="left", padx=(8, 2))
        theme.button(bar, "−", lambda: self.zoom(1 / 1.4)).pack(side="left")
        self.info = theme.label(bar, "", muted=True)
        self.info.pack(side="left", padx=12)
        leg = tk.Frame(bar, bg=theme.BG)
        leg.pack(side="right")
        for col, txt in [(VISITED, "Visité (moi)"), (VISITED_NEAR, "Vu (autour)"), (TEAM, "Équipe")] + \
                        [(m["color"], m["label"]) for m in MARKS.values()]:
            tk.Label(leg, bg=col, width=2).pack(side="left", padx=(8, 3))
            theme.label(leg, txt, font=theme.FONT_S).pack(side="left")
        self.c = tk.Canvas(self, bg=EMPTY, highlightthickness=0)
        self.c.pack(fill="both", expand=True)
        theme.label(self, "Glisser = déplacer · Molette = zoom · Clic droit = marquer un chunk",
                    muted=True, font=theme.FONT_S).pack(anchor="w", padx=8, pady=4)
        self.c.bind("<Configure>", lambda e: self.redraw())
        self.c.bind("<ButtonPress-1>", self._press)
        self.c.bind("<B1-Motion>", self._drag)
        self.c.bind("<MouseWheel>", lambda e: self.zoom(1.2 if e.delta > 0 else 1 / 1.2))
        self.c.bind("<Button-4>", lambda e: self.zoom(1.2))
        self.c.bind("<Button-5>", lambda e: self.zoom(1 / 1.2))
        self.c.bind("<Motion>", self._hover)
        self.c.bind("<Button-3>", self._menu)
        self._drag_from = None

    def _me(self):
        cur = self.owner.current_chunk
        return (cur[0] + 0.5, cur[1] + 0.5) if cur else (0.5, 0.5)

    def recenter(self):
        self.center = list(self._me())
        self.redraw()

    def zoom(self, f):
        self.cell = min(48.0, max(1.5, self.cell * f))
        self.redraw()

    def _chunk_at(self, x, y):
        w, h = self.c.winfo_width(), self.c.winfo_height()
        import math
        return (math.floor((x - w / 2) / self.cell + self.center[0]),
                math.floor((y - h / 2) / self.cell + self.center[1]))

    def _press(self, e):
        self._drag_from = (e.x, e.y, self.center[0], self.center[1])

    def _drag(self, e):
        if self._drag_from:
            x, y, cx, cz = self._drag_from
            self.center = [cx - (e.x - x) / self.cell, cz - (e.y - y) / self.cell]
            self.redraw()

    def _hover(self, e):
        cx, cz = self._chunk_at(e.x, e.y)
        store = self.owner.store
        m = store.get_mark(cx, cz)
        by = store.visited_by(cx, cz)
        etat = ("visité par " + by) if by else "jamais visité"
        if m:
            info = store.get_mark_info(cx, cz) or {}
            etat = f"{MARKS[m]['label']} (par {info.get('by', '?')}) · {etat}"
        self.info.configure(text=f"Chunk {cx}, {cz}  ·  blocs X {cx*16}→{cx*16+15}, Z {cz*16}→{cz*16+15}  ·  {etat}")

    def _menu(self, e):
        cx, cz = self._chunk_at(e.x, e.y)
        menu = tk.Menu(self, tearoff=0)
        menu.add_command(label=f"Chunk {cx}, {cz}", state="disabled")
        for kind, m in MARKS.items():
            menu.add_command(label=f"Marquer : {m['label']}", command=lambda k=kind: self._mark(cx, cz, k))
        menu.add_command(label="Ajouter une note…", command=lambda: self._note(cx, cz))
        menu.add_command(label="Retirer la marque", command=lambda: self._mark(cx, cz, None))
        menu.add_separator()
        menu.add_command(label="Marquer comme visité", command=lambda: self._visit(cx, cz, True))
        menu.add_command(label="Marquer comme non visité", command=lambda: self._visit(cx, cz, False))
        menu.tk_popup(e.x_root, e.y_root)

    def _mark(self, cx, cz, kind):
        self.owner.store.mark(cx, cz, kind)
        self.owner.changed()

    def _note(self, cx, cz):
        txt = simpledialog.askstring("Note", f"Note pour le chunk {cx}, {cz} :", parent=self)
        if txt is not None:
            kind = self.owner.store.get_mark(cx, cz) or "revoir"
            self.owner.store.mark(cx, cz, kind, txt)
            self.owner.changed()

    def _visit(self, cx, cz, yes):
        if yes:
            self.owner.store.visit(cx, cz)
        else:
            self.owner.store.unvisit(cx, cz)
        self.owner.changed()

    def redraw(self):
        if not self.winfo_exists():
            return
        w, h = self.c.winfo_width(), self.c.winfo_height()
        visited, marks = self.owner.store.snapshot()
        draw_chunks(self.c, visited, marks, tuple(self.center), self.cell, w, h,
                    self.owner.current_chunk, grid=self.cell >= 6)
        # repère 0,0 et axes
        ox = (0 - self.center[0]) * self.cell + w / 2
        oz = (0 - self.center[1]) * self.cell + h / 2
        self.c.create_line(ox, 0, ox, h, fill="#444b57", dash=(4, 4), tags="chunks")
        self.c.create_line(0, oz, w, oz, fill="#444b57", dash=(4, 4), tags="chunks")


# =============================================================== test de lecture

class TestWindow(tk.Toplevel):
    def __init__(self, owner: "TrackerWindow"):
        super().__init__(owner)
        theme.style_window(self, "Tester la lecture des coordonnées")
        self.owner = owner
        self.imgs = []
        theme.label(self, "Mets Minecraft au premier plan avec le F3 ouvert : la capture se fait dans 3 s.",
                    muted=True).pack(padx=12, pady=8, anchor="w")
        self.body = tk.Frame(self, bg=theme.BG)
        self.body.pack(fill="both", expand=True, padx=12)
        theme.button(self, "Relancer le test (3 s)", self.start, primary=True).pack(pady=10)
        self.start()

    def start(self):
        for w in self.body.winfo_children():
            w.destroy()
        self.countdown = theme.label(self.body, "3…", font=theme.FONT_T)
        self.countdown.pack(pady=20)
        for i, t in enumerate(("2…", "1…")):
            self.after(1000 * (i + 1), lambda t=t: self.countdown.winfo_exists() and self.countdown.configure(text=t))
        self.after(3000, self.run)

    def run(self):
        from PIL import ImageTk
        for w in self.body.winfo_children():
            w.destroy()
        eng = self.owner.engine
        if eng is None:
            theme.label(self.body, "Aucun moteur OCR disponible : " + self.owner.engine_error, fg=theme.BAD).pack()
            return
        g = ocr.Grabber()
        try:
            img = g.grab(self.owner.region())
        finally:
            g.close()
        text, clean, pos = ocr.read_image(eng, img, self.owner.cfg_get("text_filter", "auto"))
        for title, im in (("Capture", img), ("Ce que lit l'OCR", clean)):
            im = im.copy()
            im.thumbnail((760, 260))
            ph = ImageTk.PhotoImage(im)
            self.imgs.append(ph)
            theme.label(self.body, title, font=theme.FONT_B).pack(anchor="w", pady=(8, 2))
            tk.Label(self.body, image=ph, bg=theme.PANEL).pack(anchor="w")
        theme.label(self.body, "Texte lu :", font=theme.FONT_B).pack(anchor="w", pady=(8, 2))
        t = tk.Text(self.body, height=6, width=90, bg=theme.PANEL, fg=theme.FG, font=theme.MONO, relief="flat")
        t.insert("1.0", text.strip() or "(rien)")
        t.configure(state="disabled")
        t.pack(anchor="w")
        if pos:
            res = f"✔ Position X {pos.block_x}  Z {pos.block_z}  →  chunk {pos.chunk[0]}, {pos.chunk[1]}"
            theme.label(self.body, res, fg=theme.GOOD, font=theme.FONT_B).pack(anchor="w", pady=8)
        else:
            theme.label(self.body, "✘ Coordonnées non trouvées. Vérifie que le F3 est ouvert et que la zone "
                                   "choisie entoure bien les lignes x / y / z.", fg=theme.BAD,
                        wraplength=700, justify="left").pack(anchor="w", pady=8)


# =============================================================== réglages

class SettingsWindow(tk.Toplevel):
    def __init__(self, owner: "TrackerWindow"):
        super().__init__(owner)
        theme.style_window(self, "Réglages du traqueur")
        self.owner = owner
        cfg = owner.app.config
        ov = cfg["overlay"]
        self.vars = {
            "interval_ms": tk.IntVar(value=cfg["interval_ms"]),
            "confirm_reads": tk.IntVar(value=cfg["confirm_reads"]),
            "visit_radius": tk.IntVar(value=cfg["visit_radius"]),
            "ocr_engine": tk.StringVar(value=cfg["ocr_engine"]),
            "text_filter": tk.StringVar(value=cfg["text_filter"]),
            "tesseract_path": tk.StringVar(value=cfg["tesseract_path"]),
            "game_only": tk.BooleanVar(value=cfg["game_only"]),
            "game_title": tk.StringVar(value=cfg["game_title"]),
            "corner": tk.StringVar(value=ov["corner"]),
            "size": tk.IntVar(value=ov["size"]),
            "cells": tk.IntVar(value=ov["cells"]),
            "opacity": tk.DoubleVar(value=ov["opacity"]),
            "show_coords": tk.BooleanVar(value=ov["show_coords"]),
            "margin_x": tk.IntVar(value=ov["margin_x"]),
            "margin_y": tk.IntVar(value=ov["margin_y"]),
        }
        hk = cfg["hotkeys"]
        self.hk = {k: tk.StringVar(value=v) for k, v in hk.items()}
        p = theme.panel(self)
        p.pack(fill="both", expand=True, padx=12, pady=12)
        r = 0

        def row(text, widget):
            nonlocal r
            theme.label(p, text).grid(row=r, column=0, sticky="w", pady=3, padx=(0, 12))
            widget.grid(row=r, column=1, sticky="w", pady=3)
            r += 1

        def spin(var, a, b, inc=1):
            return tk.Spinbox(p, from_=a, to=b, increment=inc, textvariable=var, width=8,
                              bg=theme.PANEL_HI, fg=theme.FG, buttonbackground=theme.PANEL_HI, relief="flat")

        def combo(var, values):
            return ttk.Combobox(p, textvariable=var, values=values, state="readonly", width=14)

        theme.label(p, "Uniquement sur Paladium", font=theme.FONT_B).grid(row=r, column=0, sticky="w"); r += 1
        row("Actif seulement si le jeu est au premier plan",
            tk.Checkbutton(p, variable=self.vars["game_only"], bg=theme.PANEL, activebackground=theme.PANEL,
                           selectcolor=theme.PANEL_HI))
        gt = tk.Frame(p, bg=theme.PANEL)
        theme.entry(gt, self.vars["game_title"], 18).pack(side="left")
        self.b_detect = theme.button(gt, "Détecter (3 s)", self.detect_title)
        self.b_detect.pack(side="left", padx=6)
        row("Mot dans le titre de la fenêtre du jeu", gt)
        theme.label(p, "Lecture", font=theme.FONT_B).grid(row=r, column=0, sticky="w", pady=(10, 0)); r += 1
        row("Intervalle entre lectures (ms)", spin(self.vars["interval_ms"], 200, 5000, 100))
        row("Lectures identiques avant d'enregistrer", spin(self.vars["confirm_reads"], 1, 5))
        row("Rayon marqué autour de toi (chunks)", spin(self.vars["visit_radius"], 0, 8))
        row("Moteur OCR", combo(self.vars["ocr_engine"], ["auto", "tesseract", "windows"]))
        row("Filtre du texte", combo(self.vars["text_filter"], ["auto", "ombre", "blanc", "aucun"]))
        row("Chemin de tesseract.exe (optionnel)", theme.entry(p, self.vars["tesseract_path"], 34))
        theme.label(p, "Mini-carte en jeu", font=theme.FONT_B).grid(row=r, column=0, sticky="w", pady=(10, 0)); r += 1
        row("Coin de l'écran", combo(self.vars["corner"], ["haut-gauche", "haut-droite", "bas-gauche", "bas-droite"]))
        row("Taille (px)", spin(self.vars["size"], 120, 800, 10))
        row("Chunks affichés par côté", spin(self.vars["cells"], 5, 81, 2))
        row("Opacité (0.2 – 1)", spin(self.vars["opacity"], 0.2, 1.0, 0.05))
        row("Marge horizontale (px)", spin(self.vars["margin_x"], 0, 2000, 10))
        row("Marge verticale (px)", spin(self.vars["margin_y"], 0, 2000, 10))
        row("Afficher la ligne d'infos", tk.Checkbutton(p, variable=self.vars["show_coords"], bg=theme.PANEL,
                                                        activebackground=theme.PANEL, selectcolor=theme.PANEL_HI))
        theme.label(p, "Raccourcis (ex : F6, Ctrl+F6, Shift+Num1)", font=theme.FONT_B).grid(
            row=r, column=0, sticky="w", pady=(10, 0)); r += 1
        names = {"mark_cycle": "Marquer le chunk actuel (cycle)", "toggle_overlay": "Afficher / cacher la mini-carte",
                 "pause": "Pause / reprise", "zoom": "Zoom de la mini-carte"}
        for k, v in self.hk.items():
            row(names.get(k, k), theme.entry(p, v, 14))
        bar = tk.Frame(self, bg=theme.BG)
        bar.pack(fill="x", padx=12, pady=(0, 12))
        theme.button(bar, "Enregistrer", self.save, primary=True).pack(side="right")
        theme.button(bar, "Annuler", self.destroy).pack(side="right", padx=8)

    def detect_title(self):
        """Clique dans le jeu pendant le compte à rebours : on lit le titre de sa fenêtre."""
        self.b_detect.configure(text="Clique dans le jeu…", state="disabled")

        def grab():
            title, pid = winutil.foreground_window()
            self.b_detect.configure(text="Détecter (3 s)", state="normal")
            if not title or pid == os.getpid():
                messagebox.showinfo("Détecter", "Je n'ai pas vu la fenêtre du jeu : clique dans Paladium pendant "
                                                "les 3 secondes.", parent=self)
                return
            self.vars["game_title"].set(title)
            messagebox.showinfo("Détecter", f"Fenêtre du jeu : « {title} ».\nTu peux le raccourcir (par ex. "
                                            "« Paladium - ») pour qu'il marche avec tous les pseudos.", parent=self)
            self.lift()

        self.after(3000, grab)

    def save(self):
        cfg = self.owner.app.config
        try:
            for k in ("interval_ms", "confirm_reads", "visit_radius", "ocr_engine", "text_filter", "tesseract_path",
                      "game_only", "game_title"):
                cfg[k] = self.vars[k].get()
            for k in ("corner", "size", "cells", "opacity", "show_coords", "margin_x", "margin_y"):
                cfg["overlay"][k] = self.vars[k].get()
        except tk.TclError:
            messagebox.showerror("Réglages", "Une valeur n'est pas un nombre valide.", parent=self)
            return
        bad = [v.get() for v in self.hk.values() if v.get() and not winutil.parse_hotkey(v.get())]
        if bad:
            messagebox.showerror("Réglages", "Raccourci non reconnu : " + ", ".join(bad), parent=self)
            return
        cfg["hotkeys"] = {k: v.get() for k, v in self.hk.items()}
        cfg.save()
        self.owner.settings_changed()
        self.destroy()


# =============================================================== fenêtre principale du module

class TrackerWindow(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app.root)
        self.app = app
        cfg = app.config
        theme.style_window(self, "Traqueur de chunks", main=True)
        self.minsize(520, 520)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.store = ChunkStore(cfg.data_dir, cfg["server"], cfg["world"], cfg.player)
        self.current_chunk: tuple[int, int] | None = None
        self.last_pos = None
        self.last_read_at = 0.0
        self.last_text = ""
        self.session_new = 0
        self.map_win: MapWindow | None = None
        self.engine, self.engine_error = ocr.make_engine(cfg["ocr_engine"], cfg["tesseract_path"])
        self.tracker = None
        self.hotkeys = None
        self._default_region = None
        self._region_cache = self.region()
        self._start_hotkeys()
        self._build()
        self.overlay = Overlay(self, cfg["overlay"])
        if not cfg["overlay"]["visible"]:
            self.overlay.withdraw()
        self._dirty_overlay = True
        self._ov_shown = bool(cfg["overlay"]["visible"])
        self._picking = False
        self.after(100, self._poll)
        self.after(10_000, self._autosave)
        if self.engine is None:
            self.after(300, self._warn_engine)
        else:
            self.start_tracking()

    # ---------------- interface
    def _build(self):
        cfg = self.app.config
        prof = theme.panel(self)
        prof.pack(fill="x", padx=12, pady=(12, 6))
        theme.label(prof, "Serveur", bg=theme.PANEL).grid(row=0, column=0, sticky="w")
        theme.label(prof, "Monde / map", bg=theme.PANEL).grid(row=0, column=1, sticky="w", padx=(10, 0))
        self.v_server = tk.StringVar(value=cfg["server"])
        self.v_world = tk.StringVar(value=cfg["world"])
        profiles = list_profiles(cfg.data_dir)
        self.cb_server = ttk.Combobox(prof, textvariable=self.v_server, width=18,
                                      values=sorted({p[0] for p in profiles} | {"Paladium"}))
        self.cb_server.grid(row=1, column=0, sticky="w")
        self.cb_world = ttk.Combobox(prof, textvariable=self.v_world, width=18,
                                     values=sorted({p[1] for p in profiles} | {"Faction", "Nether", "End", "Minage"}))
        self.cb_world.grid(row=1, column=1, sticky="w", padx=(10, 0))
        theme.button(prof, "Charger", self.switch_profile).grid(row=1, column=2, padx=(10, 0))
        theme.label(prof, "Un fichier séparé par serveur/monde. Change de profil quand la map reset.",
                    muted=True, bg=theme.PANEL, font=theme.FONT_S).grid(row=2, column=0, columnspan=3,
                                                                       sticky="w", pady=(6, 0))

        st = theme.panel(self)
        st.pack(fill="x", padx=12, pady=6)
        self.l_state = theme.label(st, "", font=theme.FONT_B, bg=theme.PANEL)
        self.l_state.grid(row=0, column=0, columnspan=2, sticky="w")
        self.l_pos = theme.label(st, "Position : —", bg=theme.PANEL)
        self.l_pos.grid(row=1, column=0, sticky="w", pady=(6, 0))
        self.l_stats = theme.label(st, "", bg=theme.PANEL)
        self.l_stats.grid(row=2, column=0, sticky="w")
        self.l_engine = theme.label(st, "", muted=True, bg=theme.PANEL, font=theme.FONT_S)
        self.l_engine.grid(row=3, column=0, sticky="w", pady=(6, 0))

        act = tk.Frame(self, bg=theme.BG)
        act.pack(fill="x", padx=12, pady=6)
        self.b_toggle = theme.button(act, "Démarrer", self.toggle_pause, primary=True, width=12)
        self.b_toggle.grid(row=0, column=0, padx=(0, 6), pady=3, sticky="ew")
        theme.button(act, "Choisir la zone des coordonnées", self.pick_region).grid(row=0, column=1, padx=6, pady=3, sticky="ew")
        theme.button(act, "Tester la lecture", lambda: TestWindow(self)).grid(row=0, column=2, padx=6, pady=3, sticky="ew")
        theme.button(act, "Carte complète", self.open_map).grid(row=1, column=0, padx=(0, 6), pady=3, sticky="ew")
        theme.button(act, "Marquer le chunk actuel…", self.mark_menu).grid(row=1, column=1, padx=6, pady=3, sticky="ew")
        theme.button(act, "Mini-carte on/off", self.toggle_overlay).grid(row=1, column=2, padx=6, pady=3, sticky="ew")
        theme.button(act, "Réglages", lambda: SettingsWindow(self)).grid(row=2, column=0, padx=(0, 6), pady=3, sticky="ew")
        theme.button(act, "Exporter (CSV)", self.export).grid(row=2, column=1, padx=6, pady=3, sticky="ew")
        theme.button(act, "Ouvrir le dossier des données", self.open_folder).grid(row=2, column=2, padx=6, pady=3, sticky="ew")
        for i in range(3):
            act.columnconfigure(i, weight=1)

        hk = theme.panel(self)
        hk.pack(fill="x", padx=12, pady=6)
        self.l_hk = theme.label(hk, "", bg=theme.PANEL, justify="left", font=theme.FONT_S)
        self.l_hk.pack(anchor="w")
        self._refresh_hotkey_help()

        bottom = tk.Frame(self, bg=theme.BG)
        bottom.pack(fill="x", padx=12, pady=(6, 12))
        theme.button(bottom, "Vider ce profil…", self.clear_profile, danger=True).pack(side="left")
        theme.label(bottom, "Joue en mode fenêtré ou plein écran fenêtré pour voir la mini-carte.",
                    muted=True, font=theme.FONT_S).pack(side="right")
        self._refresh_labels()

    def _refresh_hotkey_help(self):
        h = self.app.config["hotkeys"]
        lines = [f"{h['mark_cycle']} : marquer le chunk (Base trouvée → À revoir → Rien ici → aucune)",
                 f"{h['toggle_overlay']} : afficher/cacher la mini-carte    {h['pause']} : pause    "
                 f"{h['zoom']} : zoom mini-carte"]
        if self.hotkeys and self.hotkeys.failed:
            lines.append("⚠ Raccourcis déjà pris par une autre appli : " + ", ".join(self.hotkeys.failed))
        self.l_hk.configure(text="\n".join(lines))

    def _refresh_labels(self):
        s = self.store.stats()
        running = self.tracker is not None and not self.tracker.paused.is_set()
        if self.engine is None:
            self.l_state.configure(text="● OCR non disponible", fg=theme.BAD)
        elif running:
            fresh = time.time() - self.last_read_at < 3
            self.l_state.configure(text="● Enregistrement en cours" + ("" if fresh else " — coordonnées non visibles"),
                                   fg=theme.GOOD if fresh else theme.ACCENT)
        else:
            self.l_state.configure(text="● En pause", fg=theme.MUTED)
        if hasattr(self, "b_toggle"):
            self.b_toggle.configure(text="Pause" if running else "Démarrer")
        if self.last_pos:
            p = self.last_pos
            cx, cz = self.current_chunk or p.chunk
            self.l_pos.configure(text=f"Position : X {p.block_x}  Z {p.block_z}   →   chunk {cx}, {cz}")
        team = (f"  ·  équipe : {s['players']} joueurs" if s["players"] > 1 else "")
        self.l_stats.configure(text=f"{s['visited']} chunks visités (dont {s['mine']} par toi, {self.session_new} "
                                    f"cette session)  ·  {s.get('base', 0)} bases  ·  {s.get('revoir', 0)} à revoir"
                                    + team)
        reg = self.region()
        eng = self.engine.name if self.engine else self.engine_error
        self.l_engine.configure(text=f"OCR : {eng}   ·   Zone lue : {reg['width']}×{reg['height']} "
                                     f"à ({reg['left']}, {reg['top']})")

    # ---------------- réglages & profil
    def cfg_get(self, k, d=None):
        return self.app.config.get(k, d)

    def region(self) -> dict:
        r = self.app.config["region"]
        if not r:
            if self._default_region is None:
                self._default_region = ocr.default_region()
            r = self._default_region
        return r

    def _settings_for_thread(self):
        c = self.app.config
        return {"region": self._region_cache, "interval_ms": c["interval_ms"],
                "confirm_reads": c["confirm_reads"], "text_filter": c["text_filter"]}

    def settings_changed(self):
        cfg = self.app.config
        winutil.configure_game(cfg["game_only"], cfg["game_title"])
        self.engine, self.engine_error = ocr.make_engine(cfg["ocr_engine"], cfg["tesseract_path"])
        was_running = self.tracker is not None and not self.tracker.paused.is_set()
        self.stop_tracking()
        if self.engine and was_running:
            self.start_tracking()
        self.overlay.apply_geometry()
        self._start_hotkeys()
        self._refresh_hotkey_help()
        self._dirty_overlay = True
        self._refresh_labels()

    def switch_profile(self):
        server, world = self.v_server.get().strip(), self.v_world.get().strip()
        if not server or not world:
            return
        self.store.save()
        self.store = ChunkStore(self.app.config.data_dir, server, world, self.app.config.player)
        self.app.config["server"], self.app.config["world"] = server, world
        self.app.config.save()
        self.session_new = 0
        self.changed()

    def pick_region(self):
        self.overlay.withdraw()
        self._picking = True
        self.iconify()

        def done(region):
            self._picking = False
            self._ov_shown = False
            self.deiconify()
            if region:
                self.app.config["region"] = region
                self.app.config.save()
                self._region_cache = region
                self._refresh_labels()
                if messagebox.askyesno("Zone enregistrée", "Zone enregistrée. Tester la lecture maintenant ?",
                                       parent=self):
                    TestWindow(self)

        self.after(300, lambda: RegionSelector(self, done))

    # ---------------- suivi
    def start_tracking(self):
        if self.engine is None:
            self._warn_engine()
            return
        if self.tracker is None or not self.tracker.is_alive():
            self._region_cache = self.region()
            self.tracker = TrackerThread(self._settings_for_thread, self.engine)
            self.tracker.start()
        self.tracker.paused.clear()
        self._dirty_overlay = True
        self._refresh_labels()

    def stop_tracking(self):
        if self.tracker:
            self.tracker.stop()
            self.tracker = None

    def toggle_pause(self):
        if self.tracker is None or self.tracker.paused.is_set():
            self.start_tracking()
        else:
            self.tracker.paused.set()
        self._dirty_overlay = True
        self._refresh_labels()

    def _warn_engine(self):
        messagebox.showwarning(
            "OCR introuvable",
            "Aucun moteur de lecture de texte n'est disponible.\n\n"
            "Installe Tesseract OCR (voir le fichier LISEZMOI) puis relance l'app, "
            "ou choisis « windows » dans Réglages → Moteur OCR.\n\nDétail : " + self.engine_error, parent=self)

    def _poll(self):
        if not self.winfo_exists():
            return
        if self.tracker:
            radius = int(self.app.config["visit_radius"])
            while True:
                try:
                    r = self.tracker.out.get_nowait()
                except Exception:
                    break
                if r.error and not r.ok and "Capture" in r.error:
                    messagebox.showerror("Erreur", r.error, parent=self)
                    self.stop_tracking()
                    break
                if r.ok:
                    self.last_pos = r.pos
                    self.last_read_at = r.at
                    self.last_text = r.text
                if r.confirmed:
                    if r.confirmed != self.current_chunk:
                        self._dirty_overlay = True
                    self.current_chunk = r.confirmed
                    new = self.store.visit(*r.confirmed, radius=radius)
                    if new:
                        self.session_new += new
                        self._dirty_overlay = True
                        if self.map_win and self.map_win.winfo_exists():
                            self.map_win.redraw()
        if self.hotkeys:
            while True:
                try:
                    act = self.hotkeys.events.get_nowait()
                except Exception:
                    break
                self._hotkey(act)
        self._gate_overlay()
        if self._dirty_overlay:
            self._render_overlay()
            self._dirty_overlay = False
        self._refresh_labels()
        self.after(150, self._poll)

    def _gate_overlay(self):
        """Mini-carte visible seulement quand Paladium est au premier plan."""
        if not self.overlay.winfo_exists() or not self.app.config["overlay"]["visible"] or self._picking:
            return
        show = winutil.game_active()
        if show != self._ov_shown:
            self._ov_shown = show
            if show:
                self.overlay.deiconify()
                winutil.make_click_through(self.overlay)
                self._dirty_overlay = True
            else:
                self.overlay.withdraw()

    def _render_overlay(self):
        if not self.overlay.winfo_exists() or not self.app.config["overlay"]["visible"]:
            return
        visited, marks = self.store.snapshot()
        cur = self.current_chunk
        paused = self.tracker is None or self.tracker.paused.is_set()
        if cur:
            m = self.store.get_mark(*cur)
            txt = f"Chunk {cur[0]}, {cur[1]}" + (f" · {MARKS[m]['label']}" if m else "")
        else:
            txt = "En attente des coordonnées…"
        if paused:
            txt = "⏸ " + txt
        txt += f"  ·  {len(visited)} vus"
        self.overlay.render(visited, marks, cur, txt, paused)

    def changed(self):
        self._dirty_overlay = True
        if self.map_win and self.map_win.winfo_exists():
            self.map_win.redraw()
        self._refresh_labels()

    # ---------------- raccourcis
    def _start_hotkeys(self):
        if self.hotkeys:
            self.hotkeys.stop()
        self.hotkeys = winutil.HotkeyThread(dict(self.app.config["hotkeys"]))
        self.hotkeys.start()
        self.hotkeys.wait_ready()

    def _hotkey(self, act):
        ov = self.app.config["overlay"]
        if act == "mark_cycle" and self.current_chunk:
            self.store.cycle_mark(*self.current_chunk)
            self.changed()
        elif act == "toggle_overlay":
            self.toggle_overlay()
        elif act == "pause":
            self.toggle_pause()
        elif act == "zoom":
            steps = [11, 21, 41]
            cur = int(ov["cells"])
            ov["cells"] = next((s for s in steps if s > cur), steps[0])
            self._dirty_overlay = True

    def toggle_overlay(self):
        ov = self.app.config["overlay"]
        ov["visible"] = not ov["visible"]
        if ov["visible"]:
            self._ov_shown = False   # _gate_overlay l'affichera si Paladium est au premier plan
            self._gate_overlay()
        else:
            self._ov_shown = False
            self.overlay.withdraw()

    def mark_menu(self):
        if not self.current_chunk:
            messagebox.showinfo("Marquer", "Position inconnue pour l'instant.", parent=self)
            return
        cx, cz = self.current_chunk
        menu = tk.Menu(self, tearoff=0)
        for kind, m in MARKS.items():
            menu.add_command(label=m["label"], command=lambda k=kind: (self.store.mark(cx, cz, k), self.changed()))
        menu.add_command(label="Retirer la marque", command=lambda: (self.store.mark(cx, cz, None), self.changed()))
        menu.tk_popup(self.winfo_pointerx(), self.winfo_pointery())

    # ---------------- divers
    def open_map(self):
        if self.map_win and self.map_win.winfo_exists():
            self.map_win.lift()
            return
        self.map_win = MapWindow(self)

    def export(self):
        path = filedialog.asksaveasfilename(parent=self, defaultextension=".csv",
                                            initialfile=f"chunks_{self.store.server}_{self.store.world}.csv",
                                            filetypes=[("CSV (Excel)", "*.csv")])
        if path:
            self.store.export_csv(path)

    def open_folder(self):
        d = self.app.config.data_dir
        d.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(d)  # type: ignore[attr-defined]
        else:
            subprocess.Popen(["xdg-open", str(d)])

    def clear_profile(self):
        if messagebox.askyesno("Vider", f"Effacer TES chunks et marques de « {self.store.server} / "
                                        f"{self.store.world} » ?\n(Ceux de tes coéquipiers sont gardés. "
                                        "Une copie de sauvegarde est faite.)",
                               parent=self):
            self.store.save(force=True)
            backup = self.store.path.with_name(self.store.path.stem + f".sauvegarde-{int(time.time())}.json.bak")
            try:
                backup.write_bytes(self.store.path.read_bytes())
            except OSError:
                pass
            self.store.clear()
            self.store.save()
            self.session_new = 0
            self.changed()

    def reload_data(self):
        """Appelé quand le pseudo ou le dossier partagé change."""
        try:
            self.store.save()
        except OSError:
            pass
        cfg = self.app.config
        self.store = ChunkStore(cfg.data_dir, self.store.server, self.store.world, cfg.player)
        self.changed()

    def _autosave(self):
        if self.winfo_exists():
            try:
                self.store.save()
                if self.store.refresh_others():   # nouveaux chunks des coéquipiers
                    self.changed()
            except OSError:
                pass
            self.after(10_000, self._autosave)

    def shutdown(self):
        self.stop_tracking()
        if self.hotkeys:
            self.hotkeys.stop()
        try:
            self.store.save()
        except OSError:
            pass
        self.app.config.save()

    def close(self):
        self.shutdown()
        try:
            self.overlay.destroy()
        except tk.TclError:
            pass
        self.destroy()
