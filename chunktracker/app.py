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
        self._build()
        self.start_sync()
        self.root.after(1000, self._sync_status)
        self.root.after(1500, self.check_update)
        self.root.protocol("WM_DELETE_WINDOW", self.quit)

    def _build(self):
        head = tk.Frame(self.root, bg=theme.BG)
        head.pack(fill="x", padx=20, pady=(18, 6))
        theme.label(head, APP_NAME, font=theme.FONT_T, fg=theme.ACCENT).pack(anchor="w")
        theme.label(head, "Choisis un outil. D'autres modules pourront être ajoutés ici.",
                    muted=True).pack(anchor="w")

        grid = tk.Frame(self.root, bg=theme.BG)
        grid.pack(fill="both", expand=True, padx=20, pady=10)
        for i, mod in enumerate(MODULES):
            self._card(grid, mod).grid(row=i // 2, column=i % 2, sticky="nsew", padx=6, pady=6)
        grid.columnconfigure(0, weight=1)
        grid.columnconfigure(1, weight=1)

        foot = tk.Frame(self.root, bg=theme.BG)
        foot.pack(fill="x", padx=20, pady=(0, 14))
        self.l_team = theme.label(foot, "", muted=True, font=theme.FONT_S, justify="left")
        self.l_team.pack(side="left")
        theme.button(foot, "Quitter", self.quit).pack(side="right")
        theme.button(foot, "Équipe / partage…", self.open_team).pack(side="right", padx=8)
        theme.button(foot, f"Mise à jour (v{VERSION})", lambda: self.check_update(manual=True)).pack(side="right")
        self._team_info()

    def _card(self, parent, mod) -> tk.Frame:
        ready = getattr(mod, "READY", True)
        card = theme.panel(parent, padx=14, pady=12)
        top = tk.Frame(card, bg=theme.PANEL)
        top.pack(fill="x")
        tk.Label(top, text=mod.ICON, bg=theme.PANEL_HI, fg=theme.ACCENT if ready else theme.MUTED,
                 font=("Segoe UI Emoji", 16), width=3).pack(side="left")
        theme.label(top, mod.NAME, font=theme.FONT_B, fg=theme.FG if ready else theme.MUTED
                    ).pack(side="left", padx=10)
        theme.label(card, mod.DESCRIPTION, muted=True, wraplength=190, justify="left",
                    font=theme.FONT_S).pack(anchor="w", pady=(8, 10))
        if ready:
            theme.button(card, "Ouvrir", lambda m=mod: self.open_module(m), primary=True).pack(anchor="w")
        else:
            theme.label(card, "Bientôt", muted=True, font=theme.FONT_S).pack(anchor="w")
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
        if c.sync_ok:
            from .sync import SyncThread
            sy = c["sync"]
            c.data_dir.mkdir(parents=True, exist_ok=True)
            self.sync = SyncThread(c.data_dir, c.player, sy["url"], sy["key"], sy["team"])
            self.sync.start()

    def _sync_status(self):
        if self.root.winfo_exists():
            self._team_info()
            self.root.after(3000, self._sync_status)

    def _team_info(self):
        c = self.config
        if c.sync_ok:
            st = self.sync.status if self.sync else "arrêtée"
            txt = f"Joueur : {c.player}  ·  synchro en ligne (équipe « {c['sync']['team']} ») : {st}"
        elif c.shared_ok:
            txt = f"Joueur : {c.player}  ·  données partagées avec l'équipe"
        elif (c.get("shared_dir") or "").strip():
            txt = f"Joueur : {c.player}  ·  ⚠ dossier partagé introuvable, données locales"
        else:
            txt = f"Joueur : {c.player}  ·  données sur ce PC seulement"
        self.l_team.configure(text=txt + "\nOutil externe : lit seulement l'écran, ne touche pas au jeu.")

    def open_team(self):
        TeamDialog(self)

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
        self.l_test = theme.label(p, "Le même URL, la même clé et le même code d'équipe pour tous les joueurs.",
                                  muted=True, bg=theme.PANEL, font=theme.FONT_S, wraplength=480, justify="left")
        self.l_test.grid(row=7, column=0, columnspan=3, sticky="w", padx=(20, 0))
        self.online += [self.b_test]

        radio("Dossier partagé (Google Drive, OneDrive, Dropbox…)", "dossier", 8)
        self.v_dir = tk.StringVar(value=cfg.get("shared_dir") or "")
        l2 = theme.label(p, "Dossier", bg=theme.PANEL)
        l2.grid(row=9, column=0, sticky="w", padx=(20, 0))
        e2 = theme.entry(p, self.v_dir, 44)
        e2.grid(row=9, column=1, sticky="w", pady=2)
        b2 = theme.button(p, "Parcourir…", self.browse)
        b2.grid(row=9, column=2, padx=6)
        self.folder = [l2, e2, b2]

        self.v_copy = tk.BooleanVar(value=True)
        tk.Checkbutton(p, text="Copier mes données actuelles vers le nouvel emplacement", variable=self.v_copy,
                       bg=theme.PANEL, fg=theme.FG, selectcolor=theme.PANEL_HI, activebackground=theme.PANEL,
                       font=theme.FONT_S).grid(row=10, column=0, columnspan=3, sticky="w", pady=(12, 0))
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
            n = SupabaseClient(url, key).test(team)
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
        cfg["sync"] = {"enabled": mode == "ligne", "url": url, "key": key, "team": team}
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
