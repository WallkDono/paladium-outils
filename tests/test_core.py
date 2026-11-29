import tempfile
from pathlib import Path

from chunktracker.parser import parse_position
from chunktracker.storage import ChunkStore
from chunktracker.tracker import Confirmer
from chunktracker.winutil import parse_hotkey


def test_f3_1710():
    t = "Minecraft 1.7.10 (60 fps)\nx: -1234.56789 (-1235) // c: -78 (13)\ny: 64.000 (feet pos, 65.620 eyes pos)\nz: 456.12000 (456) // c: 28 (8)\nf: 2 (NORTH) / 180.0"
    p = parse_position(t)
    assert p.block_x == -1235 and p.block_z == 456 and p.chunk == (-78, 28) and p.y == 64


def test_f3_ocr_noise():
    t = "x: -12O4.5 (-12O5) // c: -76 (3)\nz: 3.0 (3) // c: 0 (3)"
    p = parse_position(t)
    assert p.chunk == (-76, 0)


def test_f3_contradicting_chunk_uses_block():
    p = parse_position("x: 100.5 (100) // c: 9 (4)\nz: -1.5 (-2) // c: -1 (14)")
    assert p.chunk == (6, -1)


def test_negative_rounding():
    p = parse_position("x: -0.3\nz: -16.0")
    assert p.chunk == (-1, -1)
    p = parse_position("x: -16.01\nz: 15.99")
    assert p.chunk == (-2, 0)


def test_new_formats():
    assert parse_position("XYZ: 100.5 / 64.0 / -200.2").chunk == (6, -13)
    assert parse_position("Block: 33 70 -17").chunk == (2, -2)
    assert parse_position("X: 1500 Y: 64 Z: -3000").chunk == (93, -188)
    assert parse_position("X 1500 | Y 64 | Z -3000").chunk == (93, -188)


def test_garbage():
    assert parse_position("") is None
    assert parse_position("Minecraft 1.7.10 (61 fps)") is None


def test_store_roundtrip():
    with tempfile.TemporaryDirectory() as d:
        s = ChunkStore(Path(d), "Paladium", "Faction")
        assert s.visit(1, 2) == 1
        assert s.visit(1, 2) == 0
        assert s.visit(0, 0, radius=1) == 9
        s.mark(5, 5, "base", "grosse base")
        assert s.cycle_mark(5, 5) == "revoir"
        s.save()
        s2 = ChunkStore(Path(d), "Paladium", "Faction")
        assert s2.is_visited(1, 2) and s2.get_mark(5, 5) == "revoir"
        assert s2.stats()["visited"] == 10
        s2.export_csv(Path(d) / "out.csv")
        assert "5;5;80;80" in (Path(d) / "out.csv").read_text(encoding="utf-8-sig")


def test_corrupt_file_kept():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "S" / "W" / "moi.json"
        p.parent.mkdir(parents=True)
        p.write_text("{pas du json")
        s = ChunkStore(Path(d), "S", "W")
        assert s.stats()["visited"] == 0
        assert list(p.parent.glob("*.corrompu-*"))


def test_confirmer():
    c = Confirmer(needed=2)
    assert c.feed((0, 0)) is None
    assert c.feed((0, 0)) == (0, 0)
    assert c.feed((50, 50)) is None      # grand saut : 3 lectures
    assert c.feed((50, 50)) is None
    assert c.feed((50, 50)) == (50, 50)
    assert c.feed((51, 50)) is None
    assert c.feed(None) is None
    assert c.feed((51, 50)) == (51, 50)


def test_hotkeys():
    assert parse_hotkey("F6") == (0, 0x75)
    assert parse_hotkey("ctrl+shift+F6") == (6, 0x75)
    assert parse_hotkey("Num1") == (0, 0x61)
    assert parse_hotkey("Truc+F6") is None


def test_team_merge():
    import time as _t
    with tempfile.TemporaryDirectory() as d:
        a = ChunkStore(Path(d), "Paladium", "Faction", "Alice")
        b = ChunkStore(Path(d), "Paladium", "Faction", "Bob")
        a.visit(0, 0); a.mark(5, 5, "base"); a.save()
        b.visit(1, 0); b.save()
        assert b.refresh_others() and a.refresh_others()
        assert a.is_visited(1, 0) and b.is_visited(0, 0)
        assert b.visited_by(0, 0) == "Alice" and b.get_mark(5, 5) == "base"
        assert b.visit(0, 0) == 0          # déjà visité par l'équipe : pas « nouveau »
        _t.sleep(0.01)
        b.mark(5, 5, None); b.save()        # Bob retire la marque d'Alice : la plus récente gagne
        a.refresh_others()
        assert a.get_mark(5, 5) is None
        b.unvisit(0, 0); b.save(); a.refresh_others()
        assert not a.is_visited(0, 0)
        st = a.stats()
        assert st["players"] == 2 and st["visited"] == 1


def test_legacy_v1_file_is_reused():
    import json
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "S").mkdir()
        (Path(d) / "S" / "W.json").write_text(json.dumps({"visited": {"3,4": {"first": 1, "last": 1, "n": 1}},
                                                          "marks": {"3,4": {"type": "base", "note": ""}}}))
        s = ChunkStore(Path(d), "S", "W", "Mathis")
        assert s.is_visited(3, 4) and s.get_mark(3, 4) == "base"
        s.save()
        assert (Path(d) / "S" / "W" / "Mathis.json").exists()


def test_game_window_match():
    from chunktracker.winutil import title_matches, game_active, configure_game
    assert title_matches("Paladium - WallkDono", 10, "Paladium - ", 99)
    assert not title_matches("Paladium Games Launcher", 10, "Paladium - ", 99)
    assert not title_matches("Paladium Games Launcher", 10, "Paladium", 99)
    assert not title_matches("Wiki Paladium - Google Chrome", 10, "Paladium - ", 99)
    assert title_matches("Paladium - 1.7.10", 10, "Paladium", 99)
    assert title_matches("PALADIUM", 10, "paladium", 99)
    assert not title_matches("Paladium Outils 1.1.0", 99, "Paladium", 99)   # notre propre fenêtre
    assert not title_matches("Discord", 10, "Paladium", 99)
    assert not title_matches("", 10, "Paladium", 99)
    configure_game(True, "")
    assert game_active()  # hors Windows : toujours actif
