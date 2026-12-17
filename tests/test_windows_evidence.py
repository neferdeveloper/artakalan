import os
from unittest.mock import patch

import pytest
from models.schemas import ResidualItem, ItemType
from services.identifier import Identifier
from services.windows_evidence import WindowsEvidence, InstalledApp, executable_path, version_info
from services.risk_assessor import RiskAssessor
from services.cleaner import Cleaner
from services.backup_manager import BackupManager


def item(path, name="OrphanApp"):
    return ResidualItem(id="evidence", path=str(path), name=name, item_type=ItemType.FILE)


def test_install_path_requires_component_boundary():
    evidence = WindowsEvidence()
    evidence.apps = [InstalledApp("App", "Maker", r"C:\Apps\App")]
    assert evidence.installed_match(r"C:\Apps\App\bin", "bin")
    assert not evidence.installed_match(r"C:\Apps\AppOther", "AppOther")


def test_path_parser_never_includes_command_arguments():
    assert executable_path('"C:\\Apps\\My App.exe" --flag') == r"C:\Apps\My App.exe"
    assert executable_path(r"C:\Apps\app.dll,0") == r"C:\Apps\app.dll"
    assert executable_path("not an executable") is None


def test_metadata_overrides_weak_dictionary(tmp_path):
    binary = tmp_path / "Adobe.exe"
    binary.write_bytes(b"test")
    ident = Identifier()
    with patch.object(ident.windows, "inspect", return_value={"ProductName": "Actual Product", "CompanyName": "Actual Maker", "signature_status": "NotSigned"}):
        result = ident._native_evidence(item(binary))
    assert result.app_name == "Actual Product"
    assert result.source == "version_info"
    assert result.confidence < .9
    assert result.ownership_status == "unverified"


def test_conflicting_products_reduce_confidence(tmp_path):
    ident = Identifier()
    with patch.object(ident.windows, "samples", return_value=["a.exe", "b.exe"]), patch.object(ident.windows, "inspect", side_effect=[{"ProductName": "A", "CompanyName": "Maker"}, {"ProductName": "B", "CompanyName": "Maker"}]):
        result = ident._native_evidence(item(tmp_path))
    assert result.confidence <= .6
    assert result.ownership_status == "shared"


def test_signer_does_not_invent_product(tmp_path):
    ident = Identifier()
    with patch.object(ident.windows, "samples", return_value=["a.exe"]), patch.object(ident.windows, "inspect", return_value={"signer": "CN=Example, O=Example Ltd, C=TR", "signature_status": "Valid"}):
        result = ident._native_evidence(item(tmp_path))
    assert result.app_name is None
    assert result.company_name == "Example Ltd"
    assert result.confidence == .6


def test_dictionary_does_not_match_substrings():
    ident = Identifier()
    ident.signatures = [{"patterns": ["steam"], "app_name": "Steam"}]
    assert ident._match_local(item(r"C:\Apps\steamroller", "steamroller")) is None


def test_heuristic_does_not_guess_user_name():
    assert Identifier()._extract_app_name_heuristic(item(r"C:\Users\Somebody\Documents\Unknown", "Unknown")) is None


def test_heuristic_does_not_invent_app_from_guid():
    assert Identifier()._extract_app_name_heuristic(item(r"C:\Users\Somebody\AppData\Roaming\7f5c9d57-dcee-4f71-b7ec-f2db66bd6766")) is None


def test_unknown_ownership_requires_review():
    assert RiskAssessor().assess(item(r"C:\Temp\file.log")).level.value == "caution"


@pytest.mark.asyncio
async def test_partial_backup_prevents_deletion(tmp_path):
    target = tmp_path / "keep.txt"
    target.write_text("valuable")
    cleaner = Cleaner(BackupManager(str(tmp_path / "backups")))
    with pytest.raises(RuntimeError, match="silinmedi"):
        await cleaner.clean([item(target), item(tmp_path / "missing.txt")])
    assert target.read_text() == "valuable"


@pytest.mark.asyncio
async def test_installed_item_cannot_be_cleaned(tmp_path):
    target = tmp_path / "active.txt"
    target.write_text("valuable")
    active = item(target)
    active.ownership_status = "installed"
    with pytest.raises(PermissionError):
        await Cleaner(BackupManager(str(tmp_path / "backup"))).clean([active], create_backup=False)
    assert target.exists()


def test_backup_id_cannot_escape_archive(tmp_path):
    manager = BackupManager(str(tmp_path / "backups"))
    with pytest.raises(ValueError):
        manager.delete_backup("../outside")


@pytest.mark.skipif(os.name != "nt", reason="Windows version resources")
def test_actual_windows_version_resource():
    data = version_info(os.path.join(os.environ["WINDIR"], "System32", "notepad.exe"))
    assert "Microsoft" in data.get("CompanyName", "")
