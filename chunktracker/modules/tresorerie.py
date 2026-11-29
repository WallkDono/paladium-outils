"""Module « Trésorerie de faction » : entrées / sorties d'argent, dons par membre, reste à donner."""
from __future__ import annotations

import datetime as dt
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from .. import ocr, theme, winutil
from ..inventory import fmt_price, parse_price
from ..treasury import Treasury, shift_week, week_label, week_of
from ..treasuryreader import new_rows, parse_bank_text, preprocess_bank, same_row, stitch
from .chunk_tracker import RegionSelector
from .inventory_value import _style_tree

ZONE_MSG = ("Ouvre Faction → Banque, puis trace un rectangle autour des LIGNES de l'historique des "
            "transactions (de Personne à Montant, sans l'en-tête) — Échap pour annuler")

ID = "tresorerie"
NAME = "Trésorerie de faction"
DESCRIPTION = "Entrées et sorties d'argent, dons de chaque membre par semaine et reste à donner."
ICON = "€"
READY = True


def open(app):  # noqa: A001
    return TreasuryWindow(app)


def money(v: float) -> str:
    return f"{fmt_price(v)} $"


def parse_day(text: str) -> dt.date | None:
    t = (text or "").strip()
    for fmt in ("%d/%m/%Y", "%d/%m/%y", "%d/%m", "%Y-%m-%d"):
        try:
            d = dt.datetime.strptime(t, fmt).date()
            if fmt == "%d/%m":
                d = d.replace(year=dt.date.today().year)
            return d
        except ValueError:
            pass
    return None


