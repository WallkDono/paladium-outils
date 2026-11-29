"""Module « Valeur d'inventaire » : calcule ce que vaut un coffre / inventaire aux prix de l'admin shop."""
from __future__ import annotations

import queue
import threading
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

import time

from .. import ocr, shopreader, theme, winutil
from ..inventory import (DigitLibrary, IconLibrary, PriceBook, fmt_price, parse_price, scan,
                         summarize, total)
from .chunk_tracker import RegionSelector

ID = "inventory_value"
NAME = "Valeur d'inventaire"
DESCRIPTION = "Calcule le prix d'un coffre ou de ton inventaire avec les prix de l'admin shop."
ICON = "$"
READY = True

ZONE_HELP = ("Trace le rectangle EXACTEMENT autour des cases : du coin haut-gauche de la 1re case "
             "au coin bas-droit de la dernière — Échap pour annuler")


def open(app):  # noqa: A001
    return InventoryWindow(app)


def _style_tree():
    st = ttk.Style()
    try:
        st.theme_use("clam")
    except tk.TclError:
        pass
    st.configure("Treeview", background=theme.PANEL, fieldbackground=theme.PANEL, foreground=theme.FG,
                 rowheight=24, borderwidth=0, font=theme.FONT)
    st.configure("Treeview.Heading", background=theme.PANEL_HI, foreground=theme.FG, font=theme.FONT_B,
                 relief="flat")
    st.map("Treeview", background=[("selected", "#3a4458")])
    st.configure("TNotebook", background=theme.BG, borderwidth=0)
    st.configure("TNotebook.Tab", background=theme.PANEL, foreground=theme.FG, padding=(14, 6))
    st.map("TNotebook.Tab", background=[("selected", theme.PANEL_HI)])


