"""Menu principal : liste des modules disponibles."""
from __future__ import annotations

import tkinter as tk
from tkinter import filedialog, messagebox

from . import theme, winutil
from .config import Config
from .modules import MODULES

from .version import VERSION

APP_NAME = "Paladium Outils"


class App:
    def __init__(self):
        winutil.set_dpi_aware()
        self.config = Config()
        winutil.configure_game(self.config["game_only"], self.config["game_title"])
        self.root = tk.Tk()
        from . import journal
        journal.setup(self.config.local_dir)
        self.root.report_callback_exception = lambda *e: journal.exception("Erreur", *e)
        journal.Watchdog(self.root, VERSION).start()
        theme.style_window(self.root, f"{APP_NAME} {VERSION}")
        self.root.minsize(460, 360)
        self.open_windows: dict[str, tk.Toplevel] = {}
        self.sync = None
        self.auth = None
        self._build()
        self.start_sync()
        self.root.after(1000, self._sync_status)
        if self.config.sync_ok and self.auth is not None and not self.auth.logged_in:
            self.root.after(600, self.open_team)       # compte renseigné mais pas connecté
        self.root.after(1500, self.check_update)
        self.root.after(5000, self._auto_backup)
        self.root.protocol("WM_DELETE_WINDOW", self.quit)

    def _build(self):
        self.root.geometry("760x560")
        # en-tête : logo, nom, version, état de la synchro
        head = tk.Frame(self.root, bg=theme.BG)
        head.pack(fill="x", padx=24, pady=(22, 4))
        logo = tk.Label(head, text="P", bg=theme.ACCENT, fg="#111", font=("Segoe UI Black", 18), width=2)
        logo.pack(side="left", ipady=2)
        titles = tk.Frame(head, bg=theme.BG)
        titles.pack(side="left", padx=12)
        row = tk.Frame(titles, bg=theme.BG)
        row.pack(anchor="w")
        theme.label(row, APP_NAME, font=theme.FONT_T).pack(side="left")
        tk.Label(row, text=f"v{VERSION}", bg=theme.PANEL_HI, fg=theme.MUTED, font=theme.FONT_S,
                 padx=6).pack(side="left", padx=10, pady=(4, 0))
        theme.label(titles, "Outils pour Paladium : lecture de l'écran uniquement, rien n'est envoyé au jeu.",
                    muted=True, font=theme.FONT_S).pack(anchor="w")
        # pastille d'état (joueur + synchro)
        chip = tk.Frame(self.root, bg=theme.PANEL, highlightthickness=1, highlightbackground=theme.BORDER)
        chip.pack(fill="x", padx=24, pady=(14, 4))
        self.dot = tk.Label(chip, text="●", bg=theme.PANEL, fg=theme.MUTED, font=("Segoe UI", 11))
        self.dot.pack(side="left", padx=(12, 6), pady=8)
        self.l_team = theme.label(chip, "", bg=theme.PANEL, font=theme.FONT_S, justify="left", wraplength=560,
                                  anchor="w")
        self.l_team.pack(side="left", fill="x", expand=True)
        theme.button(chip, "Équipe / partage…", self.open_team).pack(side="right", padx=6, pady=6)

        theme.heading(self.root, "Outils").pack(anchor="w", padx=24, pady=(16, 2))
        grid = tk.Frame(self.root, bg=theme.BG)
        grid.pack(fill="both", expand=True, padx=18, pady=(4, 6))
        for i, mod in enumerate(MODULES):
            self._card(grid, mod).grid(row=i // 2, column=i % 2, sticky="nsew", padx=6, pady=6)
        grid.columnconfigure(0, weight=1, uniform="c")
        grid.columnconfigure(1, weight=1, uniform="c")

        foot = tk.Frame(self.root, bg=theme.BG)
        foot.pack(fill="x", padx=24, pady=(4, 18))
        theme.button(foot, "Quitter", self.quit).pack(side="right")
        theme.button(foot, "Sauvegardes…", lambda: BackupWindow(self)).pack(side="left")
        theme.button(foot, "Rechercher une mise à jour", lambda: self.check_update(manual=True)
                     ).pack(side="left", padx=8)
        self._team_info()

    def _card(self, parent, mod) -> tk.Frame:
        """Carte d'un outil : toute la carte est cliquable, elle s'éclaire au survol."""
        ready = getattr(mod, "READY", True)
        card = tk.Frame(parent, bg=theme.PANEL, highlightthickness=1, highlightbackground=theme.BORDER,
                        cursor="hand2" if ready else "")
        inner = tk.Frame(card, bg=theme.PANEL)
        inner.pack(fill="both", expand=True, padx=16, pady=14)
        top = tk.Frame(inner, bg=theme.PANEL)
        top.pack(fill="x")
        icon = tk.Label(top, text=mod.ICON, bg=theme.ACCENT_DIM if ready else theme.PANEL_HI,
                        fg=theme.ACCENT if ready else theme.MUTED, font=("Segoe UI Emoji", 15), width=3)
        icon.pack(side="left", ipady=3)
        name = theme.label(top, mod.NAME, font=theme.FONT_H, fg=theme.FG if ready else theme.MUTED, bg=theme.PANEL)
        name.pack(side="left", padx=12)
        desc = theme.label(inner, mod.DESCRIPTION, muted=True, wraplength=290, justify="left",
                           font=theme.FONT_S, bg=theme.PANEL)
        desc.pack(anchor="w", pady=(10, 8))
        go = theme.label(inner, "Ouvrir  →" if ready else "Bientôt", font=theme.FONT_B,
                         fg=theme.ACCENT if ready else theme.MUTED, bg=theme.PANEL)
        go.pack(anchor="w")
        if ready:
            parts = [card, inner, top, name, desc, go]

            def hover(on):
                for w in parts:
                    w.configure(bg=theme.PANEL_HI if on else theme.PANEL)
                card.configure(highlightbackground=theme.ACCENT if on else theme.BORDER)
                go.configure(fg=theme.ACCENT_HI if on else theme.ACCENT)
            for w in parts + [icon]:
                w.bind("<Enter>", lambda e: hover(True))
                w.bind("<Leave>", lambda e: hover(False) if not _inside(card) else None)
                w.bind("<Button-1>", lambda e, m=mod: self.open_module(m))
        return card

    # ---------------- mises à jour
    def check_update(self, manual: bool = False):
        """Au lancement : silencieux si tout va bien. Bouton « Mise à jour » : dit toujours le résultat."""
        import queue
        import threading
        from . import updater
        if not manual and not self.config.get("auto_update", True):
            return
        repo = self.config.get("update_repo") or ""
        q: "queue.Queue" = queue.Queue()

        def work():
            try:
                q.put(("ok", updater.check(repo)))
            except Exception as e:
                q.put(("err", str(e)))  # pas d'Internet / GitHub injoignable : on réessaiera au prochain lancement

        threading.Thread(target=work, daemon=True).start()

        def wait():
            try:
                kind, info = q.get_nowait()
            except queue.Empty:
                self.root.after(300, wait)
                return
            if kind == "ok" and info:
                self.offer_update(info)
            elif manual and kind == "ok":
                messagebox.showinfo(APP_NAME, f"Tu as déjà la dernière version ({VERSION}).", parent=self.root)
            elif manual:
                messagebox.showerror(APP_NAME, "Impossible de vérifier les mises à jour (Internet, pare-feu ou "
                                               f"antivirus ?).\n\nDétail : {info}", parent=self.root)

        wait()

    def offer_update(self, info):
        from . import updater
        if not updater.can_self_update():
            messagebox.showinfo(APP_NAME, f"Une nouvelle version ({info['version']}) est disponible sur GitHub.")
            return
        notes = (info.get("notes") or "").strip()
        if not messagebox.askyesno(APP_NAME, f"Nouvelle version {info['version']} disponible "
                                             f"(tu as la {VERSION}).\n\n{notes[:600]}\n\n"
                                             "L'installer maintenant ? L'app redémarrera toute seule, "
                                             "tes données sont gardées."):
            return
        win = tk.Toplevel(self.root)
        theme.style_window(win, "Mise à jour")
        lab = theme.label(win, "Téléchargement… 0 %", font=theme.FONT_B)
        lab.pack(padx=30, pady=24)
        import queue
        import threading
        q: "queue.Queue" = queue.Queue()

        def work():
            try:
                updater.download_and_install(info, lambda f: q.put(("p", f)))
                q.put(("ok", None))
            except Exception as e:
                q.put(("err", str(e)))

        threading.Thread(target=work, daemon=True).start()

        def poll():
            try:
                while True:
                    kind, v = q.get_nowait()
                    if kind == "p":
                        lab.configure(text=f"Téléchargement… {int(v * 100)} %")
                    elif kind == "ok":
                        lab.configure(text="Installation… l'app va redémarrer.")
                        self.root.after(800, self.quit)
                        return
                    else:
                        win.destroy()
                        messagebox.showerror(APP_NAME, "La mise à jour a échoué : " + v)
                        return
            except queue.Empty:
                pass
            self.root.after(200, poll)

        poll()

    # ---------------- synchro en ligne
    def start_sync(self):
        if self.sync is not None:
            self.sync.stop()
            self.sync = None
        c = self.config
        self.auth = self.make_auth()
        if c.sync_ok:
            from .sync import SyncThread
            sy = c["sync"]
            c.data_dir.mkdir(parents=True, exist_ok=True)
            self.sync = SyncThread(c.data_dir, c.player, sy["url"], sy["key"], sy["team"], auth=self.auth)
            self.sync.start()

    def make_auth(self):
        """Compte du joueur, partagé par la synchro et la fenêtre Équipe (un seul jeton à la fois)."""
        sy = self.config["sync"]
        if not ((sy.get("email") or "").strip() and sy.get("url") and sy.get("key")):
            return None
        if self.auth is not None and self.auth.email == sy["email"].strip() and self.auth.logged_in:
            return self.auth
        from .sync import Auth
        return Auth(sy["url"], sy["key"], sy["email"], sy.get("session", ""), on_change=self._auth_changed)

    def _auth_changed(self, email: str, session: str):
        sy = self.config["sync"]
        sy["email"], sy["session"] = email, session
        self.config.save()

    def _sync_status(self):
        if self.root.winfo_exists():
            self._team_info()
            self.root.after(3000, self._sync_status)

    def _team_info(self):
        c = self.config
        color = theme.MUTED
        if c.sync_ok:
            st = self.sync.status if self.sync else "arrêtée"
            txt = f"{c.player}  ·  équipe « {c['sync']['team']} »  ·  {st}"
            if self.sync is not None and self.sync.role:
                txt += f"  ·  rôle : {self.sync.role}"
            color = theme.GOOD if (self.sync is not None and self.sync.ok) else theme.BAD
        elif c.shared_ok:
            txt = f"{c.player}  ·  données partagées avec l'équipe (dossier)"
            color = theme.GOOD
        elif (c.get("shared_dir") or "").strip():
            txt = f"{c.player}  ·  ⚠ dossier partagé introuvable, données locales"
            color = theme.BAD
        else:
            txt = f"{c.player}  ·  données sur ce PC seulement"
        self.l_team.configure(text=txt)
        self.dot.configure(fg=color)

    def open_team(self):
        TeamDialog(self)

    # ---------------- sauvegardes
    def backup_dest(self):
        from .backup import backup_dir
        return backup_dir(self.config.local_dir, self.config.data_dir)

    def _auto_backup(self):
        """Une sauvegarde par jour (au lancement, puis vérifié toutes les heures), en arrière-plan."""
        import threading
        from . import journal
        from .backup import daily_backup
        data_dir, dest = self.config.data_dir, self.backup_dest()

        def work():
            try:
                daily_backup(data_dir, dest)
            except Exception as e:  # une sauvegarde ratée ne doit jamais gêner l'app
                journal.write("Sauvegarde automatique impossible", str(e))
        threading.Thread(target=work, daemon=True).start()
        self.root.after(3600_000, self._auto_backup)

    def team_changed(self):
        self.start_sync()
        self._team_info()
        for win in self.open_windows.values():
            if win.winfo_exists() and hasattr(win, "reload_data"):
                win.reload_data()

    def open_module(self, mod):
        """Une seule fenêtre à la fois : le module prend la place du menu, et le menu revient
        quand on ferme le module."""
        win = self.open_windows.get(mod.ID)
        if win is not None and win.winfo_exists():
            win.deiconify()
            win.lift()
            return
        try:
            win = mod.open(self)
        except Exception as e:  # un module en panne ne doit pas faire tomber le menu
            messagebox.showerror(APP_NAME, f"Impossible d'ouvrir « {mod.NAME} » :\n{e}")
            return
        if win is None:
            return
        self.open_windows[mod.ID] = win
        try:
            win.geometry(f"+{self.root.winfo_x()}+{self.root.winfo_y()}")
        except tk.TclError:
            pass
        self.root.withdraw()

        def closed(e, mid=mod.ID):
            if e.widget is win:
                self.open_windows.pop(mid, None)
                if not any(w.winfo_exists() for w in self.open_windows.values()):
                    self.root.deiconify()
                    self.root.lift()

        win.bind("<Destroy>", closed, add="+")

    def quit(self):
        for win in list(self.open_windows.values()):
            try:
                if win.winfo_exists():
                    if hasattr(win, "shutdown"):
                        win.shutdown()
                    win.destroy()
            except tk.TclError:
                pass
        if self.sync is not None:
            try:
                if self.sync.ok:
                    self.sync.cycle()  # dernier envoi avant de quitter
            except Exception:
                pass
            self.sync.stop()
        self.config.save()
        self.root.destroy()

    def run(self):
        self.root.mainloop()


def _inside(w: tk.Misc) -> bool:
    """La souris est-elle encore au-dessus de ce widget (pour ne pas éteindre le survol entre deux enfants) ?"""
    try:
        x, y = w.winfo_pointerxy()
        return (w.winfo_rootx() <= x < w.winfo_rootx() + w.winfo_width()
                and w.winfo_rooty() <= y < w.winfo_rooty() + w.winfo_height())
    except tk.TclError:
        return False


class BackupWindow(tk.Toplevel):
    """Liste des sauvegardes automatiques, avec « Sauvegarder maintenant » et « Restaurer »."""

    def __init__(self, app: "App"):
        super().__init__(app.root)
        self.app = app
        theme.style_window(self, "Sauvegardes")
        self.transient(app.root)
        self.geometry("700x440")
        theme.label(self, "Une sauvegarde est faite automatiquement chaque jour (30 jours gardés). Restaurer "
                          "remet TES données telles qu'elles étaient ce jour-là, puis les renvoie à l'équipe : "
                          "pratique pour annuler une remise à zéro ou une importation ratée.",
                    muted=True, font=theme.FONT_S, wraplength=660, justify="left").pack(anchor="w", padx=12,
                                                                                       pady=(12, 6))
        from tkinter import ttk
        self.tree = ttk.Treeview(self, columns=("date", "fichiers", "taille"), show="headings", height=10)
        for c, t, w, a in (("date", "Date", 280, "w"), ("fichiers", "Fichiers", 90, "e"),
                           ("taille", "Taille", 90, "e")):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor=a)
        self.tree.pack(fill="both", expand=True, padx=12)
        bar = tk.Frame(self, bg=theme.BG)
        bar.pack(fill="x", padx=12, pady=12)
        theme.button(bar, "Restaurer la sauvegarde choisie", self.restore, primary=True).pack(side="left")
        theme.button(bar, "Sauvegarder maintenant", self.backup_now).pack(side="left", padx=6)
        theme.button(bar, "Ouvrir le dossier", self.open_folder).pack(side="left")
        theme.button(bar, "Fermer", self.destroy).pack(side="right")
        self.refresh()

    def refresh(self):
        from .backup import list_backups
        self.items = {}
        self.tree.delete(*self.tree.get_children())
        for b in list_backups(self.app.backup_dest()):
            iid = self.tree.insert("", "end", values=(b.label, b.files, f"{max(1, b.size // 1024)} Ko"))
            self.items[iid] = b
        if not self.items:
            self.tree.insert("", "end", values=("Aucune sauvegarde pour l'instant", "", ""))

    def backup_now(self):
        import time
        from .backup import make_backup
        made = make_backup(self.app.config.data_dir, self.app.backup_dest(), time.strftime("%Y-%m-%d_%Hh%M"))
        if made is None:
            messagebox.showinfo("Sauvegarde", "Rien à sauvegarder pour l'instant.", parent=self)
        self.refresh()

    def open_folder(self):
        import os
        d = self.app.backup_dest()
        d.mkdir(parents=True, exist_ok=True)
        if hasattr(os, "startfile"):
            os.startfile(str(d))
        else:
            messagebox.showinfo("Dossier", str(d), parent=self)

    def restore(self):
        from .backup import restore
        from .storage import safe_name
        sel = [self.items[i] for i in self.tree.selection() if i in self.items]
        if not sel:
            messagebox.showinfo("Restaurer", "Choisis une sauvegarde dans la liste.", parent=self)
            return
        b = sel[0]
        opened = [w for w in self.app.open_windows.values() if w.winfo_exists()]
        if opened:
            messagebox.showinfo("Restaurer", "Ferme d'abord les outils ouverts (tracker, trésorerie…).",
                                parent=self)
            return
        if not messagebox.askyesno("Restaurer", f"Remettre tes données comme le {b.label} ?\n\n"
                                                "Ce que tu as saisi depuis sera remplacé (une sauvegarde de "
                                                "l'état actuel est faite juste avant, au cas où).", parent=self):
            return
        try:
            n = restore(b.path, self.app.config.data_dir, f"{safe_name(self.app.config.player)}.json",
                        self.app.backup_dest())
        except Exception as e:
            messagebox.showerror("Restaurer", f"Restauration impossible : {e}", parent=self)
            return
        if self.app.sync is not None:
            self.app.sync.kick()
        self.app.team_changed()
        messagebox.showinfo("Restaurer", f"{n} fichier(s) remis. Tes données sont envoyées à l'équipe.",
                            parent=self)
        self.refresh()