class TreasuryWindow(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app.root)
        self.app = app
        theme.style_window(self, "Trésorerie de faction", main=True)
        self.geometry("940x880")
        self.minsize(760, 640)
        self.protocol("WM_DELETE_WINDOW", self.close)
        _style_tree()
        self.week = week_of(dt.date.today())
        self.tcfg = app.config["treasury"]
        self.reader_stop: threading.Event | None = None
        self.reader_q: "queue.Queue[tuple]" = queue.Queue()
        self.engine = None
        self._open_data()
        self._build()
        self.refresh()
        self.after(10_000, self._auto_refresh)
        self.after(200, self._poll_reader)
        if self.tcfg.get("auto") and self.tcfg.get("zone"):
            self.after(500, self.start_reader)

    # ------------------------------------------------------------ données
    def _open_data(self):
        cfg = self.app.config
        self.t = Treasury(cfg.data_dir / "faction" / "tresorerie", cfg.player)

    def reload_data(self):
        self._open_data()
        self.refresh()

    def _auto_refresh(self):
        if not self.winfo_exists():
            return
        try:
            if self.t.refresh():
                self.refresh()
        except OSError:
            pass
        self.after(10_000, self._auto_refresh)

    # ------------------------------------------------------------ interface
    def _build(self):
        top = theme.panel(self)
        top.pack(fill="x", padx=12, pady=(12, 6))
        self.l_balance = theme.label(top, "", font=theme.FONT_T, fg=theme.ACCENT, bg=theme.PANEL)
        self.l_balance.grid(row=0, column=0, columnspan=4, sticky="w")
        self.l_flows = theme.label(top, "", muted=True, bg=theme.PANEL)
        self.l_flows.grid(row=3, column=0, columnspan=4, sticky="w", pady=(6, 0))
        nav = tk.Frame(top, bg=theme.PANEL)
        nav.grid(row=1, column=0, columnspan=4, sticky="w", pady=(8, 0))
        theme.button(nav, "◀", lambda: self.go(-1)).pack(side="left")
        self.l_week = theme.label(nav, "", font=theme.FONT_B, bg=theme.PANEL, width=34)
        self.l_week.pack(side="left", padx=6)
        theme.button(nav, "▶", lambda: self.go(1)).pack(side="left")
        theme.button(nav, "Cette semaine", self.this_week).pack(side="left", padx=8)
        due = tk.Frame(top, bg=theme.PANEL)
        due.grid(row=2, column=0, columnspan=4, sticky="w", pady=(8, 0))
        self.l_due = theme.label(due, "", bg=theme.PANEL)
        self.l_due.pack(side="left")
        theme.button(due, "Modifier", self.edit_due).pack(side="left", padx=8)

        game = theme.panel(self)
        game.pack(fill="x", padx=12, pady=6)
        theme.label(game, "Lecture de la banque de faction", font=theme.FONT_B, bg=theme.PANEL).grid(row=0, column=0, sticky="w")
        self.b_reader = theme.button(game, "Activer la lecture", self.toggle_reader, primary=True)
        self.b_reader.grid(row=0, column=1, padx=6)
        theme.button(game, "Choisir la zone…", self.pick_zone).grid(row=0, column=2, padx=6)
        theme.button(game, "Tester (3 s)", self.test_reader).grid(row=0, column=3)
        theme.button(game, "Repartir à zéro", self.reimport).grid(row=0, column=4, padx=6)
        self.l_reader = theme.label(game, "", muted=True, font=theme.FONT_S, bg=theme.PANEL, wraplength=880,
                                    justify="left")
        self.l_reader.grid(row=1, column=0, columnspan=5, sticky="w", pady=(4, 0))
        self._reader_info()

        body = tk.Frame(self, bg=theme.BG)
        body.pack(fill="both", expand=True, padx=12, pady=(4, 0))
        body.columnconfigure(0, weight=3)
        body.columnconfigure(1, weight=2)
        body.rowconfigure(1, weight=1)
        body.rowconfigure(3, weight=1)

        def section(row, col, title, cols, height, colspan=1):
            theme.label(body, title, font=theme.FONT_B).grid(row=row, column=col, columnspan=colspan, sticky="w",
                                                             pady=(6, 2), padx=(0 if col == 0 else 8, 0))
            tree = ttk.Treeview(body, columns=[c[0] for c in cols], show="headings", height=height)
            for cid, txt, w, anchor in cols:
                tree.heading(cid, text=txt)
                tree.column(cid, width=w, anchor=anchor, stretch=True)
            tree.tag_configure("doit", foreground=theme.BAD)
            tree.tag_configure("ok", foreground=theme.GOOD)
            tree.tag_configure("entree", foreground=theme.GOOD)
            tree.tag_configure("sortie", foreground=theme.BAD)
            tree.grid(row=row + 1, column=col, columnspan=colspan, sticky="nsew", padx=(0 if col == 0 else 8, 0))
            return tree

        # 1) la semaine affichée, par membre
        self.tree = section(0, 0, "Cette semaine, par membre", (
            ("membre", "Membre", 110, "w"), ("semaine", "Donné", 110, "e"),
            ("retire", "Retiré", 110, "e"), ("reste", "Reste à donner", 115, "e")), 7)
        self.tree.bind("<Double-1>", self._add_for_member)
        # 2) récap total, depuis le début
        self.recap = section(0, 1, "Récap total (depuis le début)", (
            ("membre", "Membre", 100, "w"), ("depose", "Déposé", 100, "e"),
            ("retire", "Retiré", 100, "e"), ("net", "Net", 95, "e")), 7)
        # 3) les mouvements de la semaine, ligne par ligne
        self.lines = section(2, 0, "Ajouts et retraits de la semaine, ligne par ligne", (
            ("date", "Date", 85, "w"), ("membre", "Membre", 130, "w"), ("ajout", "Ajout", 110, "e"),
            ("retrait", "Retrait", 110, "e"), ("comment", "Commentaire", 170, "w"), ("note", "Note", 150, "w"),
            ("par", "Saisi par", 90, "w")), 8, colspan=2)
        self.lines.tag_configure("faction", foreground=theme.ACCENT)
        self.lines.bind("<Double-1>", self._edit_comment)

        act = tk.Frame(self, bg=theme.BG)
        act.pack(fill="x", padx=12, pady=4)
        theme.button(act, "+ Entrée d'argent", lambda: MoveDialog(self, "entree"), primary=True
                     ).grid(row=0, column=0, sticky="ew", padx=(0, 6), pady=3)
        theme.button(act, "− Sortie d'argent", lambda: MoveDialog(self, "sortie")
                     ).grid(row=0, column=1, sticky="ew", padx=6, pady=3)
        theme.button(act, "Membres…", lambda: MembersWindow(self)).grid(row=0, column=2, sticky="ew", padx=6, pady=3)
        theme.button(act, "Historique", lambda: HistoryWindow(self)).grid(row=1, column=0, sticky="ew", padx=(0, 6), pady=3)
        theme.button(act, "Détail par semaine", lambda: MatrixWindow(self)
                     ).grid(row=1, column=1, sticky="ew", padx=6, pady=3)
        theme.button(act, "Exporter (CSV)", self.export).grid(row=1, column=2, sticky="ew", padx=6, pady=3)
        for i in range(3):
            act.columnconfigure(i, weight=1)
        theme.label(self, "Double-clic sur un membre pour ajouter un don, sur une ligne pour choisir son commentaire. « Reste à donner » = montants dus depuis "
                          "son arrivée jusqu'à la semaine affichée, moins ce qu'il a déposé et plus ce qu'il a retiré.",
                    muted=True, font=theme.FONT_S, wraplength=900, justify="left").pack(anchor="w", padx=12,
                                                                                       pady=(2, 10))

    def refresh(self):
        if not self.winfo_exists():
            return
        tin, tout = self.t.totals()
        self.l_balance.configure(text=f"Solde de la faction : {money(self.t.balance())}")
        self.l_flows.configure(text=f"Entrées : {money(tin)}   ·   Sorties / dépenses : − {money(tout)}   ·   "
                                    f"{len(self.t.moves)} mouvement(s) enregistrés")
        self.l_week.configure(text=week_label(self.week))
        self.l_due.configure(text=f"Montant dû par membre cette semaine : {money(self.t.due_for(self.week))}")
        rows = self.t.table(self.week)
        for tree in (self.tree, self.recap, self.lines):
            tree.delete(*tree.get_children())
        for r in rows:
            self.tree.insert("", "end", iid=r.name, tags=("doit" if r.remaining > 0 else "ok",),
                             values=(r.name, money(r.week_in) if r.week_in else "–",
                                     ("− " + money(r.week_out)) if r.week_out else "–", money(r.remaining)))
        for r in sorted(rows, key=lambda r: (-r.deposited, r.name.lower())):
            self.recap.insert("", "end", values=(r.name, money(r.deposited),
                                                 ("− " + money(r.withdrawn)) if r.withdrawn else "–", money(r.total)))
        week_moves = [m for m in self.t.moves if m.week == self.week]
        for m in sorted(week_moves, key=lambda m: (m.day, m.at), reverse=True):
            d = dt.date.fromisoformat(m.day).strftime("%d/%m/%Y")
            self.lines.insert("", "end", iid=m.id, tags=("faction" if m.for_faction else m.kind,), values=(
                d, m.member or "–", money(m.amount) if m.kind == "entree" else "",
                ("− " + money(m.amount)) if m.kind == "sortie" else "", m.comment, m.note, m.by))
        if not week_moves:
            self.lines.insert("", "end", values=("", "Aucun mouvement cette semaine", "", "", "", "", ""))
        for w in self.winfo_children():
            if isinstance(w, tk.Toplevel) and hasattr(w, "refresh"):
                w.refresh()

    def _edit_comment(self, e):
        mid = self.lines.identify_row(e.y)
        move = next((m for m in self.t.moves if m.id == mid), None)
        if move is not None:
            CommentDialog(self, move)

    def go(self, n):
        self.week = shift_week(self.week, n)
        self.refresh()

    def this_week(self):
        self.week = week_of(dt.date.today())
        self.refresh()

    def edit_due(self):
        cur = self.t.due_for(self.week)
        txt = simpledialog.askstring("Montant dû", f"Montant que chaque membre doit donner pour la\n"
                                                   f"{week_label(self.week).lower()} (vide = rien) :",
                                     parent=self, initialvalue=fmt_price(cur).replace(" ", "") if cur else "")
        if txt is None:
            return
        v = parse_price(txt)
        if txt.strip() and v is None:
            messagebox.showerror("Montant", "Montant invalide.", parent=self)
            return
        self.t.set_due(self.week, v)
        if v is not None and messagebox.askyesno(
                "Semaines suivantes", "Utiliser aussi ce montant pour les semaines suivantes qui n'en ont pas "
                                      "encore (jusqu'à 8 semaines) ?", parent=self):
            w = self.week
            for _ in range(8):
                w = shift_week(w, 1)
                if w not in self.t.dues:
                    self.t.set_due(w, v)
        self.refresh()

    def _add_for_member(self, e):
        name = self.tree.identify_row(e.y)
        if name:
            MoveDialog(self, "entree", member=name)

    def export(self):
        path = filedialog.asksaveasfilename(parent=self, defaultextension=".csv",
                                            initialfile=f"tresorerie_{self.week}.csv",
                                            filetypes=[("CSV (Excel)", "*.csv")])
        if path:
            self.t.export_csv(path, self.week)

    def members(self) -> list[str]:
        return sorted({r.name for r in self.t.table(self.week)}, key=str.lower)

    # ------------------------------------------------------------ lecture en jeu
    def _reader_info(self, extra: str = ""):
        if not self.tcfg.get("zone"):
            txt = ("Ouvre la banque de faction en jeu, puis « Choisir la zone… » autour des lignes de "
                   "l'historique des transactions.")
        elif self.reader_stop is not None:
            txt = ("● Lecture active : quand tu ouvres la banque en jeu, les nouvelles lignes de l'historique "
                   "sont ajoutées toutes seules.")
        else:
            txt = "Lecture coupée."
        self.l_reader.configure(text=txt + (("\n" + extra) if extra else ""))
        self.b_reader.configure(text="Couper la lecture" if self.reader_stop is not None else "Activer la lecture")

    def pick_zone(self):
        self.iconify()

        def done(region):
            self.deiconify()
            if region:
                self.tcfg["zone"] = region
                self.app.config.save()
            self._reader_info()

        self.after(300, lambda: RegionSelector(self, done, ZONE_MSG))

    def _engine(self):
        if self.engine is None:
            cfg = self.app.config
            self.engine, err = ocr.make_engine(cfg["ocr_engine"], cfg["tesseract_path"])
            if self.engine is None:
                messagebox.showerror("Lecture", f"Lecture du texte impossible : {err}", parent=self)
        return self.engine

    def _read_zone(self, grabber):
        img = grabber.grab(self.tcfg["zone"])
        text = self.engine.read_text(preprocess_bank(img))
        return text, parse_bank_text(text), img

    def toggle_reader(self):
        if self.reader_stop is not None:
            self.stop_reader()
            self.tcfg["auto"] = False
        else:
            self.start_reader()
        self.app.config.save()

    def start_reader(self):
        if self.reader_stop is not None or not self.tcfg.get("zone") or self._engine() is None:
            self._reader_info()
            return
        self.tcfg["auto"] = True
        stop = self.reader_stop = threading.Event()

        def stable(a, b):
            """Deux lectures « pareilles », en tolérant une lettre mal lue (survol de la souris…)."""
            return bool(a) and b is not None and len(a) == len(b) and all(
                same_row(x.key, y.key) for x, y in zip(a, b))

        def work():
            g = None
            prev, unstable = None, 0
            while not stop.is_set():
                try:
                    if g is None:
                        g = ocr.Grabber()
                    if not winutil.game_active():
                        self.reader_q.put(("none", "en attente : Paladium n'est pas au premier plan"))
                        prev = None
                    else:
                        text, rows, _ = self._read_zone(g)
                        if not rows:
                            self.reader_q.put(("none", "aucune ligne lue (banque fermée ou zone mal placée ?)"))
                        elif stable(rows, prev):
                            unstable = 0
                            self.reader_q.put(("rows", rows))
                        else:
                            unstable += 1
                            if unstable == 6:
                                from .. import journal
                                journal.write("Banque : lectures instables", text)
                            self.reader_q.put(("idle", f"{len(rows)} ligne(s) lue(s), vérification…"))
                        prev = rows
                except Exception as e:  # la lecture ne doit jamais s'arrêter pour une erreur
                    from .. import journal
                    journal.write("Banque : erreur de lecture", repr(e))
                    self.reader_q.put(("err", str(e) or e.__class__.__name__))
                    try:
                        if g is not None:
                            g.close()
                    except Exception:
                        pass
                    g = None
                stop.wait(1.0)
            if g is not None:
                g.close()

        threading.Thread(target=work, daemon=True).start()
        self._reader_info()

    def stop_reader(self):
        if self.reader_stop is not None:
            self.reader_stop.set()
            self.reader_stop = None
        self._reader_info()

    def _poll_reader(self):
        if not self.winfo_exists():
            return
        try:
            self._poll_reader_once()
        except Exception:   # une erreur ne doit jamais arrêter la lecture
            import sys
            from .. import journal
            journal.exception("Banque : erreur à l'import", *sys.exc_info())
            self._session = []
            self._reader_info("⚠ erreur à l'import (notée dans donnees\\journal.txt), on continue…")
        self.after(500, self._poll_reader)

    def _poll_reader_once(self):
        rows, status = None, None
        while True:
            try:
                kind, val = self.reader_q.get_nowait()
            except queue.Empty:
                break
            if kind == "rows":
                self._session = stitch(getattr(self, "_session", []), val)
                rows = self._session
            elif kind == "none":       # banque fermée : la prochaine ouverture repart d'un nouvel écran
                self._session = []
                status = val
            elif kind == "err":
                status = "⚠ " + val
            else:
                status = val
        if rows is not None:
            status = self._import(rows)
        if status is not None and self.reader_stop is not None:
            self._reader_info(f"Dernière lecture à {dt.datetime.now():%H:%M:%S} : {status}"
                              + (f"\n{self._last_added}" if getattr(self, "_last_added", "") else ""))

    def _import(self, rows) -> str:
        self.t.refresh()   # récupère d'abord ce que les coéquipiers ont déjà importé
        res = new_rows(self.t.bank_known, rows)
        if res is None:
            if not getattr(self, "_logged_mismatch", False):
                from .. import journal
                fmt = lambda k: f"{k[0]} {k[1]} {k[2]:+.2f}"  # noqa: E731
                journal.write("Banque : lignes non raccordées",
                              "Déjà importées (les plus récentes) :\n" + "\n".join(fmt(k) for k in self.t.bank_known[:12])
                              + "\nVues à l'écran :\n" + "\n".join(fmt(r.key) for r in rows[:12]))
                self._logged_mismatch = True
            return (f"{len(rows)} ligne(s) vue(s) depuis l'ouverture de la banque, mais elles ne se raccordent pas "
                    "encore à l'historique déjà importé. Fais défiler doucement vers le bas jusqu'aux lignes déjà "
                    "importées (elles seront alors toutes ajoutées), ou clique sur « Repartir à zéro ».")
        self._logged_mismatch = False
        top, older = res
        n = self.t.import_bank(top, older)
        if n:
            self.refresh()
            self._last_added = f"{n} ligne(s) ajoutée(s) à {dt.datetime.now():%H:%M}"
            return f"{n} nouvelle(s) ligne(s) ajoutée(s)"
        return f"{len(rows)} ligne(s) lue(s), déjà toutes importées"

    def reimport(self):
        choice = messagebox.askyesnocancel(
            "Repartir à zéro",
            "OUI : tout effacer et repartir complètement à zéro, pour toute l'équipe "
            "(entrées, sorties, membres, montants dus, commentaires). Les lignes de la banque seront relues "
            "dès que tu ouvres la banque en jeu.\n\n"
            "NON : oublier seulement l'historique importé depuis la banque et le relire (les entrées / sorties "
            "saisies à la main, les membres et les montants dus restent).\n\n"
            "Annuler : ne rien changer.", parent=self)
        if choice is None:
            return
        if choice:
            if not messagebox.askyesno("Tout effacer", "Sûr ? Tout sera effacé pour toute l'équipe, "
                                                       "sans retour possible.", parent=self, icon="warning"):
                return
            self.t.wipe()
        else:
            self.t.reset_bank(keep_comments=False)
        self._session = []
        self._last_added = ""
        self.refresh()
        if self.reader_stop is None:
            self.start_reader()
        self._reader_info("Remis à zéro. Ouvre la banque en jeu, en haut de la liste, puis descends un cran de "
                          "molette toutes les 2 secondes jusqu'en bas.")

    def test_reader(self):
        if not self.tcfg.get("zone"):
            self.pick_zone()
            return
        if self._engine() is None:
            return
        self._reader_info("Test dans 3 s : mets Paladium au premier plan, banque de faction ouverte…")

        def run():
            from PIL import ImageTk
            g = ocr.Grabber()
            try:
                text, rows, img = self._read_zone(g)
            finally:
                g.close()
            win = tk.Toplevel(self)
            theme.style_window(win, "Test de lecture de la banque")
            im = img.copy()
            im.thumbnail((700, 300))
            win._ph = ImageTk.PhotoImage(im)
            tk.Label(win, image=win._ph, bg=theme.PANEL).pack(padx=10, pady=10)
            t = tk.Text(win, height=8, width=80, bg=theme.PANEL, fg=theme.FG, font=theme.MONO, relief="flat")
            t.insert("1.0", text.strip() or "(aucun texte lu)")
            t.pack(padx=10)
            if rows:
                msg = f"✔ {len(rows)} ligne(s) reconnue(s) (test : rien n'est enregistré) :\n" + "\n".join(
                    f"{r.person}  {dt.date.fromisoformat(r.day).strftime('%d/%m/%Y')}  "
                    f"{'+' if r.amount > 0 else '−'}{money(abs(r.amount))}" for r in rows)
                theme.label(win, msg, fg=theme.GOOD, font=theme.FONT_B, justify="left").pack(anchor="w", padx=10, pady=8)
            else:
                theme.label(win, "✘ Aucune ligne reconnue. Vérifie que la zone entoure bien les lignes de "
                                 "l'historique, ou envoie-moi une capture de cette fenêtre.", fg=theme.BAD,
                            wraplength=680, justify="left").pack(anchor="w", padx=10, pady=8)
            self._reader_info()

        self.after(3000, run)

    def shutdown(self):
        self.stop_reader()

    def close(self):
        self.shutdown()
        self.destroy()