class InventoryWindow(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app.root)
        self.app = app
        theme.style_window(self, "Valeur d'inventaire", main=True)
        self.geometry("700x660")
        self.minsize(560, 520)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self._open_data()
        self.engine, self.engine_error = ocr.make_engine(app.config["ocr_engine"], app.config["tesseract_path"])
        self.quantities: dict[str, int] = {}
        self.last_scan = None
        self.unknown = 0
        self.results_q: "queue.Queue" = queue.Queue()
        self.scan_win = None
        _style_tree()
        self._build()
        self.shop_thread = None
        self.shop_q: "queue.Queue" = queue.Queue()
        self.hotkeys = winutil.HotkeyThread({"scan": self.icfg["hotkey"], "shop": self.icfg["shop_hotkey"]})
        self.hotkeys.start()
        self.hotkeys.wait_ready()
        self.after(150, self._poll)
        self.after(15_000, self._refresh_team)
        self.refresh_calc()
        self.refresh_prices()

    @property
    def icfg(self) -> dict:
        return self.app.config["inventory"]

    # ------------------------------------------------------------ interface
    def _build(self):
        top = theme.panel(self)
        top.pack(fill="x", padx=12, pady=(12, 6))
        theme.label(top, "Zone", bg=theme.PANEL).grid(row=0, column=0, sticky="w")
        zones = sorted(set(self.icfg["zones"]) | {"Coffre", "Grand coffre", "Inventaire"})
        self.v_zone = tk.StringVar(value=self.icfg.get("zone", "Coffre"))
        ttk.Combobox(top, textvariable=self.v_zone, values=zones, width=16).grid(row=1, column=0, sticky="w")
        theme.button(top, "Choisir les cases…", self.pick_zone).grid(row=1, column=1, padx=8)
        theme.button(top, f"Scanner dans {self.icfg['delay_s']} s", self.scan_later, primary=True
                     ).grid(row=1, column=2)
        theme.button(top, "Voir le scan", self.open_scan).grid(row=1, column=3, padx=(8, 0))
        self.l_zone = theme.label(top, "", muted=True, bg=theme.PANEL, font=theme.FONT_S)
        self.l_zone.grid(row=2, column=0, columnspan=4, sticky="w", pady=(6, 0))
        self.v_zone.trace_add("write", lambda *a: self._zone_info())
        self._zone_info()

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=12, pady=6)

        # ---- onglet calcul
        calc = tk.Frame(nb, bg=theme.BG)
        nb.add(calc, text="Calcul")
        self.tree = ttk.Treeview(calc, columns=("item", "qte", "prix", "total"), show="headings", height=10)
        for col, txt, w, anchor in (("item", "Item", 220, "w"), ("qte", "Quantité", 80, "e"),
                                    ("prix", "Prix unité", 90, "e"), ("total", "Sous-total", 110, "e")):
            self.tree.heading(col, text=txt)
            self.tree.column(col, width=w, anchor=anchor)
        self.tree.pack(fill="both", expand=True, pady=(8, 4))
        self.tree.bind("<Double-1>", self._edit_qty)
        add = tk.Frame(calc, bg=theme.BG)
        add.pack(fill="x", pady=4)
        self.v_add_item = tk.StringVar()
        self.v_add_qty = tk.StringVar(value="64")
        self.cb_add = ttk.Combobox(add, textvariable=self.v_add_item, values=self.book.items(), width=26)
        self.cb_add.pack(side="left")
        theme.entry(add, self.v_add_qty, 6).pack(side="left", padx=6)
        theme.button(add, "Ajouter", self.add_manual).pack(side="left")
        theme.button(add, "Retirer la ligne", self.remove_line).pack(side="left", padx=6)
        theme.button(add, "Tout vider", self.clear_calc).pack(side="right")
        self.l_total = theme.label(calc, "", font=theme.FONT_T, fg=theme.ACCENT)
        self.l_total.pack(anchor="e", pady=(8, 0))
        self.l_warn = theme.label(calc, "", muted=True, font=theme.FONT_S, wraplength=580, justify="left")
        self.l_warn.pack(anchor="w", pady=(2, 4))

        # ---- onglet prix
        prices = tk.Frame(nb, bg=theme.BG)
        nb.add(prices, text="Prix de l'admin shop")
        theme.label(prices, "Double-clic pour changer un prix (à l'unité). « ? » = prix inconnu, non compté.",
                    muted=True, font=theme.FONT_S).pack(anchor="w", pady=(8, 4))
        self.ptree = ttk.Treeview(prices, columns=("item", "prix", "maj", "icone"), show="headings", height=12)
        for col, txt, w, anchor in (("item", "Item", 220, "w"), ("prix", "Prix unité", 90, "e"),
                                    ("maj", "Mis à jour", 130, "center"), ("icone", "Icône", 60, "center")):
            self.ptree.heading(col, text=txt)
            self.ptree.column(col, width=w, anchor=anchor)
        self.ptree.pack(fill="both", expand=True)
        self.ptree.bind("<Double-1>", self._edit_price)
        pb = tk.Frame(prices, bg=theme.BG)
        pb.pack(fill="x", pady=6)
        theme.button(pb, "Nouvel item", self.new_item).pack(side="left")
        theme.button(pb, "Supprimer l'item", self.del_item).pack(side="left", padx=6)
        theme.button(pb, "Oublier son icône", self.forget_icon).pack(side="left")
        theme.button(pb, "Remettre les prix d'origine", self.reset_prices).pack(side="right")

        self._build_shop_tab(nb)

        foot = tk.Frame(self, bg=theme.BG)
        foot.pack(fill="x", padx=12, pady=(0, 10))
        theme.label(foot, f"Raccourci en jeu : {self.icfg['hotkey']} = scanner la zone choisie (inventaire ouvert)",
                    muted=True, font=theme.FONT_S).pack(side="left")

    def _zone_info(self):
        z = self.icfg["zones"].get(self.v_zone.get())
        if z:
            self.l_zone.configure(text=f"Zone « {self.v_zone.get()} » : {z['width']}×{z['height']} px "
                                       f"à ({z['left']}, {z['top']})")
        else:
            self.l_zone.configure(text=f"Zone « {self.v_zone.get()} » pas encore choisie : ouvre le coffre en jeu "
                                       "puis clique sur « Choisir les cases… ».")

    # ------------------------------------------------------------ zone & scan
    def pick_zone(self):
        name = self.v_zone.get().strip() or "Coffre"
        self.iconify()

        def done(region):
            self.deiconify()
            if region:
                self.icfg["zones"][name] = region
                self.icfg["zone"] = name
                self.app.config.save()
                self._zone_info()

        self.after(400, lambda: RegionSelector(self, done, ZONE_HELP))

    def scan_later(self):
        if not self._zone():
            return
        d = int(self.icfg.get("delay_s", 3))
        self.l_warn.configure(text=f"Scan dans {d} s : mets Minecraft au premier plan avec le coffre ouvert, "
                                   "souris en dehors des cases.")
        self.after(d * 1000, self.scan_now)

    def _zone(self):
        z = self.icfg["zones"].get(self.v_zone.get())
        if not z:
            messagebox.showinfo("Zone", "Choisis d'abord les cases du coffre (bouton « Choisir les cases… »).",
                                parent=self)
        return z

    def scan_now(self):
        z = self.icfg["zones"].get(self.v_zone.get())
        if not z:
            return
        if not winutil.game_active():
            self.l_warn.configure(text="Scan annulé : Paladium n'était pas au premier plan. Recommence et "
                                       "clique dans le jeu pendant le compte à rebours.")
            return
        self.icfg["zone"] = self.v_zone.get()
        self.l_warn.configure(text="Scan en cours…")

        def work():
            try:
                g = ocr.Grabber()
                try:
                    img = g.grab(z)
                finally:
                    g.close()
                res = scan(img, self.engine, self.lib, self.digits)
                self.results_q.put(("ok", img, res))
            except Exception as e:
                self.results_q.put(("err", str(e), None))

        threading.Thread(target=work, daemon=True).start()

    def _poll(self):
        if not self.winfo_exists():
            return
        try:
            while True:
                kind, a, b = self.results_q.get_nowait()
                if kind == "ok":
                    self.last_scan = (a, b)
                    self.apply_scan()
                    if self.unknown:
                        self.open_scan()
                else:
                    self.l_warn.configure(text="Erreur pendant le scan : " + a)
        except queue.Empty:
            pass
        try:
            while True:
                ev = self.hotkeys.events.get_nowait()
                if ev == "scan":
                    self.scan_now()
                elif ev == "shop":
                    self.toggle_shop()
        except queue.Empty:
            pass
        self._poll_shop()
        self.after(150, self._poll)

    def apply_scan(self):
        if not self.last_scan:
            return
        _, res = self.last_scan
        self.quantities, self.unknown = summarize(res)
        self.refresh_calc()
        if self.scan_win and self.scan_win.winfo_exists():
            self.scan_win.redraw()

    def open_scan(self):
        if not self.last_scan:
            messagebox.showinfo("Scan", "Aucun scan pour l'instant.", parent=self)
            return
        if self.scan_win and self.scan_win.winfo_exists():
            self.scan_win.redraw()
            self.scan_win.lift()
            return
        self.scan_win = ScanWindow(self)

    # ------------------------------------------------------------ calcul
    def refresh_calc(self):
        self.tree.delete(*self.tree.get_children())
        for item in sorted(self.quantities, key=lambda s: s.lower()):
            q = self.quantities[item]
            p = self.book.get(item)
            sub = "?" if p is None else fmt_price(p * q)
            self.tree.insert("", "end", iid=item, values=(item, q, fmt_price(p), sub))
        s, missing = total(self.quantities, self.book)
        self.l_total.configure(text=f"Total : {fmt_price(s)} $")
        warn = []
        if self.unknown:
            warn.append(f"⚠ {self.unknown} case(s) non reconnue(s) : clique sur « Voir le scan » et indique "
                        "quel item c'est (une seule fois par item, l'app s'en souviendra).")
        if missing:
            warn.append("⚠ Prix manquant (non compté) : " + ", ".join(missing))
        res = self.last_scan[1] if self.last_scan else []
        unread = sum(1 for r in res if not r.empty and r.item and r.count is None)
        unsure = sum(1 for r in res if not r.empty and r.item and r.count_src == "ocr")
        if unread:
            warn.append(f"⚠ {unread} quantité(s) illisible(s), comptée(s) comme 1 : corrige dans « Voir le scan ».")
        if unsure:
            warn.append(f"ℹ {unsure} quantité(s) à vérifier (marquées ~ dans « Voir le scan »). Chaque correction "
                        "apprend les chiffres : la lecture devient exacte après quelques scans.")
        self.l_warn.configure(text="\n".join(warn))

    def _edit_qty(self, e):
        item = self.tree.identify_row(e.y)
        if not item:
            return
        v = simpledialog.askinteger("Quantité", f"Quantité de {item} :", parent=self,
                                    initialvalue=self.quantities.get(item, 0), minvalue=0)
        if v is not None:
            if v == 0:
                self.quantities.pop(item, None)
            else:
                self.quantities[item] = v
            self.refresh_calc()

    def add_manual(self):
        item = self.v_add_item.get().strip()
        try:
            q = int(self.v_add_qty.get())
        except ValueError:
            return
        if not item or q <= 0:
            return
        if item not in self.book.prices:
            p = simpledialog.askstring("Nouvel item", f"Prix à l'unité de « {item} » (vide si inconnu) :",
                                       parent=self)
            self.book.set(item, parse_price(p or ""))
            self.refresh_prices()
        self.quantities[item] = self.quantities.get(item, 0) + q
        self.refresh_calc()

    def remove_line(self):
        for iid in self.tree.selection():
            self.quantities.pop(iid, None)
        self.refresh_calc()

    def clear_calc(self):
        self.quantities.clear()
        self.unknown = 0
        self.last_scan = None
        self.refresh_calc()

    # ------------------------------------------------------------ prix
    def refresh_prices(self):
        known = self.lib.known_items()
        self.ptree.delete(*self.ptree.get_children())
        for item in self.book.items():
            self.ptree.insert("", "end", iid=item,
                              values=(item, fmt_price(self.book.get(item)), self.book.updated_text(item),
                                      "✔" if item in known else ""))
        self.cb_add.configure(values=self.book.items())

    def _edit_price(self, e):
        item = self.ptree.identify_row(e.y)
        if not item:
            return
        cur = self.book.get(item)
        txt = simpledialog.askstring("Prix", f"Prix à l'unité de « {item} » (vide = inconnu) :", parent=self,
                                     initialvalue="" if cur is None else str(cur).replace(".", ","))
        if txt is not None:
            self.book.set(item, parse_price(txt))
            self.refresh_prices()
            self.refresh_calc()

    def new_item(self):
        name = simpledialog.askstring("Nouvel item", "Nom de l'item :", parent=self)
        if not name or not name.strip():
            return
        txt = simpledialog.askstring("Prix", f"Prix à l'unité de « {name.strip()} » (vide = inconnu) :",
                                     parent=self)
        self.book.set(name.strip(), parse_price(txt or ""))
        self.refresh_prices()

    def del_item(self):
        for iid in self.ptree.selection():
            if messagebox.askyesno("Supprimer", f"Supprimer « {iid} » de la liste des prix ?", parent=self):
                self.book.remove(iid)
                self.lib.forget(iid)
        self.refresh_prices()
        self.refresh_calc()

    def forget_icon(self):
        for iid in self.ptree.selection():
            self.lib.forget(iid)
        self.refresh_prices()

    def reset_prices(self):
        if messagebox.askyesno("Prix d'origine", "Remettre tous les prix de la liste d'origine ? "
                                                 "(les items ajoutés sont gardés ; ça change aussi les prix "
                                                 "de ton équipe)", parent=self):
            self.book.reset_defaults()
            self.refresh_prices()
            self.refresh_calc()

    # ------------------------------------------------------------ données (partagées ou non)
    def _open_data(self):
        cfg = self.app.config
        base = cfg.data_dir / "inventaire"
        legacy = cfg.local_dir / "inventaire"   # fichiers de la version précédente
        self.book = PriceBook(base / "prix", cfg.player, legacy / "prix.json")
        self.lib = IconLibrary(base / "icones", cfg.player, legacy / "icones.json")
        self.digits = DigitLibrary(base / "chiffres", cfg.player, legacy / "chiffres.json")

    def reload_data(self):
        """Appelé quand le pseudo ou le dossier partagé change."""
        self._open_data()
        self.refresh_prices()
        self.refresh_calc()

    def _refresh_team(self):
        if not self.winfo_exists():
            return
        try:
            if self.book.refresh():
                self.refresh_prices()
                self.refresh_calc()
            self.lib.refresh()
            self.digits.refresh()
        except OSError:
            pass
        self.after(15_000, self._refresh_team)

    # ------------------------------------------------------------ fermeture
    # ------------------------------------------------------------ lecture des prix dans le shop
    def _build_shop_tab(self, nb):
        tab = tk.Frame(nb, bg=theme.BG)
        nb.add(tab, text="Prix depuis le shop")
        theme.label(tab, "Active la lecture, ouvre l'admin shop en jeu et clique sur les items : juste après "
                         "chaque clic, l'app lit le nom et le prix affichés et met ta liste à jour toute seule.",
                    muted=True, font=theme.FONT_S, wraplength=640, justify="left").pack(anchor="w", pady=(8, 6))
        row = tk.Frame(tab, bg=theme.BG)
        row.pack(fill="x")
        self.b_shop = theme.button(row, "Activer la lecture", self.toggle_shop, primary=True, width=18)
        self.b_shop.pack(side="left")
        theme.button(row, "Tester (3 s)", self.test_shop).pack(side="left", padx=8)
        theme.label(row, f"Raccourci en jeu : {self.icfg['shop_hotkey']}", muted=True,
                    font=theme.FONT_S).pack(side="left", padx=8)

        opt = theme.panel(tab)
        opt.pack(fill="x", pady=8)
        theme.label(opt, "Prix à garder", bg=theme.PANEL).grid(row=0, column=0, sticky="w")
        self.v_which = tk.StringVar(value=self.icfg["shop_price"])
        for i, (val, txt) in enumerate((("vente", "Prix de vente (ce que le shop te donne)"),
                                        ("achat", "Prix d'achat"))):
            tk.Radiobutton(opt, text=txt, value=val, variable=self.v_which, bg=theme.PANEL, fg=theme.FG,
                           selectcolor=theme.PANEL_HI, activebackground=theme.PANEL, font=theme.FONT_S,
                           command=self._shop_opts).grid(row=0, column=1 + i, sticky="w", padx=6)
        theme.label(opt, "Où lire", bg=theme.PANEL).grid(row=1, column=0, sticky="w", pady=(6, 0))
        self.v_mode = tk.StringVar(value=self.icfg["shop_mode"])
        modes = (("clic", "Après un clic sur l'item"), ("souris", "Infobulle au survol"),
                 ("zone", "Zone fixe en continu"))
        for i, (val, txt) in enumerate(modes):
            tk.Radiobutton(opt, text=txt, value=val, variable=self.v_mode, bg=theme.PANEL, fg=theme.FG,
                           selectcolor=theme.PANEL_HI, activebackground=theme.PANEL, font=theme.FONT_S,
                           command=self._shop_opts).grid(row=1 + i, column=1, columnspan=2, sticky="w", padx=6,
                                                         pady=(6 if i == 0 else 0, 0))
        zb = tk.Frame(opt, bg=theme.PANEL)
        zb.grid(row=1, column=3, rowspan=3, padx=6, sticky="n", pady=(6, 0))
        theme.button(zb, "Choisir la zone…", self.pick_shop_zone).pack(fill="x")
        theme.button(zb, "Zone par défaut", self.reset_shop_zone).pack(fill="x", pady=(4, 0))
        self.l_shopzone = theme.label(opt, "", muted=True, bg=theme.PANEL, font=theme.FONT_S)
        self.l_shopzone.grid(row=4, column=1, columnspan=3, sticky="w", padx=6)
        self._shop_zone_info()
        self.v_addnew = tk.BooleanVar(value=self.icfg["shop_add_new"])
        tk.Checkbutton(opt, text="Ajouter les items qui ne sont pas encore dans ma liste", variable=self.v_addnew,
                       bg=theme.PANEL, fg=theme.FG, selectcolor=theme.PANEL_HI, activebackground=theme.PANEL,
                       font=theme.FONT_S, command=self._shop_opts).grid(row=5, column=0, columnspan=4, sticky="w",
                                                                        pady=(6, 0))
        self.l_shop = theme.label(tab, "Lecture coupée.", muted=True, font=theme.FONT_S, wraplength=640,
                                  justify="left")
        self.l_shop.pack(anchor="w")
        theme.label(tab, "Changements", font=theme.FONT_B).pack(anchor="w", pady=(8, 2))
        self.shop_log = tk.Listbox(tab, height=8, bg=theme.PANEL, fg=theme.FG, relief="flat",
                                   font=theme.MONO, highlightthickness=0, activestyle="none")
        self.shop_log.pack(fill="both", expand=True)

    def _shop_opts(self):
        self.icfg["shop_price"] = self.v_which.get()
        self.icfg["shop_mode"] = self.v_mode.get()
        self.icfg["shop_add_new"] = bool(self.v_addnew.get())
        self.app.config.save()

    def pick_shop_zone(self):
        self.iconify()

        def done(region):
            self.deiconify()
            if region:
                self.icfg["shop_zone"] = region
                self._shop_opts()
                self._shop_zone_info()

        self.after(400, lambda: RegionSelector(self, done, "Trace un rectangle autour de l'endroit où le shop "
                                                           "affiche le nom et le prix — Échap pour annuler"))

    def reset_shop_zone(self):
        self.icfg["shop_zone"] = None
        self.app.config.save()
        self._shop_zone_info()

    def _shop_zone_info(self):
        z = self.icfg.get("shop_zone")
        self.l_shopzone.configure(text=(f"Zone lue (clic / zone fixe) : {z['width']}×{z['height']} à "
                                        f"({z['left']}, {z['top']})") if z else
                                  "Zone lue (clic / zone fixe) : centre de l'écran (par défaut)")

    def _shop_region(self):
        with ocr._mss_new() as sct:
            screens = sct.monitors
        if self.icfg["shop_mode"] in ("zone", "clic"):
            return self.icfg.get("shop_zone") or shopreader.center_region(screens[1]), False
        x, y = shopreader.cursor_pos(self)
        return shopreader.region_around(x, y, screens[0]), True

    def _read_shop_once(self, grabber):
        from PIL import Image
        region, around_mouse = self._shop_region()
        img = grabber.grab(region)
        crop = img
        if around_mouse:
            box = shopreader.find_tooltip(img)
            if box is None:
                return None, "", img
            crop = img.crop(box)
        known = self.book.items()
        # l'écran d'un item peut avoir du texte avec ombre (style Minecraft) ou sans : on essaie les deux
        filters = ["ombre"] if around_mouse else ["ombre", "blanc", "sombre"]
        text = ""
        for f in filters:
            clean, _ = ocr.preprocess(crop, f)
            # agrandi et lissé : l'OCR lit mieux les virgules et le « $ » des petits textes
            clean = clean.resize((clean.width * 2, clean.height * 2), Image.LANCZOS)
            text = self.engine.read_text(clean)
            rd = shopreader.parse_tooltip(text, known)
            if rd is not None:
                return rd, text, crop
        return None, text, crop

    def toggle_shop(self):
        if self.shop_thread is not None:
            self.shop_thread.set()
            self.shop_thread = None
            self.b_shop.configure(text="Activer la lecture")
            self.l_shop.configure(text="Lecture coupée.")
            return
        if self.engine is None:
            messagebox.showwarning("OCR", "Aucun moteur OCR disponible : " + self.engine_error, parent=self)
            return
        stop = threading.Event()
        self.shop_thread = stop
        self.b_shop.configure(text="Couper la lecture")
        if self.icfg["shop_mode"] == "clic":
            self.l_shop.configure(text="Lecture active : clique sur les items du shop…")
        else:
            self.l_shop.configure(text="Lecture active : passe la souris sur les items du shop…")

        def read_after_click(g):
            """Attend l'ouverture de l'écran de l'item puis le lit 2 fois : on garde si c'est identique."""
            stop.wait(0.45)
            prev = None
            for _ in range(4):
                if stop.is_set():
                    return
                try:
                    rd, _, _ = self._read_shop_once(g)
                except Exception as e:
                    self.shop_q.put(("err", str(e)))
                    return
                if rd is not None:
                    key = (shopreader.norm_name(rd.name), rd.price(self.icfg["shop_price"]))
                    if key == prev:
                        self.shop_q.put(("ok", rd))
                        return
                    prev = key
                stop.wait(0.3)
            self.shop_q.put(("miss", None))

        def work():
            g = ocr.Grabber()
            last = None
            was_down = False
            try:
                while not stop.is_set():
                    if self.icfg["shop_mode"] == "clic":
                        down = shopreader.mouse_down() and winutil.game_active()
                        if was_down and not down:      # clic relâché
                            read_after_click(g)
                        was_down = down
                        stop.wait(0.03)
                        continue
                    if not winutil.game_active():
                        stop.wait(0.3)
                        continue
                    try:
                        rd, _, _ = self._read_shop_once(g)
                    except Exception as e:
                        self.shop_q.put(("err", str(e)))
                        rd = None
                    if rd is not None:
                        key = (shopreader.norm_name(rd.name), rd.price(self.icfg["shop_price"]))
                        if key == last:           # lu 2 fois pareil : fiable
                            self.shop_q.put(("ok", rd))
                        last = key
                    stop.wait(0.35)
            finally:
                g.close()

        threading.Thread(target=work, daemon=True).start()

    def _poll_shop(self):
        try:
            while True:
                kind, val = self.shop_q.get_nowait()
                if kind == "err":
                    self.l_shop.configure(text="Erreur de lecture : " + val)
                elif kind == "miss":
                    self.l_shop.configure(text="Clic détecté mais pas de nom + prix lisible. Essaie « Tester (3 s) » "
                                               "ou choisis la zone où s'affiche le prix.")
                else:
                    self.apply_shop_reading(val)
        except queue.Empty:
            pass

    def apply_shop_reading(self, rd):
        price = rd.price(self.icfg["shop_price"])
        if price is None:
            return
        price = round(price, 4)
        item = shopreader.match_item(rd.name, self.book.items())
        stamp = time.strftime("%H:%M")
        if item is None:
            if not self.icfg["shop_add_new"]:
                self.l_shop.configure(text=f"« {rd.name} » lu mais pas dans ta liste (ajout désactivé).")
                return
            item = rd.name
            self.book.set(item, price, "shop")
            self.shop_log.insert(0, f"{stamp}  + {item} : {fmt_price(price)}")
        else:
            old = self.book.get(item)
            self.l_shop.configure(text=f"Dernier item lu : {item} = {fmt_price(price)}"
                                       + (f" (affiché pour {rd.per})" if rd.per > 1 else ""))
            if old is not None and abs(old - price) < 1e-6:
                return
            if old and (price > old * 5 or price < old / 5):
                # probablement une erreur de lecture : on ne touche à rien, l'utilisateur décide
                self.shop_log.insert(0, f"{stamp}  ⚠ {item} : lu {fmt_price(price)} au lieu de {fmt_price(old)}"
                                        " (écart trop grand, ignoré ; double-clic dans Prix pour corriger)")
                return
            self.book.set(item, price, "shop")
            self.shop_log.insert(0, f"{stamp}  {item} : {fmt_price(old)} → {fmt_price(price)}")
        self.refresh_prices()
        self.refresh_calc()

    def test_shop(self):
        if self.engine is None:
            messagebox.showwarning("OCR", "Aucun moteur OCR disponible : " + self.engine_error, parent=self)
            return
        self.l_shop.configure(text="Test dans 3 s : mets le jeu au premier plan avec l'écran de l'item ouvert "
                                   "(ou la souris sur l'item en mode infobulle)…")

        def run():
            from PIL import ImageTk
            g = ocr.Grabber()
            try:
                rd, text, crop = self._read_shop_once(g)
            finally:
                g.close()
            win = tk.Toplevel(self)
            theme.style_window(win, "Test de lecture du shop")
            im = crop.copy()
            im.thumbnail((700, 300))
            win._ph = ImageTk.PhotoImage(im)
            tk.Label(win, image=win._ph, bg=theme.PANEL).pack(padx=10, pady=10)
            t = tk.Text(win, height=8, width=80, bg=theme.PANEL, fg=theme.FG, font=theme.MONO, relief="flat")
            t.insert("1.0", text.strip() or "(aucun texte lu)")
            t.pack(padx=10)
            if rd:
                msg = f"✔ {rd.name} : vente {fmt_price(rd.sell)} / achat {fmt_price(rd.buy)}" + \
                      (f" pour {rd.per}" if rd.per > 1 else "")
                theme.label(win, msg, fg=theme.GOOD, font=theme.FONT_B).pack(anchor="w", padx=10, pady=8)
            else:
                theme.label(win, "✘ Pas de nom + prix reconnu. Envoie-moi cette fenêtre en capture pour que "
                                 "j'adapte la lecture à l'affichage du shop.", fg=theme.BAD, wraplength=600,
                            justify="left").pack(anchor="w", padx=10, pady=8)
            self.l_shop.configure(text="Test terminé.")

        self.after(3000, run)

    def shutdown(self):
        if self.shop_thread is not None:
            self.shop_thread.set()
        self.hotkeys.stop()
        self.app.config.save()

    def close(self):
        self.shutdown()
        self.destroy()