class TeamDialog(tk.Toplevel):
    """Pseudo + mode de partage : ce PC seulement, dossier partagé, ou synchro en ligne (Supabase)."""

    def __init__(self, app: App):
        super().__init__(app.root)
        self.app = app
        cfg = app.config
        theme.style_window(self, "Équipe / partage des données")
        self.transient(app.root)
        p = theme.panel(self)
        p.pack(fill="both", expand=True, padx=12, pady=12)
        theme.label(p, "Les chunks, marques, prix et icônes apprises peuvent être communs à toute ton équipe. "
                       "Chaque joueur n'écrit que ses propres données ; l'app fusionne celles de tout le monde.",
                    bg=theme.PANEL, wraplength=520, justify="left", font=theme.FONT_S).grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 10))
        theme.label(p, "Ton pseudo", bg=theme.PANEL).grid(row=1, column=0, sticky="w")
        self.v_player = tk.StringVar(value=cfg.get("player") or cfg.player)
        theme.entry(p, self.v_player, 24).grid(row=1, column=1, sticky="w", pady=4)

        sy = cfg["sync"]
        mode = "ligne" if sy.get("enabled") else ("dossier" if (cfg.get("shared_dir") or "").strip() else "local")
        self.v_mode = tk.StringVar(value=mode)

        def radio(text, val, row):
            tk.Radiobutton(p, text=text, value=val, variable=self.v_mode, bg=theme.PANEL, fg=theme.FG,
                           selectcolor=theme.PANEL_HI, activebackground=theme.PANEL, font=theme.FONT_B,
                           command=self._update).grid(row=row, column=0, columnspan=3, sticky="w", pady=(10, 2))

        radio("Ce PC seulement", "local", 2)
        radio("Synchro en ligne (Supabase)", "ligne", 3)
        self.v_url = tk.StringVar(value=sy.get("url", ""))
        self.v_key = tk.StringVar(value=sy.get("key", ""))
        self.v_team = tk.StringVar(value=sy.get("team", ""))
        self.online = []
        for i, (lbl, var, w) in enumerate((("Project URL", self.v_url, 44), ("Clé anon / publishable", self.v_key, 44),
                                           ("Code d'équipe", self.v_team, 24))):
            l1 = theme.label(p, lbl, bg=theme.PANEL)
            l1.grid(row=4 + i, column=0, sticky="w", padx=(20, 0))
            e = theme.entry(p, var, w)
            e.grid(row=4 + i, column=1, sticky="w", pady=2)
            self.online += [l1, e]
        self.b_test = theme.button(p, "Tester la connexion", self.test)
        self.b_test.grid(row=6, column=2, padx=6)
        # compte du joueur : e-mail + mot de passe (le mot de passe n'est jamais enregistré)
        self.auth = app.auth if app.auth is not None and app.auth.logged_in else None
        self.v_email = tk.StringVar(value=sy.get("email", ""))
        self.v_pass = tk.StringVar()
        l3 = theme.label(p, "E-mail", bg=theme.PANEL)
        l3.grid(row=7, column=0, sticky="w", padx=(20, 0))
        e3 = theme.entry(p, self.v_email, 32)
        e3.grid(row=7, column=1, sticky="w", pady=2)
        l4 = theme.label(p, "Mot de passe", bg=theme.PANEL)
        l4.grid(row=8, column=0, sticky="w", padx=(20, 0))
        e4 = theme.entry(p, self.v_pass, 32)
        e4.configure(show="•")
        e4.grid(row=8, column=1, sticky="w", pady=2)
        e4.bind("<Return>", lambda e: self.login())
        self.b_login = theme.button(p, "Se connecter", self.login, primary=True)
        self.b_login.grid(row=8, column=2, padx=6)
        acc = tk.Frame(p, bg=theme.PANEL)
        acc.grid(row=9, column=0, columnspan=3, sticky="w", padx=(20, 0), pady=(2, 0))
        self.l_acc = theme.label(acc, "", bg=theme.PANEL, font=theme.FONT_S)
        self.l_acc.pack(side="left")
        self.b_pwd = theme.button(acc, "Changer mon mot de passe", self.change_password)
        self.b_out = theme.button(acc, "Se déconnecter", self.logout)
        self.l_test = theme.label(p, "Le même URL, la même clé et le même code d'équipe pour tous les joueurs. "
                                     "Chaque joueur se connecte avec son propre e-mail et mot de passe.",
                                  muted=True, bg=theme.PANEL, font=theme.FONT_S, wraplength=480, justify="left")
        self.l_test.grid(row=10, column=0, columnspan=3, sticky="w", padx=(20, 0))
        self.online += [self.b_test, l3, e3, l4, e4, self.b_login]

        radio("Dossier partagé (Google Drive, OneDrive, Dropbox…)", "dossier", 11)
        self.v_dir = tk.StringVar(value=cfg.get("shared_dir") or "")
        l2 = theme.label(p, "Dossier", bg=theme.PANEL)
        l2.grid(row=12, column=0, sticky="w", padx=(20, 0))
        e2 = theme.entry(p, self.v_dir, 44)
        e2.grid(row=12, column=1, sticky="w", pady=2)
        b2 = theme.button(p, "Parcourir…", self.browse)
        b2.grid(row=12, column=2, padx=6)
        self.folder = [l2, e2, b2]

        self.v_copy = tk.BooleanVar(value=True)
        tk.Checkbutton(p, text="Copier mes données actuelles vers le nouvel emplacement", variable=self.v_copy,
                       bg=theme.PANEL, fg=theme.FG, selectcolor=theme.PANEL_HI, activebackground=theme.PANEL,
                       font=theme.FONT_S).grid(row=13, column=0, columnspan=3, sticky="w", pady=(12, 0))
        bar = tk.Frame(self, bg=theme.BG)
        bar.pack(fill="x", padx=12, pady=(0, 12))
        theme.button(bar, "Enregistrer", self.save, primary=True).pack(side="right")
        theme.button(bar, "Annuler", self.destroy).pack(side="right", padx=6)
        self._update()

    def _update(self):
        m = self.v_mode.get()
        for w in self.online:
            w.configure(state="normal" if m == "ligne" else "disabled")
        for w in self.folder:
            w.configure(state="normal" if m == "dossier" else "disabled")
        self._account()

    def _account(self):
        """Affiche l'état du compte : connecté (avec boutons) ou non."""
        on = self.auth is not None and self.auth.logged_in
        if on:
            self.l_acc.configure(text=f"✔ Connecté : {self.auth.email}   ", fg=theme.GOOD)
            self.b_pwd.pack(side="left", padx=(0, 6))
            self.b_out.pack(side="left")
        else:
            self.l_acc.configure(text="Non connecté." if self.v_email.get().strip() else
                                 "Sans compte (si l'équipe a activé les comptes, la synchro sera refusée).",
                                 fg=theme.MUTED)
            self.b_pwd.pack_forget()
            self.b_out.pack_forget()

    def login(self):
        from .sync import Auth, SyncError
        url, key = self.v_url.get().strip(), self.v_key.get().strip()
        email, pwd = self.v_email.get().strip(), self.v_pass.get()
        if not (url.startswith("https://") and key):
            self.l_test.configure(text="Remplis d'abord l'URL et la clé.", fg=theme.BAD)
            return
        if "@" not in email or not pwd:
            self.l_test.configure(text="Entre ton e-mail et ton mot de passe.", fg=theme.BAD)
            return
        self.l_test.configure(text="Connexion…", fg=theme.MUTED)
        self.update_idletasks()
        auth = Auth(url, key, on_change=self.app._auth_changed)
        try:
            auth.login(email, pwd)
        except SyncError as e:
            self.l_test.configure(text="✘ " + str(e), fg=theme.BAD)
            return
        self.v_pass.set("")
        if self.app.auth is not None and self.app.auth is not auth:
            self.app.auth.on_change = None       # l'ancienne session ne doit plus écrire dans la config
        self.auth = auth
        self.app.auth = auth
        self._account()
        if self.v_team.get().strip():
            self.test()
        else:
            self.l_test.configure(text="✔ Connecté. Renseigne le code d'équipe puis Enregistrer.", fg=theme.GOOD)

    def change_password(self):
        from .sync import SyncError
        from tkinter import simpledialog
        if self.auth is None:
            return
        p1 = simpledialog.askstring("Nouveau mot de passe", "Nouveau mot de passe (8 caractères minimum) :",
                                    show="•", parent=self)
        if not p1:
            return
        p2 = simpledialog.askstring("Nouveau mot de passe", "Retape-le pour confirmer :", show="•", parent=self)
        if p1 != p2:
            messagebox.showerror("Mot de passe", "Les deux mots de passe ne sont pas identiques.", parent=self)
            return
        try:
            self.auth.change_password(p1)
        except SyncError as e:
            messagebox.showerror("Mot de passe", str(e), parent=self)
            return
        messagebox.showinfo("Mot de passe", "Mot de passe changé. Utilise-le à ta prochaine connexion.",
                            parent=self)

    def logout(self):
        if self.auth is not None:
            self.auth.logout()
        self.auth = None
        self._account()
        self.l_test.configure(text="Déconnecté : la synchro s'arrête jusqu'à la prochaine connexion.",
                              fg=theme.MUTED)

    def test(self):
        from .sync import SupabaseClient, SyncError
        url, key, team = self.v_url.get().strip(), self.v_key.get().strip(), self.v_team.get().strip()
        if not (url.startswith("https://") and key and team):
            self.l_test.configure(text="Remplis l'URL (https://…supabase.co), la clé et le code d'équipe.",
                                  fg=theme.BAD)
            return
        self.l_test.configure(text="Test en cours…", fg=theme.MUTED)
        self.update_idletasks()
        try:
            n = SupabaseClient(url, key, auth=self.auth).test(team)
            self.l_test.configure(text=f"✔ Connexion OK. Données déjà présentes pour cette équipe : {n} fichier(s).",
                                  fg=theme.GOOD)
        except SyncError as e:
            self.l_test.configure(text="✘ " + str(e), fg=theme.BAD)

    def browse(self):
        d = filedialog.askdirectory(parent=self, title="Dossier partagé de l'équipe")
        if d:
            self.v_dir.set(d)

    def save(self):
        import re
        import shutil
        from pathlib import Path
        player = self.v_player.get().strip()
        if not player or not re.fullmatch(r"[\w\- ]{1,32}", player):
            messagebox.showerror("Pseudo", "Pseudo invalide (lettres, chiffres, espaces, - et _ ; 32 max).",
                                 parent=self)
            return
        mode = self.v_mode.get()
        d = self.v_dir.get().strip() if mode == "dossier" else ""
        if mode == "dossier" and not (d and Path(d).is_dir()):
            messagebox.showerror("Dossier", "Choisis un dossier partagé qui existe.", parent=self)
            return
        url, key, team = self.v_url.get().strip(), self.v_key.get().strip(), self.v_team.get().strip()
        if mode == "ligne" and not (url.startswith("https://") and key and team):
            messagebox.showerror("Synchro en ligne", "Remplis l'URL, la clé et le code d'équipe.", parent=self)
            return
        cfg = self.app.config
        old_dir = cfg.data_dir
        old_player = cfg.player
        # sauvegarde des fenêtres ouvertes avant de changer de dossier
        for win in self.app.open_windows.values():
            if win.winfo_exists() and hasattr(win, "store"):
                try:
                    win.store.save(force=True)
                except OSError:
                    pass
        cfg["player"] = player
        cfg["shared_dir"] = d
        email = self.v_email.get().strip()
        session = self.auth.refresh_token if self.auth is not None and self.auth.email == email else ""
        cfg["sync"] = {"enabled": mode == "ligne", "url": url, "key": key, "team": team,
                       "email": email, "session": session}
        cfg.save()
        new_dir = cfg.data_dir
        from .storage import safe_name
        old_name, new_name = safe_name(old_player), safe_name(player)
        if old_dir.exists() and (new_dir != old_dir or old_name != new_name):
            move = new_dir == old_dir          # simple changement de pseudo : on renomme
            if move or self.v_copy.get():
                for f in list(old_dir.rglob(f"{old_name}.json")):
                    rel = f.relative_to(old_dir)
                    if rel.parts and rel.parts[0] == "equipes" and old_dir == cfg.local_dir:
                        continue                   # caches d'autres équipes en ligne
                    target = new_dir / f.relative_to(old_dir).parent / f"{new_name}.json"
                    if not target.exists():
                        target.parent.mkdir(parents=True, exist_ok=True)
                        (shutil.move if move else shutil.copy2)(str(f), str(target))
            if not move and self.v_copy.get():
                # fichiers de la 1re version : <serveur>/<monde>.json
                for f in old_dir.glob("*/*.json"):
                    if f.parent.name in ("inventaire", "equipes") or ".corrompu-" in f.name:
                        continue
                    target = new_dir / f.parent.name / f.stem / f"{new_name}.json"
                    if not target.exists():
                        target.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(f, target)
        self.app.team_changed()
        self.destroy()


def main():
    App().run()
