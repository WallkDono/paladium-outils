import datetime as dt
import tempfile
from pathlib import Path

from chunktracker.treasury import Treasury
from chunktracker.treasuryreader import BankRow, align, new_rows, parse_bank_line, parse_bank_text

OCR = """= TirixL2L [leader] 29 nov., 2026 -10 000 $
4 TirixL2L [leader] 29 nov., 2026 +20 000 $ |
i! TirixL2L [leader] 29 nov., 2026 -20 000 $
= Wallkdono [admin] 29 nov., 2026 +5 600 $
== Wallkdono [admin] 29 nov., 2026 +2 000 $"""


def R(p, a, d="2026-11-29"):
    return BankRow(p, "x", d, a)


def test_parse_bank():
    rows = parse_bank_text(OCR)
    assert [(r.person, r.amount, r.day) for r in rows] == [
        ("TirixL2L", -10000, "2026-11-29"), ("TirixL2L", 20000, "2026-11-29"), ("TirixL2L", -20000, "2026-11-29"),
        ("Wallkdono", 5600, "2026-11-29"), ("Wallkdono", 2000, "2026-11-29")]
    assert parse_bank_line("Bob [membre] 3 déc., 2026 +1 250,50 $").amount == 1250.5
    assert parse_bank_line("Bob [membre] 3 févr., 2027 -12 $").day == "2027-02-03"
    assert parse_bank_line("Bob [membre] 3 déc., 2026 1 250 $") is None      # signe illisible
    assert parse_bank_line("PERSONNE GRADE DATE MONTANT") is None


def test_align_and_new_rows():
    known = [R("a", 1).key, R("b", 2).key, R("c", 3).key]
    seen = [R("x", 9), R("a", 1), R("b", 2)]
    assert align(known, [r.key for r in seen]) == -1
    top, older = new_rows(known, seen)
    assert top == [R("x", 9)] and older == []
    top, older = new_rows(known, [R("b", 2), R("c", 3), R("old", 4)])
    assert top == [] and older == [R("old", 4)]
    assert new_rows(known, [R("a", 1), R("b", 2), R("c", 3)]) == ([], [])
    assert new_rows(known, [R("z", 1), R("y", 2)]) is None


def test_import_dedup_between_players():
    with tempfile.TemporaryDirectory() as d:
        a, b = Treasury(Path(d), "Mathis"), Treasury(Path(d), "Tirix")
        screen = parse_bank_text(OCR)
        top, older = new_rows(a.bank_known, screen)
        a.import_bank(top, older)
        top, older = new_rows(b.bank_known, screen)   # b n'a pas encore synchronisé
        b.import_bank(top, older)
        a.refresh()
        assert len(a.moves) == 5                        # mêmes identifiants : pas de doublon
        assert a.balance() == -2400
        rows = {r.name: r for r in a.table("2026-11-23")}
        assert rows["TirixL2L"].total == -10000 and rows["Wallkdono"].total == 7600
        # nouvelle ligne en haut
        screen2 = [R("Wallkdono", 1000)] + screen[:4]
        top, older = new_rows(a.bank_known, screen2)
        assert len(top) == 1 and a.import_bank(top, older) == 1 and a.balance() == -1400
        # une ligne supprimée n'est pas réimportée
        a.delete(next(m.id for m in a.moves if m.amount == 1000))
        assert new_rows(a.bank_known, screen2) == ([], [])


def test_bank_people_become_members():
    with tempfile.TemporaryDirectory() as d:
        t = Treasury(Path(d), "Mathis")
        t.import_bank([R("Retireur", -500), R("Donneur", 200, "2026-11-20")], [])
        assert set(t.members) == {"Retireur", "Donneur"}
        assert t.members["Donneur"]["since"] == "2026-11-16"
        assert {r.name for r in t.table("2026-11-23")} == {"Retireur", "Donneur"}


def test_ocr_tolerance_and_reimport():
    known = [R("TirixL2L", 1).key, R("Wallkdono", 2).key, R("Wallkdono", 3).key, R("Bob", 4).key]
    seen = [R("Neuf", 9), R("TirixL2b", 1), R("WaIlkdono", 2), R("Wallkdono", 3)]
    assert align(known, [r.key for r in seen]) == -1
    assert align(known, [R("x", 7).key, R("y", 8).key]) is None
    with tempfile.TemporaryDirectory() as d:
        t = Treasury(Path(d), "Mathis")
        t.import_bank([R("TirixL2L", 100), R("Bob", -50)], [])
        t.import_bank([R("TirixL2b", 30)], [])                  # pseudo mal lu -> membre existant
        assert set(t.members) == {"TirixL2L", "Bob"}
        mid = next(m.id for m in t.moves if m.amount == 50)
        t.set_comment(mid, "Amélioration faction")
        t.reset_bank()
        assert t.moves == [] and t.bank_known == []
        top, older = new_rows(t.bank_known, [R("TirixL2L", 30), R("TirixL2L", 100), R("Bob", -50)])
        assert t.import_bank(top, older) == 3 and len(t.moves) == 3
        assert next(m for m in t.moves if m.amount == 50).comment == "Amélioration faction"