class MoveDialog(tk.Toplevel):
    def __init__(self, owner: TreasuryWindow, kind: str, member: str = ""):
        super().__init__(owner)
        self.owner, self.kind = owner, kind
        theme.style_window(self, "Entrée d'argent" if kind == "entree" else "Sortie d'argent")
        self.transient(owner)
        p = theme.panel(self)
        p.pack(fill="both", expand=True, padx=12, pady=12)
        self.v_member = tk.StringVar(value=member)
        self.v_amount = tk.StringVar()
        self.v_day = tk.StringVar(value=dt.date.today().strftime("%d/%m/%Y"))
        self.v_note = tk.StringVar()
        lbl_member = "Membre qui donne" if kind == "entree" else "Retiré par (optionnel)"
        theme.label(p, lbl_member, bg=theme.PANEL).grid(row=0, column=0, sticky="w", pady=3)
        cb = ttk.Combobox(p, textvariable=self.v_member, values=owner.members(), width=24)
        cb.grid(row=0, column=1, sticky="w")
        theme.label(p, "Montant ($)", bg=theme.PANEL).grid(row=1, column=0, sticky="w", pady=3)
        e_amount = theme.entry(p, self.v_amount, 14)
        e_amount.grid(row=1, column=1, sticky="w")
        theme.label(p, "Date (jj/mm/aaaa)", bg=theme.PANEL).grid(row=2, column=0, sticky="w", pady=3)
        theme.entry(p, self.v_day, 14).grid(row=2, column=1, sticky="w")
        theme.label(p, "Motif / note" if kind == "sortie" else "Note (optionnel)", bg=theme.PANEL
                    ).grid(row=3, column=0, sticky="w", pady=3)
        theme.entry(p, self.v_note, 30).grid(row=3, column=1, sticky="w")
        self.v_comment = tk.StringVar()
        theme.label(p, "Commentaire", bg=theme.PANEL).grid(row=4, column=0, sticky="w", pady=3)
        ttk.Combobox(p, textvariable=self.v_comment, values=owner.t.comments(), width=28).grid(row=4, column=1,
                                                                                             sticky="w")
        bar = tk.Frame(self, bg=theme.BG)
        bar.pack(fill="x", padx=12, pady=(0, 12))
        theme.button(bar, "Enregistrer", self.ok, primary=True).pack(side="right")
        theme.button(bar, "Annuler", self.destroy).pack(side="right", padx=6)
        self.bind("<Return>", lambda e: self.ok())
        (e_amount if member else cb).focus_set()

    def ok(self):
        amount = parse_price(self.v_amount.get())
        day = parse_day(self.v_day.get())
        if not amount:
            messagebox.showerror("Montant", "Indique un montant positif (ex. 1500 ou 1 500,50).", parent=self)
            return
        if day is None:
            messagebox.showerror("Date", "Date invalide (format jj/mm/aaaa).", parent=self)
            return
        member = self.v_member.get().strip()
        known = self.owner.t.member_key(member)
        try:
            self.owner.t.add(self.kind, amount, known or member, self.v_note.get(), day, self.v_comment.get())
        except ValueError as e:
            messagebox.showerror("Saisie", str(e), parent=self)
            return
        self.owner.refresh()
        self.destroy()


