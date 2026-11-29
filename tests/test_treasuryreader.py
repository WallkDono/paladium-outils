from chunktracker.treasuryreader import Deduper, parse_amount, parse_line, parse_text


def test_parse_lines():
    m = parse_line("[Faction] WallkDono a déposé 1 500$ dans la banque de faction")
    assert (m.kind, m.member, m.amount) == ("entree", "WallkDono", 1500)
    m = parse_line("Bob_42 a retiré 300 $ de la banque")
    assert (m.kind, m.member, m.amount) == ("sortie", "Bob_42", 300)
    m = parse_line("Vous avez déposé 2k$", me="Mathis")
    assert (m.kind, m.member, m.amount) == ("entree", "Mathis", 2000)
    assert parse_line("Steve: salut tout le monde") is None
    assert parse_line("Vente : 25$") is None
    assert len(parse_text("Alex a déposé 10$\nautre\nZed a retiré 5,50$")) == 2


def test_amounts():
    assert parse_amount("1.500") == 1500
    assert parse_amount("1,5", "k") == 1500
    assert parse_amount("12,50") == 12.5
    assert parse_amount("1 000 000") == 1_000_000


def test_dedup():
    d = Deduper(hold=60)
    lines = parse_text("Alex a déposé 10$")
    assert len(d.new(lines, 0)) == 1
    assert d.new(lines, 5) == []          # même ligne encore à l'écran
    assert len(d.new(parse_text("Alex a déposé 10$\nAlex a déposé 10$"), 10)) == 1  # une 2e ligne identique
    assert len(d.new(lines, 200)) == 1    # bien plus tard : nouveau dépôt
