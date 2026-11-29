import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(__file__))
import fake_supabase  # noqa: E402

from chunktracker.inventory import PriceBook  # noqa: E402
from chunktracker.storage import ChunkStore  # noqa: E402
from chunktracker.sync import SupabaseClient, SyncError, SyncThread  # noqa: E402

URL = "http://127.0.0.1:8765"
_srv = fake_supabase.start()


def test_bad_key():
    try:
        SupabaseClient(URL, "mauvaise").test("T")
        assert False
    except SyncError as e:
        assert "Clé refusée" in str(e)


def test_two_players_and_new_pc():
    ra, rb, rc = (Path(tempfile.mkdtemp()) for _ in range(3))
    a = ChunkStore(ra, "Paladium", "Faction", "Alice")
    a.visit(0, 0)
    a.mark(2, 2, "base")
    a.save()
    PriceBook(ra / "inventaire" / "prix", "Alice").set("Diamant", 7.1, "shop")
    SyncThread(ra, "Alice", URL, "cle-test", "T2").cycle()
    sb = SyncThread(rb, "Bob", URL, "cle-test", "T2")
    sb.cycle()
    b = ChunkStore(rb, "Paladium", "Faction", "Bob")
    assert b.is_visited(0, 0) and b.get_mark(2, 2) == "base"
    assert PriceBook(rb / "inventaire" / "prix", "Bob").get("Diamant") == 7.1
    b.visit(5, 5)
    b.save()
    sb.cycle()
    SyncThread(rc, "Alice", URL, "cle-test", "T2").cycle()   # nouveau PC d'Alice
    c = ChunkStore(rc, "Paladium", "Faction", "Alice")
    assert c.stats()["mine"] == 1 and c.visited_by(5, 5) == "Bob"