class CommentDialog(tk.Toplevel):
    """Choisir le commentaire d'une ligne (liste déroulante, on peut aussi en taper un nouveau)."""

    def __init__(self, owner: "TreasuryWindow", move):
        super().__init__(owner)
        self.owner, self.move = owner, move
        theme.style_window(self, "Commentaire")
        p = theme.panel(self)
        p.pack(fill="both", expand=True, padx=12, pady=12)
        sign = "+" if move.kind == "entree" else "−"
        theme.label(p, f"{dt.date.fromisoformat(move.day).strftime('%d/%m/%Y')}  ·  {move.member or '–'}  ·  "
                       f"{sign} {money(move.amount)}", font=theme.FONT_B, bg=theme.PANEL).pack(anchor="w")
        self.v = tk.StringVar(value=move.comment)
        cb = ttk.Combobox(p, textvariable=self.v, values=owner.t.comments(), width=32)
        cb.pack(anchor="w", pady=8)
        theme.label(p, "« Amélioration faction » sur un retrait : il n'est pas compté contre le membre "
                       "(ni dans « Cette semaine », ni dans le récap total).", muted=True, font=theme.FONT_S,
                    bg=theme.PANEL, wraplength=320, justify="left").pack(anchor="w")
        bar = tk.Frame(self, bg=theme.BG)
        bar.pack(fill="x", padx=12, pady=(0, 12))
        theme.button(bar, "Enregistrer", self.ok, primary=True).pack(side="right")
        theme.button(bar, "Annuler", self.destroy).pack(side="right", padx=6)
        self.bind("<Return>", lambda e: self.ok())
        cb.focus_set()

    def ok(self):
        self.owner.t.set_comment(self.move.id, self.v.get())
        self.owner.refresh()
        self.destroy()


