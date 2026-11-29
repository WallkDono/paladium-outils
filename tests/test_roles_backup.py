import tempfile
import time
from pathlib import Path

import pytest

from chunktracker import backup
from chunktracker.treasury import Treasury

ROLES = {"chef1": "chef", "admin1": "admin", "membre1": "membre"}


def test_member_is_read_only_and_ignored():
    d = Path(tempfile.mkdtemp())
    chef = Treasury(d, "Chef1", ROLES)
    chef.add("entree", 100, "Bob")
    mem = Treasury(d, "Membre1", ROLES)
    assert chef.can_edit and not mem.can_edit and mem.role == "membre"
    with pytest.raises(PermissionError):
        mem.add("entree", 5, "Bob")
    with pytest.raises(PermissionError):
        mem.wipe()
    # même en trafiquant son fichier, un membre ne change rien chez les autres
    mem.mine["wiped_at"] = time.time() + 10
    mem.mine["moves"]["x"] = {"kind": "sortie", "amount": 99, "day": "2026-11-29", "member": "", "note": "",
                              "by": "Membre1", "at": time.time()}
    mem.team.write({"player": "Membre1", **mem.mine})
    chef.refresh()
    assert chef.balance() == 100
    # un admin, lui, compte
    adm = Treasury(d, "Admin1", ROLES)
    adm.add("sortie", 30, "", comment="Amélioration faction")
    chef.refresh()
    assert chef.balance() == 70
    # sans rôles (équipe qui ne les utilise pas) : tout le monde peut modifier
    assert Treasury(d, "Membre1", None).can_edit


def test_backup_and_restore_undoes_wipe():
    root = Path(tempfile.mkdtemp())
    data, dest = root / "equipe", root / "sauvegardes"
    t = Treasury(data / "faction" / "tresorerie", "Chef1")
    t.add("entree", 250, "Bob")
    other = data / "faction" / "tresorerie" / "Autre.json"
    other.write_text('{"player": "Autre", "moves": {}}', encoding="utf-8")
    z = backup.daily_backup(data, dest)
    assert z is not None and backup.daily_backup(data, dest) is None      # une seule par jour
    assert backup.list_backups(dest)[0].files == 2
    t.wipe()
    assert t.balance() == 0
    other.write_text('{"player": "Autre", "moves": {}, "note": "changé"}', encoding="utf-8")
    n = backup.restore(z, data, "Chef1.json", dest)
    assert n == 1                                  # seulement mes données
    assert "changé" in other.read_text(encoding="utf-8")   # celles du coéquipier ne sont pas écrasées
    assert Treasury(data / "faction" / "tresorerie", "Chef1").balance() == 250
    assert any("avant-restauration" in b.path.name for b in backup.list_backups(dest))
