"""Never touch the real privileged signing-key store in unit tests."""
import pytest
from services import backup_integrity


@pytest.fixture(autouse=True)
def isolated_integrity(monkeypatch, tmp_path):
    secret = b"fixture-only-key" * 2
    state = tmp_path / "integrity-fixture"
    state.mkdir()
    monkeypatch.setattr(backup_integrity, "integrity_key", lambda create=False: secret)
    monkeypatch.setattr(backup_integrity, "state_dir", lambda create=False: state)
