"""Yedekleme yöneticisi testleri."""

import json
import os
from unittest.mock import AsyncMock, patch
from pathlib import Path

import pytest

from models.schemas import ItemType, ResidualItem
from services.backup_manager import BackupManager


# --- Helpers ---

def _make_file_item(path: str, name: str = "test.txt", size: int = 100) -> ResidualItem:
    return ResidualItem(
        id=f"file_{name}",
        item_type=ItemType.FILE,
        path=path,
        name=name,
        size=size,
    )


def _make_registry_item(path: str = r"HKEY_CURRENT_USER\Software\TestApp", name: str = "TestApp") -> ResidualItem:
    return ResidualItem(
        id=f"reg_{name}",
        item_type=ItemType.REGISTRY,
        path=path,
        name=name,
    )


# --- Init tests ---

def test_init_creates_backup_dir(tmp_path):
    backup_dir = str(tmp_path / "backups")
    bm = BackupManager(backup_dir=backup_dir)
    assert os.path.isdir(backup_dir)
    assert bm.BACKUP_DIR == backup_dir


# --- create_backup tests ---

@pytest.mark.asyncio
async def test_create_backup_file_items(tmp_path):
    """Dosya öğelerini yedekler ve manifest oluşturur."""
    backup_dir = str(tmp_path / "backups")
    source_dir = tmp_path / "source"
    source_dir.mkdir()

    # Kaynak dosya oluştur
    source_file = source_dir / "app.log"
    source_file.write_text("log content")

    bm = BackupManager(backup_dir=backup_dir)
    item = _make_file_item(path=str(source_file), name="app.log", size=11)

    backup_id = await bm.create_backup([item])

    # backup_id formatını doğrula
    assert backup_id.startswith("backup_")

    # Manifest dosyasını doğrula
    manifest_path = os.path.join(backup_dir, backup_id, "manifest.json")
    assert os.path.exists(manifest_path)

    with open(manifest_path, "r") as f:
        manifest = json.load(f)

    assert manifest["backup_id"] == backup_id
    assert len(manifest["items"]) == 1
    assert manifest["items"][0]["backed_up"] is True
    assert manifest["items"][0]["item_type"] == "file"

    # Yedek dosyanın kopyalandığını doğrula
    rel_path = os.path.splitdrive(str(source_file))[1].lstrip(os.sep)
    backed_up_file = os.path.join(backup_dir, backup_id, "files", rel_path)
    assert os.path.exists(backed_up_file)
    with open(backed_up_file, "r") as f:
        assert f.read() == "log content"


@pytest.mark.asyncio
async def test_create_backup_registry_items(tmp_path):
    """Kayıt defteri öğelerini .reg dosyasına dışa aktarır."""
    backup_dir = str(tmp_path / "backups")
    bm = BackupManager(backup_dir=backup_dir)
    item = _make_registry_item()

    # subprocess mock - reg export başarılı
    mock_process = AsyncMock()
    mock_process.returncode = 0
    mock_process.communicate = AsyncMock(return_value=(b"", b""))

    async def export(*args, **kwargs):
        Path(args[3]).write_bytes(("Windows Registry Editor Version 5.00\r\n\r\n[" + item.path + "]\r\n").encode("utf-16"))
        return mock_process
    with patch("asyncio.create_subprocess_exec", side_effect=export) as mock_exec:
        backup_id = await bm.create_backup([item])

    # reg export komutunun çağrıldığını doğrula
    mock_exec.assert_called_once()
    call_args = mock_exec.call_args
    assert os.path.basename(call_args[0][0]).lower() == "reg.exe"
    assert call_args[0][1] == "export"
    assert call_args[0][2] == item.path

    # Manifest'te backed_up = True olduğunu doğrula
    manifest_path = os.path.join(backup_dir, backup_id, "manifest.json")
    with open(manifest_path, "r") as f:
        manifest = json.load(f)
    assert manifest["items"][0]["backed_up"] is True


@pytest.mark.asyncio
async def test_create_backup_missing_file(tmp_path):
    """Mevcut olmayan dosya için yedekleme hatası loglanır ama devam eder."""
    backup_dir = str(tmp_path / "backups")
    bm = BackupManager(backup_dir=backup_dir)
    item = _make_file_item(path=str(tmp_path / "nonexistent.txt"))

    with pytest.raises(RuntimeError, match="yedeklenemedi"):
        await bm.create_backup([item])
    backup_id = os.listdir(backup_dir)[0]

    manifest_path = os.path.join(backup_dir, backup_id, "manifest.json")
    with open(manifest_path, "r") as f:
        manifest = json.load(f)

    assert manifest["items"][0]["backed_up"] is False
    assert "error" in manifest["items"][0]


