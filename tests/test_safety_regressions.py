"""Regression tests for cleanup, backup and restore safety. Only temporary files are touched."""
import json
import os
import shutil
from unittest.mock import patch

import pytest

from models.schemas import ItemType, ResidualItem
from services import backup_manager, protection
from services.backup_manager import BackupManager
from services.cleaner import Cleaner
from services.file_scanner import FileScanner
from services.protection import is_own_folder, is_system_registry_path
from services.risk_assessor import RiskAssessor
from services.windows_evidence import WindowsEvidence


@pytest.fixture(autouse=True)
def empty_inventory(monkeypatch):
    monkeypatch.setattr(WindowsEvidence, "refresh", lambda self: None)


def folder(tmp_path, name, content="data"):
    path = tmp_path / name
    path.mkdir()
    (path / "a.txt").write_text(content)
    return path


def file_item(path, item_id=None):
    return ResidualItem(id=item_id or os.path.basename(str(path)), item_type=ItemType.FILE,
        path=str(path), name=os.path.basename(str(path)))


def registry_item(path):
    return ResidualItem(id=path, item_type=ItemType.REGISTRY, path=path, name=path.split("\\")[-1])


@pytest.mark.parametrize("root", [r"C:\Program Files", r"C:\Program Files (x86)"])
def test_program_files_variants_have_the_same_risk(root):
    item = file_item(root + r"\dotnet")
    item.confidence = .93
    result = RiskAssessor().assess(item)
    assert result.level.value == "caution"
    assert result.score == 5


@pytest.mark.parametrize("path", [
    r"HKLM\SOFTWARE\ODBC", r"HKLM\SOFTWARE\WOW6432Node\ODBC", r"HKLM\SOFTWARE\Khronos", r"HKLM\SOFTWARE\OpenSSH",
    r"HKLM\SOFTWARE\WOW6432Node", r"HKLM\SOFTWARE", r"HKLM\SYSTEM\Foo", r"HKCU\Software\Foo\Clients"])
def test_system_registry_is_protected(path):
    assert is_system_registry_path(path)


@pytest.mark.parametrize("path", [r"HKCU\Software\OldApp", r"HKLM\SOFTWARE\WOW6432Node\OldApp", r"HKCU\Software\OldApp\ODBC"])
def test_application_registry_stays_cleanable(path):
    assert not is_system_registry_path(path)


@pytest.mark.asyncio
async def test_refused_items_do_not_block_the_rest(tmp_path):
    good = folder(tmp_path, "good")
    manager = BackupManager(str(tmp_path / "backups"))
    cleaner = Cleaner(manager)
    with patch.object(cleaner, "_delete_registry_key") as delete_key:
        result = await cleaner.clean([registry_item(r"HKLM\SOFTWARE\ODBC"), file_item(good)])
    delete_key.assert_not_called()
    assert not good.exists()
    assert (result.total_cleaned, result.total_failed) == (1, 1)
    assert "'ODBC' atlandı" in next(r.error for r in result.results if not r.success)
    assert manager.list_backups()[0].item_count == 1


@pytest.mark.skipif(os.name != "nt", reason="Junction")
@pytest.mark.asyncio
async def test_junction_is_named_and_skipped(tmp_path):
    import _winapi
    good, linked, target = folder(tmp_path, "good"), folder(tmp_path, "linked"), folder(tmp_path, "target")
    _winapi.CreateJunction(str(target), str(linked / "jump"))
    result = await Cleaner(BackupManager(str(tmp_path / "backups"))).clean([file_item(linked), file_item(good)])
    assert not good.exists() and linked.exists() and (target / "a.txt").exists()
    error = next(r.error for r in result.results if not r.success)
    assert "linked" in error and "jump" in error


@pytest.mark.asyncio
async def test_same_drive_backup_is_not_reported_as_free_space(tmp_path):
    result = await Cleaner(BackupManager(str(tmp_path / "backups"))).clean([file_item(folder(tmp_path, "old"))])
    assert result.space_freed == result.space_in_backup == 4


@pytest.mark.asyncio
async def test_slow_backup_is_not_cut_off(tmp_path, monkeypatch):
    # The former limit wrapped the whole backup in wait_for; no such wrapper may return.
    import asyncio
    async def no_limit(*_args, **_kwargs):
        raise AssertionError("File backup must not have a total time limit")
    monkeypatch.setattr(asyncio, "wait_for", no_limit)
    result = await Cleaner(BackupManager(str(tmp_path / "backups"))).clean([file_item(folder(tmp_path, "old"))])
    assert result.total_cleaned == 1


