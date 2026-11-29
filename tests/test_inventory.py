import tempfile
from pathlib import Path

import numpy as np

from chunktracker.inventory import (IconLibrary, PriceBook, fmt_price, parse_price, split_grid,
                                    total, DEFAULT_PRICES)


def test_prices():
    assert parse_price("1,5") == 1.5
    assert parse_price("...") is None and parse_price("") is None
    assert fmt_price(4604.17) == "4 604,17"
    assert DEFAULT_PRICES["Findium"] == 67.37 and DEFAULT_PRICES["Ficelle"] is None


def test_total_and_missing():
    with tempfile.TemporaryDirectory() as d:
        b = PriceBook(Path(d) / "prix", "moi")
        s, missing = total({"Diamant": 64, "Ficelle": 10, "Charbon": 3}, b)
        assert round(s, 2) == round(64 * 6.47 + 6, 2) and missing == ["Ficelle"]
        b.set("Ficelle", 0.5)
        assert PriceBook(Path(d) / "prix", "moi").get("Ficelle") == 0.5


def test_grid_chest_and_hotbar():
    slots, g = split_grid(9 * 36, 3 * 36)
    assert len(slots) == 27 and g == 2
    slots, g = split_grid(9 * 36, 4 * 36 + 8)      # inventaire + barre rapide (écart de 4 px GUI)
    assert len(slots) == 36 and slots[27].box[1] == 3 * 36 + 8


def test_icon_library():
    with tempfile.TemporaryDirectory() as d:
        lib = IconLibrary(Path(d) / "icones", "moi")
        a = np.full((16, 16, 3), 100, np.float32)
        b = np.full((16, 16, 3), 200, np.float32)
        lib.learn("A", a)
        lib.learn("B", b)
        assert IconLibrary(Path(d) / "icones", "moi").match(a + 2)[0] == "A"
        other = IconLibrary(Path(d) / "icones", "coequipier")   # le coéquipier profite de mes icônes
        assert other.match(b)[0] == "B"
        other.forget("B")
        lib.refresh()
        assert lib.match(b)[0] is None
        assert lib.match(np.full((16, 16, 3), 150, np.float32))[0] is None


def test_prices_team_latest_wins_and_legacy():
    import json, time as _t
    with tempfile.TemporaryDirectory() as d:
        legacy = Path(d) / "prix.json"
        legacy.write_text(json.dumps({**DEFAULT_PRICES, "Diamant": 7.0}))
        a = PriceBook(Path(d) / "prix", "Alice", legacy)
        assert a.get("Diamant") == 7.0 and a.get("Charbon") == 2
        b = PriceBook(Path(d) / "prix", "Bob")
        assert b.get("Diamant") == 7.0
        _t.sleep(0.01)
        b.set("Diamant", 6.9, "shop")
        assert a.refresh() and a.get("Diamant") == 6.9 and "Bob" in a.updated_text("Diamant")
        a.remove("Os")
        b.refresh()
        assert "Os" not in b.prices
