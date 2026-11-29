import datetime as dt
import tempfile
import time
from pathlib import Path

from chunktracker.treasury import Treasury, week_label, week_of

W1 = "2026-11-16"   # lundi
W2 = "2026-11-23"


def test_weeks():
    assert week_of(dt.date(2026, 11, 29)) == W2        # dimanche -> semaine du lundi 23
    assert week_of(dt.date(2026, 11, 23)) == W2
    assert week_label(W2) == "Semaine du 23/11 au 29/11/2026"


def test_table_totals_week_and_remaining():
    with tempfile.TemporaryDirectory() as d:
        t = Treasury(Path(d), "Mathis")
        t.set_due(W1, 1000)
        t.set_due(W2, 1500)
        t.add("entree", 1000, "Bob", day=dt.date(2026, 11, 17))
        t.add("entree", 500, "Bob", day=dt.date(2026, 11, 24))
        t.add("entree", 2500, "Alice", day=dt.date(2026, 11, 18))
        t.add("sortie", 300, note="Achat spawner", day=dt.date(2026, 11, 25))
        rows = {r.name: r for r in t.table(W2)}
        assert rows["Bob"].total == 1500 and rows["Bob"].week == 500 and rows["Bob"].remaining == 1000
        assert rows["Alice"].total == 2500 and rows["Alice"].week == 0 and rows["Alice"].remaining == 0
        assert t.balance() == 3700
        # une semaine plus tôt : Bob était à jour
        assert {r.name: r.remaining for r in t.table(W1)}["Bob"] == 0
        # nouveau membre arrivé en W2 : ne doit que W2
        t.set_member("Charlie", W2)
        assert {r.name: r.remaining for r in t.table(W2)}["Charlie"] == 1500


def test_shared_and_delete_propagates():
    with tempfile.TemporaryDirectory() as d:
        a = Treasury(Path(d), "Mathis")
        b = Treasury(Path(d), "Bob")
        mid = a.add("entree", 100, "bob")
        assert b.refresh() and b.balance() == 100
        time.sleep(0.01)
        b.delete(mid)
        a.refresh()
        assert a.balance() == 0 and a.moves == []


def test_faction_upgrade_withdrawals_not_counted():
    with tempfile.TemporaryDirectory() as d:
        t = Treasury(Path(d), "Mathis")
        t.set_due(W2, 1000)
        t.add("entree", 3000, "Bob", day=dt.date(2026, 11, 24))
        t.add("sortie", 2000, "Bob", day=dt.date(2026, 11, 24))
        mid = t.add("sortie", 500, "Bob", day=dt.date(2026, 11, 25))
        r = {r.name: r for r in t.table(W2)}["Bob"]
        assert (r.deposited, r.withdrawn, r.total, r.week_out, r.remaining) == (3000, 2500, 500, 2500, 500)
        t.set_comment(mid, "Amélioration faction")
        t.add("sortie", 1000, "Bob", day=dt.date(2026, 11, 25), comment="amelioration  FACTION")
        r = {r.name: r for r in t.table(W2)}["Bob"]
        assert (r.withdrawn, r.total, r.week_out, r.remaining) == (2000, 1000, 2000, 0)
        assert t.balance() == -500                          # le solde compte bien tout
        assert "Amélioration faction" in t.comments()


def test_wipe_everything_for_the_team():
    with tempfile.TemporaryDirectory() as d:
        a, b = Treasury(Path(d), "Mathis"), Treasury(Path(d), "Bob")
        b.add("entree", 100, "Bob")
        b.set_due(W2, 50)
        a.refresh()
        a.add("sortie", 30, "Bob", comment="Amélioration faction")
        assert len(a.moves) == 2 and a.members
        time.sleep(0.01)
        a.wipe()
        assert a.moves == [] and a.members == {} and a.dues == {} and a.balance() == 0
        b.refresh()
        assert b.moves == [] and b.members == {}          # effacé aussi chez les coéquipiers
        time.sleep(0.01)
        b.add("entree", 10, "Zed")                       # une nouvelle saisie après compte bien
        a.refresh()
        assert a.balance() == 10 and list(a.members) == ["Zed"]
        a2 = Treasury(Path(d), "Mathis")                 # relancement de l'app : reste effacé
        assert a2.balance() == 10