class HistoryWindow(tk.Toplevel):
    def __init__(self, owner: TreasuryWindow):
        super().__init__(owner)
        self.owner = owner
        theme.style_window(self, "Historique des mouvements")
        self.geometry("760x460")
        self.tree = ttk.Treeview(self, columns=("date", "type", "membre", "montant", "note", "par"),
                                 show="headings")
        for col, txt, w, anchor in (("date", "Date", 90, "w"), ("type", "Type", 70, "w"),
                                    ("membre", "Membre", 130, "w"), ("montant", "Montant", 110, "e"),
                                    ("note", "Note", 220, "w"), ("par", "Saisi par", 100, "w")):
            self.tree.heading(col, text=txt)
            self.tree.column(col, width=w, anchor=anchor)
        self.tree.tag_configure("entree", foreground=theme.GOOD)
        self.tree.tag_configure("sortie", foreground=theme.BAD)
        self.tree.pack(fill="both", expand=True, padx=10, pady=10)
        bar = tk.Frame(self, bg=theme.BG)
        bar.pack(fill="x", padx=10, pady=(0, 10))
        theme.button(bar, "Supprimer la ligne", self.delete).pack(side="left")
        self.refresh()

    def refresh(self):
        self.tree.delete(*self.tree.get_children())
        for m in reversed(self.owner.t.moves):
            d = dt.date.fromisoformat(m.day).strftime("%d/%m/%Y")
            sign = "" if m.kind == "entree" else "− "
            self.tree.insert("", "end", iid=m.id, tags=(m.kind,),
                             values=(d, "Entrée" if m.kind == "entree" else "Sortie", m.member,
                                     sign + money(m.amount), m.note, m.by))

    def delete(self):
        sel = self.tree.selection()
        if sel and messagebox.askyesno("Supprimer", f"Supprimer {len(sel)} mouvement(s) ? "
                                                    "(supprimé aussi pour toute l'équipe)", parent=self):
            for mid in sel:
                self.owner.t.delete(mid)
            self.owner.refresh()