@pytest.mark.asyncio
async def test_create_backup_mixed_items(tmp_path):
    """Dosya ve kayıt defteri öğelerini birlikte yedekler."""
    backup_dir = str(tmp_path / "backups")
    source_file = tmp_path / "data.txt"
    source_file.write_text("data")

    bm = BackupManager(backup_dir=backup_dir)
    file_item = _make_file_item(path=str(source_file), name="data.txt")
    reg_item = _make_registry_item()

    mock_process = AsyncMock()
    mock_process.returncode = 0
    mock_process.communicate = AsyncMock(return_value=(b"", b""))

    async def export(*args, **kwargs):
        Path(args[3]).write_bytes(("Windows Registry Editor Version 5.00\r\n\r\n[" + reg_item.path + "]\r\n").encode("utf-16"))
        return mock_process
    with patch("asyncio.create_subprocess_exec", side_effect=export):
        backup_id = await bm.create_backup([file_item, reg_item])

    manifest_path = os.path.join(backup_dir, backup_id, "manifest.json")
    with open(manifest_path, "r") as f:
        manifest = json.load(f)

    assert len(manifest["items"]) == 2
    assert manifest["items"][0]["item_type"] == "file"
    assert manifest["items"][1]["item_type"] == "registry"


# --- restore_backup tests ---

@pytest.mark.asyncio
async def test_restore_backup_files(tmp_path):
    """Dosyaları orijinal konumlarına geri yükler."""
    backup_dir = str(tmp_path / "backups")
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    source_file = source_dir / "restore_me.txt"
    source_file.write_text("original content")

    bm = BackupManager(backup_dir=backup_dir)
    item = _make_file_item(path=str(source_file), name="restore_me.txt")

    backup_id = await bm.create_backup([item])

    # Orijinal dosyayı sil (silme simülasyonu)
    source_file.unlink()
    assert not source_file.exists()

    result = await bm.restore_backup(backup_id)

    assert result.backup_id == backup_id
    assert result.restored_count == 1
    assert result.failed_count == 0
    assert result.errors == []
    assert source_file.exists()
    assert source_file.read_text() == "original content"


@pytest.mark.asyncio
async def test_restore_backup_recreates_directory(tmp_path):
    """Hedef klasör yoksa yeniden oluşturur."""
    backup_dir = str(tmp_path / "backups")
    source_dir = tmp_path / "deep" / "nested" / "dir"
    source_dir.mkdir(parents=True)
    source_file = source_dir / "file.txt"
    source_file.write_text("nested content")

    bm = BackupManager(backup_dir=backup_dir)
    item = _make_file_item(path=str(source_file), name="file.txt")

    backup_id = await bm.create_backup([item])

    # Tüm klasör yapısını sil
    import shutil
    shutil.rmtree(str(tmp_path / "deep"))
    assert not source_dir.exists()

    result = await bm.restore_backup(backup_id)

    assert result.restored_count == 1
    assert source_file.exists()
    assert source_file.read_text() == "nested content"


@pytest.mark.asyncio
async def test_restore_backup_not_found(tmp_path):
    """Mevcut olmayan yedek için hata döndürür."""
    backup_dir = str(tmp_path / "backups")
    bm = BackupManager(backup_dir=backup_dir)

    result = await bm.restore_backup("nonexistent_backup")

    assert result.restored_count == 0
    assert result.failed_count == 0
    assert len(result.errors) == 1
    assert "bulunamadı" in result.errors[0]


@pytest.mark.asyncio
async def test_restore_backup_registry(tmp_path):
    """Kayıt defteri girdilerini geri yükler (reg import mock)."""
    backup_dir = str(tmp_path / "backups")
    bm = BackupManager(backup_dir=backup_dir)
    item = _make_registry_item()

    # Yedek oluştur (reg export mock)
    mock_process = AsyncMock()
    mock_process.returncode = 0
    mock_process.communicate = AsyncMock(return_value=(b"", b""))

    async def export(*args, **kwargs):
        Path(args[3]).write_bytes(("Windows Registry Editor Version 5.00\r\n\r\n[" + item.path + "]\r\n").encode("utf-16"))
        return mock_process
    with patch("asyncio.create_subprocess_exec", side_effect=export):
        backup_id = await bm.create_backup([item])

    # Geri yükle (reg import mock)
    with patch("asyncio.create_subprocess_exec", return_value=mock_process) as mock_exec:
        result = await bm.restore_backup(backup_id)

    assert result.restored_count == 1
    assert result.failed_count == 0
    mock_exec.assert_called_once()
    call_args = mock_exec.call_args
    assert os.path.basename(call_args[0][0]).lower() == "reg.exe"
    assert call_args[0][1] == "import"