class ScanWindow(tk.Toplevel):
    """Affiche chaque case scannée. Clic sur une case = dire quel item c'est / corriger la quantité."""

    def __init__(self, owner: InventoryWindow):
        super().__init__(owner)
        self.owner = owner
        theme.style_window(self, "Dernier scan")
        theme.label(self, "Clique sur une case pour indiquer l'item ou corriger la quantité. Rouge = item pas "
                          "reconnu, ~ = quantité à vérifier. Tout ce que tu corriges est appris pour les prochains scans.",
                    muted=True, font=theme.FONT_S, wraplength=640, justify="left").pack(anchor="w", padx=10, pady=8)
        self.c = tk.Canvas(self, bg=theme.PANEL, highlightthickness=0)
        self.c.pack(padx=10, pady=(0, 10))
        self.c.bind("<Button-1>", self._click)
        self.photos = []
        self.cell = 64
        self.redraw()

    def redraw(self):
        from PIL import ImageTk, Image
        if not self.owner.last_scan:
            return
        _, res = self.owner.last_scan
        self.c.delete("all")
        self.photos.clear()
        cols = max(r.slot.col for r in res) + 1
        rows = max(r.slot.row for r in res) + 1
        cell, lab = self.cell, 30
        self.c.configure(width=cols * (cell + 6) + 6, height=rows * (cell + lab + 6) + 6)
        self.boxes = []
        for r in res:
            x = 6 + r.slot.col * (cell + 6)
            y = 6 + r.slot.row * (cell + lab + 6)
            ph = ImageTk.PhotoImage(r.image.resize((cell, cell), Image.NEAREST))
            self.photos.append(ph)
            self.c.create_image(x, y, image=ph, anchor="nw")
            if r.empty:
                txt, col = "vide", theme.MUTED
            elif r.item is None:
                txt, col = "?", theme.BAD
            else:
                txt, col = r.item, theme.GOOD
            outline = theme.BAD if (not r.empty and r.item is None) else (theme.PANEL_HI if r.empty else theme.GOOD)
            self.c.create_rectangle(x, y, x + cell, y + cell, outline=outline, width=2)
            if not r.empty:
                qty = "?" if r.count is None else (("~" if r.count_src == "ocr" else "") + str(r.count))
                self.c.create_text(x + cell / 2, y + cell + 8, text=(txt[:11] + "…") if len(txt) > 12 else txt,
                                   fill=col, font=("Segoe UI", 8))
                self.c.create_text(x + cell / 2, y + cell + 21, text=f"× {qty}", fill=theme.FG,
                                   font=("Segoe UI", 8, "bold"))
            self.boxes.append((x, y, x + cell, y + cell + lab, r))

    def _click(self, e):
        for x0, y0, x1, y1, r in self.boxes:
            if x0 <= e.x <= x1 and y0 <= e.y <= y1:
                if not r.empty:
                    AssignDialog(self, r)
                return

    def assigned(self, r, item, count):
        o = self.owner
        if item:
            if item not in o.book.prices:
                o.book.set(item, None)
            r.item = item
            o.lib.learn(item, r.sig)
            # re-reconnaître les autres cases inconnues avec ce nouvel exemple
            for other in o.last_scan[1]:
                if not other.empty and other.item is None:
                    other.item, other.dist = o.lib.match(other.sig)
        if count:
            r.count, r.count_src = count, "appris"
            if o.digits.learn(r.image, count):
                from ..inventory import read_count
                for other in o.last_scan[1]:
                    if not other.empty and other.count_src in ("", "ocr"):
                        v, src = read_count(None, other.image, o.digits)
                        if src == "appris":
                            other.count, other.count_src = v, src
        o.refresh_prices()
        o.apply_scan()


