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


def test_auth_required_and_login():
    from chunktracker.sync import Auth, AuthError
    root = Path(tempfile.mkdtemp())
    # sans compte : refusé
    try:
        SupabaseClient(URL, "cle-test").test("secu1")
        assert False
    except AuthError as e:
        assert "connectés" in str(e)
    saved = []
    auth = Auth(URL, "cle-test", on_change=lambda e, r: saved.append((e, r)))
    try:
        auth.login("alice@test.fr", "faux")
        assert False
    except AuthError as e:
        assert "incorrect" in str(e)
    auth.login("alice@test.fr", "motdepasse-A1")
    assert auth.logged_in and saved[-1][0] == "alice@test.fr" and saved[-1][1]
    a = ChunkStore(root, "Paladium", "Faction", "Alice")
    a.visit(1, 1)
    a.save()
    SyncThread(root, "Alice", URL, "cle-test", "secu1", auth=auth).cycle()
    assert SupabaseClient(URL, "cle-test", auth=auth).test("secu1") == 1
    # redémarrage de l'app : seul le jeton de renouvellement est gardé
    auth2 = Auth(URL, "cle-test", "alice@test.fr", saved[-1][1], on_change=lambda e, r: saved.append((e, r)))
    rb = Path(tempfile.mkdtemp())
    SyncThread(rb, "Alice", URL, "cle-test", "secu1", auth=auth2).cycle()
    assert ChunkStore(rb, "Paladium", "Faction", "Alice").is_visited(1, 1)
    # l'ancien jeton (usage unique) ne marche plus
    old = Auth(URL, "cle-test", "alice@test.fr", saved[0][1])
    try:
        old.token()
        assert False
    except AuthError as e:
        assert "expirée" in str(e) and not old.logged_in
    # changement de mot de passe
    try:
        auth2.change_password("court")
        assert False
    except AuthError:
        pass
    auth2.change_password("nouveau-mdp-42")
    Auth(URL, "cle-test").login("alice@test.fr", "nouveau-mdp-42")
    fake_supabase.USERS["alice@test.fr"] = "motdepasse-A1"
    auth2.logout()
    assert not auth2.logged_in and saved[-1] == ("alice@test.fr", "")


def test_roles_pulled_and_applied():
    from chunktracker.sync import Auth, load_roles, can_edit
    from chunktracker.treasury import Treasury
    auth = Auth(URL, "cle-test")
    auth.login("alice@test.fr", "motdepasse-A1")
    root = Path(tempfile.mkdtemp())
    th = SyncThread(root, "Alice", URL, "cle-test", "secu2", auth=auth)
    th.cycle()                                   # vue absente : pas de rôles
    assert load_roles(root) is None and can_edit(None, "Bob")
    fake_supabase.EQUIPE = [{"pseudo": "Alice", "role": "chef"}, {"pseudo": "Bob", "role": "membre"}]
    try:
        th._roles_at = 0
        th.cycle()
        roles = load_roles(root)
        assert roles == {"alice": "chef", "bob": "membre"} and th.role == "chef"
        assert can_edit(roles, "Alice") and not can_edit(roles, "Bob")
    finally:
        fake_supabase.EQUIPE = None
    th._roles_at = 0
    th.cycle()
    assert load_roles(root) is None
