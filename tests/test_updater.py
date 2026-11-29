from chunktracker import updater


def test_versions():
    assert updater.is_newer("v1.0.1", "1.0.0")
    assert not updater.is_newer("v1.0.0", "1.0.0")
    assert updater.is_newer("1.1", "1.0.9")


def test_invalid_repo_no_network(monkeypatch):
    monkeypatch.setattr(updater, "UPDATE_REPO", "")
    assert updater.check("") is None
    assert updater.check("pas un depot") is None
