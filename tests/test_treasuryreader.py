import datetime as dt
import tempfile
from pathlib import Path

from chunktracker.treasury import Treasury
from chunktracker.treasuryreader import BankRow, apply_plan, parse_bank_line, parse_bank_text, plan_merge, stitch


def imp(t, rows):
    plan = plan_merge(t.bank_known, rows)
    return None if plan is None else t.import_bank(plan)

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


def test_plan_merge_basic():
    known = [R("a", 1).key, R("b", 2).key, R("c", 3).key]
    assert plan_merge(known, [R("x", 9), R("a", 1), R("b", 2)]) == [(0, R("x", 9))]
    assert plan_merge(known, [R("b", 2), R("c", 3), R("old", 4)]) == [(3, R("old", 4))]
    assert plan_merge(known, [R("a", 1), R("b", 2), R("c", 3)]) == []
    assert plan_merge(known, [R("z", 1), R("y", 2)]) is None


def test_import_dedup_between_players():
    with tempfile.TemporaryDirectory() as d:
        a, b = Treasury(Path(d), "Mathis"), Treasury(Path(d), "Tirix")
        screen = parse_bank_text(OCR)
        imp(a, screen)
        imp(b, screen)                                  # b n'a pas encore synchronisé
        a.refresh()
        assert len(a.moves) == 5                        # mêmes identifiants : pas de doublon
        screen2 = [R("Wallkdono", 1000)] + screen[:4]
        assert imp(a, screen2) == 1 and a.balance() == -1400
        a.delete(next(m.id for m in a.moves if m.amount == 1000))
        assert plan_merge(a.bank_known, screen2) == []  # une ligne supprimée n'est pas réimportée


def test_bank_people_become_members():
    with tempfile.TemporaryDirectory() as d:
        t = Treasury(Path(d), "Mathis")
        imp(t, [R("Retireur", -500), R("Donneur", 200, "2026-11-20")])
        assert set(t.members) == {"Retireur", "Donneur"}
        assert t.members["Donneur"]["since"] == "2026-11-16"
        assert {r.name for r in t.table("2026-11-23")} == {"Retireur", "Donneur"}


def test_ocr_tolerance_and_reimport():
    with tempfile.TemporaryDirectory() as d:
        t = Treasury(Path(d), "Mathis")
        imp(t, [R("TirixL2L", 100), R("Bob", -50)])
        assert imp(t, [R("TirixL2b", 30), R("TirixL2L", 100), R("Bob", -50)]) == 1   # pseudo mal lu
        assert set(t.members) == {"TirixL2L", "Bob"}
        mid = next(m.id for m in t.moves if m.amount == 50)
        t.set_comment(mid, "Amélioration faction")
        t.reset_bank()
        assert t.moves == [] and t.bank_known == []
        assert imp(t, [R("TirixL2L", 30), R("TirixL2L", 100), R("Bob", -50)]) == 3
        assert next(m for m in t.moves if m.amount == 50).comment == "Amélioration faction"


# la vraie banque de Mathis (d'après son journal du 29/11), de la plus récente à la plus ancienne
REAL = [R("TirixL2L", -10000), R("TirixL2L", 20000), R("TirixL2L", -20000), R("Wallkdono", 5600),
        R("Wallkdono", -5600), R("Wallkdono", 3600), R("Wallkdono", 2000), R("bibouleg", 2500),
        R("shadow0303", 5001), R("TirixL2L", 5000), R("vadami_tv", 1000), R("TirixL2L", -5000),
        R("TirixL2L", 1000), R("Wallkdono", 2000), R("TirixL2L", 1000), R("bibouleg", 1, "2026-11-28"),
        R("TirixL2L", 1000, "2026-11-28"), R("shadow0303", 1, "2026-11-28"), R("vadami_tv", 1, "2026-11-28")]


def test_real_bank_pages_with_one_row_overlap_and_dropped_rows():
    """Molette = presque une page ; l'OCR saute parfois une ligne (vadami_tv, +20 000)."""
    def drop(rows, *people_amounts):
        return [r for r in rows if (r.person, r.amount) not in people_amounts]
    screens = [drop(REAL[0:7], ("TirixL2L", 20000)),          # 1er écran : une ligne sautée
               REAL[6:13], drop(REAL[12:19], ("vadami_tv", 1)),
               REAL[0:7]]                                     # on remonte : la ligne sautée revient
    with tempfile.TemporaryDirectory() as d:
        t = Treasury(Path(d), "Mathis")
        session = []
        for sc in screens:
            for _ in range(2):                                 # chaque écran est lu plusieurs fois
                session = stitch(session, sc)
                assert imp(t, session) is not None
        got = [(m.member, m.day, m.amount if m.kind == "entree" else -m.amount) for m in
               sorted(t.moves, key=lambda m: -t._raw[m.id]["bank_seq"])]
        want = [(r.person, r.day, r.amount) for r in REAL if (r.person, r.amount) != ("vadami_tv", 1)]
        assert got == want


def test_false_single_anchor_rejected():
    known = [r.key for r in REAL[12:19]]          # partie basse déjà importée
    seen = REAL[6:11]                              # partie haute : W+2000 n'est PAS le même que plus bas
    assert plan_merge(known, seen) is None


def test_name_with_space():
    assert parse_bank_line("vadami tv [membre] 29 nov., 2026 +1 000 $").person == "vadami_tv"
    assert parse_bank_line("4 Bob_42 [membre] 29 nov., 2026 +1 000 $").person == "Bob_42"


def test_import_stops_at_known_and_flags_doubts():
    from chunktracker.treasuryreader import candidates
    with tempfile.TemporaryDirectory() as d:
        t = Treasury(Path(d), "Mathis")
        # 1re importation : tout, descendu jusqu'en bas
        session = []
        for sc in (REAL[0:7], REAL[6:13], REAL[12:19]):
            session = stitch(session, sc)
        cands, reached = candidates(t.bank_known, session)
        assert not reached and len(cands) == 19
        assert {c.row.amount for c in cands if c.doubt} == {1000, 2000}   # T+1000 et W+2000 deux fois le même jour
        t.import_bank([(0, c.row) for c in cands])
        # le lendemain : 3 nouvelles lignes en haut, on s'arrête à la dernière donnée connue
        new = [R("Zed", 50, "2026-11-30"), R("TirixL2L", -10000), R("Zed", 70, "2026-11-30")]
        session = stitch([], new + REAL[0:4])
        cands, reached = candidates(t.bank_known, session)
        assert reached and [c.row for c in cands] == new
        assert [bool(c.doubt) for c in cands] == [False, True, False]   # -10 000 déjà vu ce jour-là
        # la dernière donnée connue sautée par l'OCR : on s'arrête quand même
        cands, reached = candidates(t.bank_known, stitch([], new + REAL[1:5]))
        assert reached and [c.row for c in cands] == new
        t.import_bank([(0, c.row) for c in cands])
        assert [m.member for m in sorted(t.moves, key=lambda m: -t._raw[m.id]["bank_seq"])][:4] == \
            ["Zed", "TirixL2L", "Zed", "TirixL2L"]
