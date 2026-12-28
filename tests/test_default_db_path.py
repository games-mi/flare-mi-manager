import sys

from flare_manager.cli import default_db_path


def test_dev_db_path_is_project_data(monkeypatch):
    monkeypatch.delattr(sys, "frozen", raising=False)
    monkeypatch.delenv("FLARE_MANAGER_DB", raising=False)
    path = default_db_path()
    assert path.name == "flare_manager.db"
    assert path.parent.name == "data"


def test_frozen_db_path_uses_xdg_data_home(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.delenv("FLARE_MANAGER_DB", raising=False)
    if sys.platform.startswith("linux"):
        assert default_db_path() == tmp_path / "flare-mi-manager" / "flare_manager.db"


def test_env_override_wins(monkeypatch, tmp_path):
    custom = tmp_path / "custom.db"
    monkeypatch.setenv("FLARE_MANAGER_DB", str(custom))
    assert default_db_path() == custom