class MatrixWindow(tk.Toplevel):
    """Un tableau membre × semaine (8 dernières semaines jusqu'à la semaine affichée)."""

    def __init__(self, owner: TreasuryWindow):
        super().__init__(owner)
        self.owner = owner
        theme.style_window(self, "Dons par semaine")
        self.geometry("900x420")
        self.frame = tk.Frame(self, bg=theme.BG)
        self.frame.pack(fill="both", expand=True, padx=10, pady=10)
        self.refresh()

    def refresh(self):
        for w in self.frame.winfo_children():
            w.destroy()
        last = self.owner.week
        weeks = [shift_week(last, -i) for i in range(7, -1, -1)]
        _, mat = self.owner.t.weekly_matrix()
        cols = ["membre"] + weeks + ["total"]
        tree = ttk.Treeview(self.frame, columns=cols, show="headings")
        tree.heading("membre", text="Membre")
        tree.column("membre", width=140, anchor="w")
        for w in weeks:
            d = dt.date.fromisoformat(w)
            tree.heading(w, text=f"{d.strftime('%d/%m')} (dû {fmt_price(self.owner.t.due_for(w))})")
            tree.column(w, width=90, anchor="e")
        tree.heading("total", text="Total (8 sem.)")
        tree.column("total", width=100, anchor="e")
        for name in sorted(mat, key=str.lower):
            row = mat[name]
            vals = [row.get(w, 0.0) for w in weeks]
            tree.insert("", "end", values=[name] + [fmt_price(v) if v else "–" for v in vals] + [fmt_price(sum(vals))])
        tree.pack(fill="both", expand=True)


