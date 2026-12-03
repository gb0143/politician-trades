import pytest

from politrader import cli


def test_init_and_status(tmp_path, monkeypatch):
    db_path = tmp_path / "cli.db"
    monkeypatch.setenv("POLITRADER_DB", str(db_path))
    monkeypatch.setenv("POLITRADER_RAW_DIR", str(tmp_path / "raw"))
    assert cli.main(["init-db"]) == 0
    assert cli.main(["status"]) == 0
    assert db_path.exists()
