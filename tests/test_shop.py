from chunktracker.inventory import DEFAULT_PRICES
from chunktracker.shopreader import match_item, parse_tooltip


def test_tooltip_prices():
    r = parse_tooltip("Diamant\nPrix d'achat : 12,50 $\nPrix de vente : 6,47 $\nClic gauche pour acheter")
    assert (r.name, r.sell, r.buy, r.price("vente"), r.price("achat")) == ("Diamant", 6.47, 12.5, 6.47, 12.5)


def test_tooltip_stack_and_noise():
    r = parse_tooltip("Bloc de& redstone\nVente: 1 600 $ x64\nAchat: 3 200$ x64")
    assert r.name == "Bloc de redstone" and r.per == 64 and r.price("vente") == 25.0
    r = parse_tooltip("Diamant\nPrix d'achat: 12,504\nPrix de vente: 6,80 4")
    assert r.sell == 6.8 and r.buy == 12.5


def test_no_price():
    assert parse_tooltip("Pierre\nrien") is None
    assert parse_tooltip("") is None


def test_match():
    known = list(DEFAULT_PRICES)
    assert match_item("Lingot de paIadium", known) == "Lingot de paladium"
    assert match_item("Oeil d araignee fermente", known) == "Oeil d'araignée fermenté"
    assert match_item("Bloc de diamant", known) is None


def test_click_screen_ocr_noise():
    known = list(DEFAULT_PRICES)
    r = parse_tooltip("Admin Shop\nLingot defer\nAchat :5 $\nWente : 2,604\n", known)
    assert r.name == "Lingot de fer" and r.buy == 5 and r.sell == 2.6
    # vente illisible : on ne prend surtout pas le prix d'achat à la place
    r = parse_tooltip("Acheter / Vendre\nDiamant\nAchat : 12,50 $\nV#%e : ??", known)
    assert r.name == "Diamant" and r.price("vente") is None and r.price("achat") == 12.5
    r = parse_tooltip("Acheter / Vendre\nBloc de quartz\nPrix : 3 $")
    assert r.name == "Bloc de quartz" and r.price("vente") == 3


def test_ocr_misread_sell_word():
    r = parse_tooltip("Acheter ! Vendre\nDiamant\n\nPrix d'achat: 12,504\nPrix de verte: 6,80 4\n", list(DEFAULT_PRICES))
    assert (r.name, r.sell, r.buy) == ("Diamant", 6.8, 12.5)