class MembersWindow(tk.Toplevel):
    def __init__(self, owner: TreasuryWindow):
        super().__init__(owner)
        self.owner = owner
        theme.style_window(self, "Membres de la faction")
        self.geometry("460x420")
        theme.label(self, "Un membre doit les cotisations à partir de sa semaine d'arrivée.",
                    muted=True, font=theme.FONT_S).pack(anchor="w", padx=10, pady=(10, 4))
        self.tree = ttk.Treeview(self, columns=("nom", "depuis"), show="headings")
        self.tree.heading("nom", text="Membre")
        self.tree.heading("depuis", text="Arrivé la semaine du")
        self.tree.column("nom", width=200)
        self.tree.column("depuis", width=180, anchor="center")
        self.tree.pack(fill="both", expand=True, padx=10)
        bar = tk.Frame(self, bg=theme.BG)
        bar.pack(fill="x", padx=10, pady=10)
        theme.button(bar, "Ajouter", self.add, primary=True).pack(side="left")
        theme.button(bar, "Changer l'arrivée", self.change).pack(side="left", padx=6)
        theme.button(bar, "Retirer", self.remove).pack(side="left")
        self.refresh()

    def refresh(self):
        self.tree.delete(*self.tree.get_children())
        for n, e in sorted(self.owner.t.members.items(), key=lambda x: x[0].lower()):
            since = e.get("since") or ""
            label = dt.date.fromisoformat(since).strftime("%d/%m/%Y") if since else "?"
            self.tree.insert("", "end", iid=n, values=(n, label))

    def _ask_week(self, initial: str) -> str | None:
        txt = simpledialog.askstring("Arrivée", "Date d'arrivée dans la faction (jj/mm/aaaa) :", parent=self,
                                     initialvalue=dt.date.fromisoformat(initial).strftime("%d/%m/%Y"))
        if txt is None:
            return None
        d = parse_day(txt)
        if d is None:
            messagebox.showerror("Date", "Date invalide.", parent=self)
            return None
        return week_of(d)

    def add(self):
        name = simpledialog.askstring("Nouveau membre", "Pseudo du membre :", parent=self)
        if not name or not name.strip():
            return
        week = self._ask_week(self.owner.week)
        if week:
            self.owner.t.set_member(name, week)
            self.owner.refresh()

    def change(self):
        for n in self.tree.selection():
            week = self._ask_week(self.owner.t.members[n].get("since") or self.owner.week)
            if week:
                self.owner.t.set_member(n, week)
        self.owner.refresh()

    def remove(self):
        sel = self.tree.selection()
        if sel and messagebox.askyesno("Retirer", "Retirer ces membres de la liste ? (leurs dons restent "
                                                  "dans l'historique)", parent=self):
            for n in sel:
                self.owner.t.remove_member(n)
            self.owner.refresh()
