"""Trésorerie de faction : entrées (dons des membres), sorties, cotisation due par semaine.

Données partagées comme le reste (un fichier par joueur, fusionnés) :
    <dossier>/faction/tresorerie/<pseudo>.json
Chaque mouvement a un identifiant unique ; une suppression est gardée comme « supprimé »
pour qu'elle se propage aussi chez les autres. Pour les cotisations et les membres,
la modification la plus récente gagne.

Semaines : du lundi au dimanche (semaine ISO), identifiées par la date du lundi « AAAA-MM-JJ ».
"""
from __future__ import annotations

import datetime as dt
import hashlib
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .inventory import TeamFolder


def week_of(day: dt.date) -> str:
    return (day - dt.timedelta(days=day.weekday())).isoformat()


def week_label(week: str) -> str:
    d = dt.date.fromisoformat(week)
    end = d + dt.timedelta(days=6)
    return f"Semaine du {d.strftime('%d/%m')} au {end.strftime('%d/%m/%Y')}"


def shift_week(week: str, n: int) -> str:
    return (dt.date.fromisoformat(week) + dt.timedelta(weeks=n)).isoformat()


def weeks_between(first: str, last: str) -> list[str]:
    out, w = [], first
    while w <= last:
        out.append(w)
        w = shift_week(w, 1)
    return out


FACTION_COMMENT = "Amélioration faction"
DEFAULT_COMMENTS = [FACTION_COMMENT]


def is_faction_comment(comment: str) -> bool:
    import unicodedata
    c = unicodedata.normalize("NFD", comment or "")
    c = "".join(ch for ch in c if unicodedata.category(ch) != "Mn").lower().split()
    return c == ["amelioration", "faction"]


def norm_member(name: str) -> str:
    return " ".join((name or "").split())


@dataclass
class Move:
    id: str
    kind: str          # "entree" | "sortie"
    amount: float      # toujours positif
    day: str           # AAAA-MM-JJ
    member: str        # donneur (entrée) ou personne qui a retiré (sortie, optionnel)
    note: str
    by: str            # joueur qui l'a saisi
    at: float
    comment: str = ""  # commentaire choisi dans la liste (ex. « Amélioration faction »)

    @property
    def for_faction(self) -> bool:
        """Retrait fait pour la faction : il ne compte pas contre le membre qui l'a fait."""
        return self.kind == "sortie" and is_faction_comment(self.comment)

    @property
    def week(self) -> str:
        return week_of(dt.date.fromisoformat(self.day))


@dataclass
class MemberRow:
    name: str
    total: float        # total donné depuis le début
    week: float         # donné pendant la semaine affichée
    due: float          # total dû jusqu'à la semaine affichée (incluse)
    given_until: float  # total donné jusqu'à la semaine affichée (incluse)
    deposited: float = 0.0   # total déposé (sans les retraits)
    withdrawn: float = 0.0   # total retiré par ce membre
    week_in: float = 0.0     # déposé pendant la semaine affichée
    week_out: float = 0.0    # retiré pendant la semaine affichée

    @property
    def remaining(self) -> float:
        return max(0.0, round(self.due - self.given_until, 2))


EDITOR_ROLES = ("chef", "admin")