@pytest.mark.asyncio
async def test_failed_backup_leaves_no_partial_copy(tmp_path):
    good = folder(tmp_path, "good")
    manager = BackupManager(str(tmp_path / "backups"))
    with pytest.raises(RuntimeError, match="missing"):
        await manager.create_backup([file_item(good), file_item(tmp_path / "missing")])
    record = next((tmp_path / "backups").iterdir())
    assert [p.name for p in record.iterdir()] == ["manifest.json"]
    assert not any(e["backed_up"] for e in json.loads((record / "manifest.json").read_text(encoding="utf-8"))["items"])
    assert manager.list_backups() == []
    assert good.exists()


@pytest.mark.asyncio
async def test_full_disk_stops_before_copying(tmp_path, monkeypatch):
    source = folder(tmp_path, "old")
    monkeypatch.setattr(backup_manager.shutil, "disk_usage", lambda _p: shutil._ntuple_diskusage(10, 9, 1))
    with pytest.raises(RuntimeError, match="hiçbir öğe silinmedi"):
        await Cleaner(BackupManager(str(tmp_path / "backups"))).clean([file_item(source)])
    assert source.exists() and list((tmp_path / "backups").iterdir()) == []


@pytest.mark.asyncio
async def test_forward_slash_path_never_touches_the_source(tmp_path):
    source = folder(tmp_path, "old", "valuable")
    manager = BackupManager(str(tmp_path / "backups"))
    backup_id = await manager.create_backup([file_item(str(source).replace("\\", "/"))])
    assert (source / "a.txt").read_text() == "valuable"
    shutil.rmtree(source)
    assert (await manager.restore_backup(backup_id)).restored_count == 1
    assert (source / "a.txt").read_text() == "valuable"


@pytest.mark.asyncio
async def test_failed_restore_keeps_current_data(tmp_path, monkeypatch):
    source = folder(tmp_path, "app", "old")
    manager = BackupManager(str(tmp_path / "backups"))
    backup_id = await manager.create_backup([file_item(source)])
    (source / "a.txt").write_text("current")

    def interrupted(_src, dst, **_kwargs):
        os.makedirs(dst)
        raise OSError("disk dolu")
    with monkeypatch.context() as patched:
        patched.setattr(backup_manager.shutil, "copytree", interrupted)
        result = await manager.restore_backup(backup_id)
    assert (result.restored_count, result.failed_count) == (0, 1)
    assert (source / "a.txt").read_text() == "current"
    assert not [p for p in tmp_path.iterdir() if "artakalan-" in p.name]

    # A failure during the final swap puts the current data back as well.
    real_rename = os.rename
    def fail_swap(src, dst):
        if "artakalan-yeni" in src:
            raise OSError("kilitli")
        real_rename(src, dst)
    with monkeypatch.context() as patched:
        patched.setattr(backup_manager.os, "rename", fail_swap)
        assert (await manager.restore_backup(backup_id)).failed_count == 1
    assert (source / "a.txt").read_text() == "current"

    result = await manager.restore_backup(backup_id)
    assert (result.restored_count, result.errors) == (1, [])
    assert (source / "a.txt").read_text() == "old"
    assert not [p for p in tmp_path.iterdir() if "artakalan-" in p.name]


@pytest.mark.asyncio
async def test_backup_with_read_only_files_can_be_deleted(tmp_path):
    source = folder(tmp_path, "repo")
    os.chmod(source / "a.txt", 0o444)
    manager = BackupManager(str(tmp_path / "backups"))
    assert manager.delete_backup(await manager.create_backup([file_item(source)]))
    assert manager.list_backups() == [] and source.exists()
    os.chmod(source / "a.txt", 0o666)


def test_own_folders_are_neither_listed_nor_cleaned(tmp_path, monkeypatch):
    own = folder(tmp_path, "ArtakalanVeri")
    folder(tmp_path, "OldApp")
    monkeypatch.setattr(protection, "OWN_FOLDERS", (str(own / "backups"),))
    assert is_own_folder(str(own)) and is_own_folder(str(own / "backups" / "x"))
    assert [i.name for i in FileScanner()._scan_directory(str(tmp_path), set())] == ["OldApp"]
    with pytest.raises(PermissionError):
        Cleaner._validate_target(str(own))