class AssignDialog(tk.Toplevel):
    def __init__(self, win: ScanWindow, r):
        super().__init__(win)
        from PIL import ImageTk, Image
        self.win, self.r = win, r
        theme.style_window(self, "Quel item est-ce ?")
        self.transient(win)
        self.ph = ImageTk.PhotoImage(r.image.resize((96, 96), Image.NEAREST))
        tk.Label(self, image=self.ph, bg=theme.BG).pack(padx=12, pady=(12, 6))
        theme.label(self, "Item :").pack(anchor="w", padx=12)
        self.v_item = tk.StringVar(value=r.item or "")
        cb = ttk.Combobox(self, textvariable=self.v_item, values=win.owner.book.items(), width=30)
        cb.pack(padx=12)
        cb.focus_set()
        theme.label(self, "Quantité dans la case :").pack(anchor="w", padx=12, pady=(8, 0))
        self.v_qty = tk.StringVar(value="" if r.count is None else str(r.count))
        theme.entry(self, self.v_qty, 8).pack(anchor="w", padx=12)
        bar = tk.Frame(self, bg=theme.BG)
        bar.pack(fill="x", padx=12, pady=12)
        theme.button(bar, "Valider", self.ok, primary=True).pack(side="right")
        theme.button(bar, "Annuler", self.destroy).pack(side="right", padx=6)
        self.bind("<Return>", lambda e: self.ok())

    def ok(self):
        item = self.v_item.get().strip() or None
        try:
            q = int(self.v_qty.get()) if self.v_qty.get().strip() else None
        except ValueError:
            q = None
        self.win.assigned(self.r, item, q)
        self.destroy()