class Treasury:
    def __init__(self, folder: Path, player: str = "moi", roles: Optional[dict] = None):
        self.team = TeamFolder(folder, player)
        self.player = self.team.player
        # rôles de l'équipe {pseudo en minuscules: "chef" | "admin" | "membre"} ; None = pas de rôles
        self.roles = roles
        own = self.team.own({})
        self.mine: dict = {"moves": own.get("moves", {}), "dues": own.get("dues", {}),
                           "members": own.get("members", {}), "wiped_at": own.get("wiped_at", 0)}
        self.team.changed()
        self._merge()

    def is_editor(self, player: str) -> bool:
        return self.roles is None or self.roles.get((player or "").lower()) in EDITOR_ROLES

    @property
    def can_edit(self) -> bool:
        """Ce joueur peut-il modifier la trésorerie (chef ou admin, ou équipe sans rôles) ?"""
        return self.is_editor(self.player)

    @property
    def role(self) -> str:
        return "" if self.roles is None else self.roles.get(self.player.lower(), "membre")

    def _check_edit(self):
        if not self.can_edit:
            raise PermissionError("Seuls le chef et les admins peuvent modifier la trésorerie.")

    # ---------- fusion ----------
    def _merge(self):
        # seules les données des chefs / admins comptent : ce qu'un membre écrirait est ignoré par tous
        sources = [d for p, d in [(self.player, self.mine)] + list(self.team.others().items())
                   if self.is_editor(p)]
        moves: dict[str, dict] = {}
        dues: dict[str, dict] = {}
        members: dict[str, dict] = {}
        # « Tout effacer » : tout ce qui a été saisi avant la remise à zéro la plus récente (par n'importe
        # quel joueur de l'équipe) est ignoré
        self.wiped_at = max((float(d.get("wiped_at") or 0) for d in sources), default=0.0)
        epoch = self.wiped_at
        for d in sources:
            for mid, m in (d.get("moves") or {}).items():
                if m.get("at", 0) <= epoch:
                    continue
                if mid not in moves or m.get("at", 0) > moves[mid].get("at", 0):
                    moves[mid] = m
            for w, e in (d.get("dues") or {}).items():
                if e.get("at", 0) <= epoch:
                    continue
                if w not in dues or e.get("at", 0) > dues[w].get("at", 0):
                    dues[w] = e
            for n, e in (d.get("members") or {}).items():
                if e.get("at", 0) <= epoch:
                    continue
                if n not in members or e.get("at", 0) > members[n].get("at", 0):
                    members[n] = e
        self.moves = sorted(
            (Move(id=k, kind=m["kind"], amount=float(m["amount"]), day=m["day"], member=m.get("member", ""),
                  note=m.get("note", ""), by=m.get("by", ""), at=m.get("at", 0),
                  comment=m.get("comment", ""))
             for k, m in moves.items() if not m.get("del")),
            key=lambda m: (m.day, m.at))
        # historique de la banque déjà importé (lignes supprimées comprises, pour ne pas les réimporter),
        # du plus récent au plus ancien
        self._raw = moves
        bank = sorted((m for m in moves.values() if "bank_seq" in m and not m.get("bank_reset")),
                      key=lambda m: -m["bank_seq"])
        self.bank_known = [(m.get("member", "").lower(), m["day"],
                            float(m["amount"]) if m["kind"] == "entree" else -float(m["amount"])) for m in bank]
        self.bank_seqs = [float(m["bank_seq"]) for m in bank]
        self.dues = {w: float(e["amount"]) for w, e in dues.items() if e.get("amount") is not None}
        self.members = {n: e for n, e in members.items() if not e.get("del")}

    def refresh(self) -> bool:
        if self.team.changed():
            self._merge()
            return True
        return False

    def save(self):
        self.team.write({"player": self.player, **self.mine})
        self._merge()

    # ---------- saisie ----------
    def add(self, kind: str, amount: float, member: str = "", note: str = "",
            day: Optional[dt.date] = None, comment: str = "") -> str:
        self._check_edit()
        if kind not in ("entree", "sortie"):
            raise ValueError(kind)
        if amount <= 0:
            raise ValueError("Le montant doit être positif")
        member = norm_member(member)
        if kind == "entree" and not member:
            raise ValueError("Indique qui a donné l'argent")
        mid = uuid.uuid4().hex[:12]
        self.mine["moves"][mid] = {"kind": kind, "amount": round(float(amount), 2),
                                   "day": (day or dt.date.today()).isoformat(), "member": member,
                                   "note": note.strip(), "by": self.player, "at": time.time(),
                                   "comment": (comment or "").strip()}
        if member and self.member_key(member) is None:
            self._set_member(member, week_of(day or dt.date.today()))
        self.save()
        return mid

    def delete(self, move_id: str):
        self._check_edit()
        cur = self._raw.get(move_id)
        if cur is None or cur.get("del"):
            return
        self.mine["moves"][move_id] = {**cur, "at": time.time(), "del": True}
        self.save()

    def wipe(self):
        """Repart complètement à zéro, pour toute l'équipe : mouvements, membres, montants dus."""
        self._check_edit()
        self.mine = {"moves": {}, "dues": {}, "members": {}, "wiped_at": time.time()}
        self.save()

    def reset_bank(self, keep_comments: bool = True):
        """Oublie les lignes importées depuis la banque (pour les relire). Elles sont marquées supprimées
        et ne servent plus de repère ; les lignes relues reprennent leurs commentaires."""
        self._check_edit()
        now = time.time()
        for mid, m in self._raw.items():
            if "bank_seq" in m and not m.get("bank_reset"):
                self.mine["moves"][mid] = {**m, "at": now, "del": True, "bank_reset": True,
                                           **({} if keep_comments else {"comment": ""})}
        self.save()

    def set_comment(self, move_id: str, comment: str):
        self._check_edit()
        cur = self._raw.get(move_id)
        if cur is None or cur.get("del"):
            return
        self.mine["moves"][move_id] = {**cur, "comment": (comment or "").strip(), "at": time.time()}
        self.save()

    def comments(self) -> list[str]:
        """Liste déroulante : commentaires par défaut + ceux déjà utilisés par l'équipe."""
        used = {m.comment for m in self.moves if m.comment}
        extra = sorted((c for c in used if not any(c.lower() == d.lower() for d in DEFAULT_COMMENTS)), key=str.lower)
        return [""] + DEFAULT_COMMENTS + extra

    def set_due(self, week: str, amount: Optional[float]):
        """Montant que chaque membre doit donner pour cette semaine (None = rien de dû)."""
        self._check_edit()
        self.mine["dues"][week] = {"amount": None if amount is None else round(float(amount), 2),
                                   "at": time.time(), "by": self.player}
        self.save()

    def _set_member(self, name: str, since_week: str, delete: bool = False):
        self.mine["members"][norm_member(name)] = {"since": since_week, "at": time.time(), "by": self.player,
                                                   "del": delete}

    def set_member(self, name: str, since_week: str):
        self._check_edit()
        self._set_member(name, since_week)
        self.save()

    def remove_member(self, name: str):
        self._check_edit()
        self._set_member(name, self.members.get(name, {}).get("since", week_of(dt.date.today())), delete=True)
        self.save()

    def similar_member(self, name: str) -> Optional[str]:
        """Membre connu dont le pseudo ne diffère que d'une lettre mal lue (OCR)."""
        from .treasuryreader import similar_name
        hits = [n for n in self.members if similar_name(n, norm_member(name))]
        return hits[0] if len(hits) == 1 else None

    def member_key(self, name: str) -> Optional[str]:
        low = norm_member(name).lower()
        return next((n for n in self.members if n.lower() == low), None)

    def import_bank(self, plan: list) -> int:
        """Ajoute des lignes lues dans l'historique de la banque : `plan` = [(index, ligne)] venant de
        treasuryreader.plan_merge (la ligne se place juste avant bank_known[index]).
        Les identifiants ne dépendent que du contenu et de la position : deux joueurs qui importent
        les mêmes lignes produisent les mêmes mouvements (pas de doublon après synchro)."""
        self._check_edit()
        self._comments_by_key: dict = {}
        for m in sorted(self._raw.values(), key=lambda m: -m.get("bank_seq", 0)):
            if m.get("bank_reset") and m.get("comment"):
                amt = float(m["amount"]) if m["kind"] == "entree" else -float(m["amount"])
                self._comments_by_key.setdefault((m.get("member", "").lower(), m["day"], amt), []).append(m["comment"])
        seqs = self.bank_seqs
        groups: dict[int, list] = {}
        for idx, r in plan:
            groups.setdefault(idx, []).append(r)
        rows = []
        for idx, rs in groups.items():
            n = len(rs)
            newer = seqs[idx - 1] if idx > 0 and seqs else None
            older = seqs[idx] if idx < len(seqs) else None
            for k, r in enumerate(rs):
                if newer is None and older is None:
                    seq = float(n - k)
                elif newer is None:
                    seq = older + (n - k)
                elif older is None:
                    seq = newer - (k + 1)
                else:
                    seq = newer - (k + 1) * (newer - older) / (n + 1)
                rows.append((round(seq, 6), r))
        now = time.time()
        for seq, r in rows:
            kind = "entree" if r.amount > 0 else "sortie"
            name = self.member_key(r.person) or self.similar_member(r.person) or norm_member(r.person)
            mid = "b" + hashlib.sha1(f"{seq:.6f}|{name.lower()}|{r.day}|{r.amount}".encode()).hexdigest()[:11]
            old = self._raw.get(mid) or {}
            self.mine["moves"][mid] = {"kind": kind, "amount": round(abs(r.amount), 2), "day": r.day,
                                       "member": name, "note": "banque de faction", "by": self.player,
                                       "at": now, "bank_seq": seq, "comment": old.get("comment", "")}
            if not old.get("comment"):   # garde le commentaire d'une ligne identique déjà importée avant
                same = self._comments_by_key.get((name.lower(), r.day, r.amount))
                if same:
                    self.mine["moves"][mid]["comment"] = same.pop(0)
            # toute personne vue dans la banque devient membre (dépôt ou retrait), arrivée = sa plus
            # ancienne ligne connue
            wk = week_of(dt.date.fromisoformat(r.day))
            key = self.member_key(name)
            if key is None:
                self._set_member(name, wk)
            elif (self.members.get(key, {}).get("since") or wk) > wk and key in self.mine["members"]:
                self._set_member(key, wk)
        if rows:
            self.save()
        return len(rows)

    # ---------- calculs ----------
    def balance(self) -> float:
        return round(sum(m.amount if m.kind == "entree" else -m.amount for m in self.moves), 2)

    def totals(self) -> tuple[float, float]:
        """(total des entrées, total des sorties)."""
        return (round(sum(m.amount for m in self.moves if m.kind == "entree"), 2),
                round(sum(m.amount for m in self.moves if m.kind == "sortie"), 2))

    def due_for(self, week: str) -> float:
        return self.dues.get(week, 0.0)

    def table(self, week: str) -> list[MemberRow]:
        """Une ligne par membre (membres déclarés + toute personne ayant donné)."""
        names = {n: e.get("since") for n, e in self.members.items()}
        for m in self.moves:
            if m.kind == "entree" and self.member_key(m.member) is None and m.member not in names:
                names[m.member] = m.week
        rows = []
        for name, since in names.items():
            low = name.lower()
            # ses retraits sont déduits de ce qu'il a donné (choix de Mathis, 29/11/2026)
            # les retraits « Amélioration faction » ne comptent pas contre le membre
            own = [m for m in self.moves if m.member.lower() == low and not m.for_faction]
            gifts = [m for m in own if m.kind == "entree"]
            since = since or (gifts[0].week if gifts else week)
            due = sum(self.dues.get(w, 0.0) for w in weeks_between(since, week)) if since <= week else 0.0

            def net(ms):
                return round(sum(m.amount if m.kind == "entree" else -m.amount for m in ms), 2)

            rows.append(MemberRow(
                name=name,
                total=net(own),
                week=net(m for m in own if m.week == week),
                due=round(due, 2),
                given_until=net(m for m in own if m.week <= week),
                deposited=round(sum(m.amount for m in own if m.kind == "entree"), 2),
                withdrawn=round(sum(m.amount for m in own if m.kind == "sortie"), 2),
                week_in=round(sum(m.amount for m in own if m.kind == "entree" and m.week == week), 2),
                week_out=round(sum(m.amount for m in own if m.kind == "sortie" and m.week == week), 2)))
        rows.sort(key=lambda r: (-r.remaining, r.name.lower()))
        return rows

    def weekly_matrix(self) -> tuple[list[str], dict[str, dict[str, float]]]:
        """(semaines, {membre: {semaine: montant}}) pour le détail par semaine."""
        weeks = sorted({m.week for m in self.moves if m.kind == "entree"} | set(self.dues))
        mat: dict[str, dict[str, float]] = {}
        for m in self.moves:
            if not m.for_faction and (m.kind == "entree" or self.member_key(m.member)):
                key = self.member_key(m.member) or m.member
                row = mat.setdefault(key, {})
                row[m.week] = round(row.get(m.week, 0.0) + (m.amount if m.kind == "entree" else -m.amount), 2)
        for n in self.members:
            mat.setdefault(n, {})
        return weeks, mat

    def export_csv(self, out: Path, week: str):
        from .inventory import fmt_price
        lines = [f"Trésorerie — {week_label(week)};;;", f"Solde de la faction;{fmt_price(self.balance())};;",
                 f"Montant dû cette semaine;{fmt_price(self.due_for(week))};;", "",
                 "Membre;Total déposé;Retiré cette semaine;Donné cette semaine;Reste à donner"]
        for r in self.table(week):
            lines.append(f"{r.name};{fmt_price(r.deposited)};{fmt_price(r.week_out)};{fmt_price(r.week_in)};"
                         f"{fmt_price(r.remaining)}")
        lines += ["", "Date;Type;Membre;Montant;Note;Commentaire;Saisi par"]
        for m in self.moves:
            lines.append(f"{m.day};{'Entrée' if m.kind == 'entree' else 'Sortie'};{m.member};"
                         f"{'' if m.kind == 'entree' else '-'}{fmt_price(m.amount)};{m.note.replace(';', ',')};{m.comment.replace(';', ',')};{m.by}")
        Path(out).write_text("\n".join(lines), encoding="utf-8-sig")