@pytest.mark.skipif(os.name != "nt", reason="Windows folders")
def test_parent_of_user_folders_cannot_be_cleaned():
    with pytest.raises(PermissionError):
        Cleaner._validate_target(os.path.dirname(os.environ["USERPROFILE"]))


@pytest.mark.asyncio
async def test_signed_payload_tamper_cannot_overwrite_current_file(tmp_path):
    source = folder(tmp_path, "app", "authentic")
    manager = BackupManager(str(tmp_path / "backups"))
    backup_id = await manager.create_backup([file_item(source)])
    _, payload = manager._archive_path(str(source), manager._backup_path(backup_id))
    (source / "a.txt").write_text("current")
    with open(os.path.join(payload, "a.txt"), "w") as f:
        f.write("forged")
    result = await manager.restore_backup(backup_id)
    assert result.failed_count == 1 and result.restored_count == 0
    assert (source / "a.txt").read_text() == "current"


@pytest.mark.asyncio
async def test_legacy_backup_preserved_but_no_elevated_restore(tmp_path):
    source = folder(tmp_path, "app")
    manager = BackupManager(str(tmp_path / "backups"))
    backup_id = await manager.create_backup([file_item(source)])
    manifest = tmp_path / "backups" / backup_id / "manifest.json"
    record = json.loads(manifest.read_text(encoding="utf-8"))
    record.pop("integrity")
    record.pop("integrity_version")
    manifest.write_text(json.dumps(record), encoding="utf-8")
    assert len(manager.list_backups()) == 1
    result = await manager.restore_backup(backup_id)
    assert result.failed_count == 1 and result.restored_count == 0
    assert "imzasız" in result.errors[0] and manifest.is_file()


@pytest.mark.skipif(os.name != "nt", reason="Junction")
@pytest.mark.asyncio
async def test_restore_rejects_reparse_backup_and_target(tmp_path):
    import _winapi
    source = folder(tmp_path, "app")
    manager = BackupManager(str(tmp_path / "backups"))
    backup_id = await manager.create_backup([file_item(source)])
    target = folder(tmp_path, "other", "protected")
    _, payload = manager._archive_path(str(source), manager._backup_path(backup_id))
    shutil.rmtree(payload)
    _winapi.CreateJunction(str(target), payload)
    result = await manager.restore_backup(backup_id)
    assert result.failed_count == 1 and (target / "a.txt").read_text() == "protected"
    os.rmdir(payload)
    shutil.rmtree(source)
    _winapi.CreateJunction(str(target), str(source))
    assert (await manager.restore_backup(backup_id)).failed_count == 1
    assert (target / "a.txt").read_text() == "protected"


def test_registry_export_bounds_and_deletes():
    from services.backup_integrity import validate_registry_payload
    target = r"HKCU\Software\Fixture"
    header = "Windows Registry Editor Version 5.00\r\n\r\n"
    def verify(lines):
        validate_registry_payload((header + lines).encode("utf-16"), target, is_system_registry_path)
    verify('[HKEY_CURRENT_USER\\Software\\Fixture]\r\n"Name"="test"\r\n'
           '[HKEY_CURRENT_USER\\Software\\Fixture\\Child]\r\n"Name"="test"\r\n')
    for section in [
        '[HKEY_LOCAL_MACHINE\\Software\\Fixture]',
        '[HKEY_CURRENT_USER\\Software\\FixtureOther]',
        '[HKEY_CURRENT_USER\\Software\\Fixture\\Policies]',
        '[-HKEY_CURRENT_USER\\Software\\Fixture]',
        '[HKEY_CURRENT_USER\\Software\\Fixture]\r\n"Name"=-',
    ]:
        with pytest.raises(PermissionError):
            verify(section + "\r\n")


@pytest.mark.skipif(os.name != "nt", reason="Windows path rules")
@pytest.mark.parametrize("path", [r"C:relative.txt", r"\\server\share\file", r"\\?\C:\Windows\x", r"C:\temp\file:stream", r"C:\temp\..\file", r"C:\temp\NUL.txt"])
def test_non_local_and_unsafe_restore_paths(path):
    with pytest.raises(PermissionError):
        BackupManager._validate_file_path(path)
