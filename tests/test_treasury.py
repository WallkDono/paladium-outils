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