@pytest.mark.asyncio
async def test_restore_skips_non_backed_up_items(tmp_path):
    """backed_up=False olan öğeleri atlar."""
    backup_dir = str(tmp_path / "backups")
    bm = BackupManager(backup_dir=backup_dir)

    # Manuel manifest oluştur - backed_up=False olan öğe
    backup_id = "backup_test_skip"
    backup_path = os.path.join(backup_dir, backup_id)
    os.makedirs(backup_path)
    manifest = {
        "backup_id": backup_id,
        "created_at": "2024-01-01T00:00:00",
        "items": [
            {
                "id": "file_1",
                "item_type": "file",
                "path": "/some/path",
                "name": "test.txt",
                "size": 100,
                "backed_up": False,
                "error": "File not found",
            }
        ],
    }
    with open(os.path.join(backup_path, "manifest.json"), "w") as f:
        json.dump(manifest, f)

    result = await bm.restore_backup(backup_id)

    assert result.restored_count == 0
    assert result.failed_count == 0


# --- list_backups tests ---

def test_list_backups_empty(tmp_path):
    """Boş yedek klasörü için boş liste döndürür."""
    backup_dir = str(tmp_path / "backups")
    bm = BackupManager(backup_dir=backup_dir)
    assert bm.list_backups() == []


def test_list_backups_with_entries(tmp_path):
    """Mevcut yedekleri doğru bilgilerle listeler."""
    backup_dir = str(tmp_path / "backups")
    bm = BackupManager(backup_dir=backup_dir)

    # Manuel yedek oluştur
    backup_id = "backup_20240101_120000"
    backup_path = os.path.join(backup_dir, backup_id)
    os.makedirs(backup_path)
    manifest = {
        "backup_id": backup_id,
        "created_at": "2024-01-01T12:00:00",
        "items": [
            {"id": "f1", "item_type": "file", "path": "/a/b.txt", "name": "b.txt", "size": 500, "backed_up": True},
            {"id": "r1", "item_type": "registry", "path": "HKCU\\Test", "name": "Test", "size": None, "backed_up": True},
        ],
    }
    with open(os.path.join(backup_path, "manifest.json"), "w") as f:
        json.dump(manifest, f)

    backups = bm.list_backups()

    assert len(backups) == 1
    info = backups[0]
    assert info.backup_id == backup_id
    assert info.item_count == 2
    assert info.total_size == 500  # None treated as 0
    assert len(info.items_summary) == 2
    assert "b.txt (file)" in info.items_summary[0]


def test_list_backups_ignores_non_backup_dirs(tmp_path):
    """manifest.json olmayan klasörleri atlar."""
    backup_dir = str(tmp_path / "backups")
    bm = BackupManager(backup_dir=backup_dir)

    # manifest.json olmayan klasör
    os.makedirs(os.path.join(backup_dir, "not_a_backup"))
    # Düz dosya
    with open(os.path.join(backup_dir, "random.txt"), "w") as f:
        f.write("not a backup")

    assert bm.list_backups() == []


def test_list_backups_summary_truncation(tmp_path):
    """10'dan fazla öğe olduğunda özet kesilir."""
    backup_dir = str(tmp_path / "backups")
    bm = BackupManager(backup_dir=backup_dir)

    backup_id = "backup_20240101_130000"
    backup_path = os.path.join(backup_dir, backup_id)
    os.makedirs(backup_path)

    items = [
        {"id": f"f{i}", "item_type": "file", "path": f"/a/{i}.txt", "name": f"{i}.txt", "size": 10, "backed_up": True}
        for i in range(15)
    ]
    manifest = {
        "backup_id": backup_id,
        "created_at": "2024-01-01T13:00:00",
        "items": items,
    }
    with open(os.path.join(backup_path, "manifest.json"), "w") as f:
        json.dump(manifest, f)

    backups = bm.list_backups()
    info = backups[0]

    assert info.item_count == 15
    assert len(info.items_summary) == 11  # 10 items + "... ve 5 öğe daha"
    assert "5 öğe daha" in info.items_summary[-1]


@pytest.mark.asyncio
async def test_create_backup_directory(tmp_path):
    """Klasor ogelerini copytree ile yedekler."""
    backup_dir = str(tmp_path / "backups")
    source_dir = tmp_path / "OldApp"
    source_dir.mkdir()
    (source_dir / "config.ini").write_text("ok")

    bm = BackupManager(backup_dir=backup_dir)
    item = _make_file_item(path=str(source_dir), name="OldApp", size=2)

    backup_id = await bm.create_backup([item])
    rel_path = __import__("os").path.splitdrive(str(source_dir))[1].lstrip(__import__("os").sep)
    backed = tmp_path / "backups" / backup_id / "files" / rel_path
    assert backed.is_dir()
    assert (backed / "config.ini").read_text() == "ok"
