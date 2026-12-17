"""Temizleyici servisi testleri."""

import os
from unittest.mock import AsyncMock, patch

import pytest

from models.schemas import ItemType, ResidualItem
from services.backup_manager import BackupManager
from services.cleaner import Cleaner


# --- Helpers ---


def _make_file_item(
    path: str, name: str = "test.txt", size: int = 100, item_id: str | None = None
) -> ResidualItem:
    return ResidualItem(
        id=item_id or f"file_{name}",
        item_type=ItemType.FILE,
        path=path,
        name=name,
        size=size,
    )


def _make_registry_item(
    path: str = r"HKEY_CURRENT_USER\Software\TestApp",
    name: str = "TestApp",
    item_id: str | None = None,
) -> ResidualItem:
    return ResidualItem(
        id=item_id or f"reg_{name}",
        item_type=ItemType.REGISTRY,
        path=path,
        name=name,
    )


# --- Init tests ---


def test_init_with_backup_manager(tmp_path):
    bm = BackupManager(backup_dir=str(tmp_path / "backups"))
    cleaner = Cleaner(backup_manager=bm)
    assert cleaner.backup_manager is bm


# --- clean: file deletion ---


@pytest.mark.asyncio
async def test_clean_deletes_single_file(tmp_path):
    """Tek bir dosyayı başarıyla siler."""
    backup_dir = str(tmp_path / "backups")
    bm = BackupManager(backup_dir=backup_dir)

    target = tmp_path / "orphan.log"
    target.write_text("log data")
    file_size = target.stat().st_size

    item = _make_file_item(path=str(target), name="orphan.log", size=file_size)
    cleaner = Cleaner(backup_manager=bm)

    result = await cleaner.clean([item], create_backup=False)

    assert not target.exists()
    assert result.total_cleaned == 1
    assert result.total_failed == 0
    assert result.space_freed == file_size
    assert result.backup_id is None
    assert len(result.results) == 1
    assert result.results[0].success is True
    assert result.results[0].item_id == item.id


@pytest.mark.asyncio
async def test_clean_deletes_directory(tmp_path):
    """Dizini shutil.rmtree ile siler."""
    backup_dir = str(tmp_path / "backups")
    bm = BackupManager(backup_dir=backup_dir)

    target_dir = tmp_path / "app_data"
    target_dir.mkdir()
    (target_dir / "config.ini").write_text("key=value")
    (target_dir / "cache.dat").write_bytes(b"\x00" * 200)

    item = _make_file_item(path=str(target_dir), name="app_data", size=0)
    cleaner = Cleaner(backup_manager=bm)

    result = await cleaner.clean([item], create_backup=False)

    assert not target_dir.exists()
    assert result.total_cleaned == 1
    assert result.space_freed > 0


@pytest.mark.asyncio
async def test_clean_multiple_files(tmp_path):
    """Birden fazla dosyayı siler."""
    backup_dir = str(tmp_path / "backups")
    bm = BackupManager(backup_dir=backup_dir)

    files = []
    items = []
    for i in range(3):
        f = tmp_path / f"file_{i}.tmp"
        f.write_text(f"content {i}")
        files.append(f)
        items.append(
            _make_file_item(path=str(f), name=f"file_{i}.tmp", item_id=f"f{i}")
        )

    cleaner = Cleaner(backup_manager=bm)
    result = await cleaner.clean(items, create_backup=False)

    for f in files:
        assert not f.exists()
    assert result.total_cleaned == 3
    assert result.total_failed == 0


# --- clean: error tolerance ---


@pytest.mark.asyncio
async def test_clean_skips_missing_file_continues(tmp_path):
    """Mevcut olmayan dosyayı atlar, diğerlerine devam eder."""
    backup_dir = str(tmp_path / "backups")
    bm = BackupManager(backup_dir=backup_dir)

    existing = tmp_path / "exists.txt"
    existing.write_text("data")

    missing_item = _make_file_item(
        path=str(tmp_path / "missing.txt"), name="missing.txt", item_id="f_missing"
    )
    existing_item = _make_file_item(
        path=str(existing), name="exists.txt", item_id="f_exists"
    )

    cleaner = Cleaner(backup_manager=bm)
    result = await cleaner.clean([missing_item, existing_item], create_backup=False)

    assert not existing.exists()
    assert result.total_cleaned == 1
    assert result.total_failed == 1
    # Failed item has error message
    failed = [r for r in result.results if not r.success]
    assert len(failed) == 1
    assert failed[0].item_id == "f_missing"
    assert failed[0].error is not None


@pytest.mark.asyncio
async def test_clean_all_fail(tmp_path):
    """Tüm öğeler başarısız olduğunda doğru özet döner."""
    backup_dir = str(tmp_path / "backups")
    bm = BackupManager(backup_dir=backup_dir)

    items = [
        _make_file_item(
            path=str(tmp_path / f"ghost_{i}.txt"), name=f"ghost_{i}.txt", item_id=f"g{i}"
        )
        for i in range(3)
    ]

    cleaner = Cleaner(backup_manager=bm)
    result = await cleaner.clean(items, create_backup=False)

    assert result.total_cleaned == 0
    assert result.total_failed == 3
    assert result.space_freed == 0


# --- clean: registry deletion ---


@pytest.mark.asyncio
async def test_clean_deletes_registry_key(tmp_path):
    """Kayıt defteri anahtarını winreg üzerinden siler."""
    backup_dir = str(tmp_path / "backups")
    bm = BackupManager(backup_dir=backup_dir)
    item = _make_registry_item()
    cleaner = Cleaner(backup_manager=bm)

    with patch.object(cleaner, "_delete_registry_key") as mock_del:
        result = await cleaner.clean([item], create_backup=False)

    mock_del.assert_called_once_with(item.path)
    assert result.total_cleaned == 1
    assert result.total_failed == 0


@pytest.mark.asyncio
async def test_clean_registry_failure_continues(tmp_path):
    """Registry silme hatası olduğunda diğer öğelere devam eder."""
    backup_dir = str(tmp_path / "backups")
    bm = BackupManager(backup_dir=backup_dir)

    existing_file = tmp_path / "real.txt"
    existing_file.write_text("content")

    reg_item = _make_registry_item(item_id="reg_fail")
    file_item = _make_file_item(
        path=str(existing_file), name="real.txt", item_id="f_real"
    )

    cleaner = Cleaner(backup_manager=bm)

    def _fail_reg(path):
        raise OSError("Registry silme hatası")

    with patch.object(cleaner, "_delete_registry_key", side_effect=_fail_reg):
        result = await cleaner.clean([reg_item, file_item], create_backup=False)

    assert not existing_file.exists()
    assert result.total_cleaned == 1
    assert result.total_failed == 1
    failed = [r for r in result.results if not r.success]
    assert failed[0].item_id == "reg_fail"
    assert "Registry silme hatası" in failed[0].error


# --- clean: backup integration ---


@pytest.mark.asyncio
async def test_clean_creates_backup_before_deletion(tmp_path):
    """create_backup=True ise silme öncesi yedek oluşturur."""
    backup_dir = str(tmp_path / "backups")
    bm = BackupManager(backup_dir=backup_dir)

    target = tmp_path / "to_delete.cfg"
    target.write_text("config")

    item = _make_file_item(path=str(target), name="to_delete.cfg")
    cleaner = Cleaner(backup_manager=bm)

    result = await cleaner.clean([item], create_backup=True)

    assert result.backup_id is not None
    assert result.backup_id.startswith("backup_")
    assert not target.exists()
    assert result.total_cleaned == 1

    # Yedek dosyanın var olduğunu doğrula
    manifest_path = os.path.join(backup_dir, result.backup_id, "manifest.json")
    assert os.path.exists(manifest_path)


@pytest.mark.asyncio
async def test_clean_no_backup_when_disabled(tmp_path):
    """create_backup=False ise yedek oluşturmaz."""
    backup_dir = str(tmp_path / "backups")
    bm = BackupManager(backup_dir=backup_dir)

    target = tmp_path / "no_backup.txt"
    target.write_text("data")

    item = _make_file_item(path=str(target), name="no_backup.txt")
    cleaner = Cleaner(backup_manager=bm)

    result = await cleaner.clean([item], create_backup=False)

    assert result.backup_id is None
    assert not target.exists()
    # Yedek klasöründe yeni yedek yok
    entries = os.listdir(backup_dir)
    assert len(entries) == 0


@pytest.mark.asyncio
async def test_clean_backup_failure_preserves_files(tmp_path):
    """Yedek oluşmazsa silme durur."""
    bm = AsyncMock(spec=BackupManager)
    bm.create_backup = AsyncMock(side_effect=RuntimeError("Disk full"))

    target = tmp_path / "keep_me.txt"
    target.write_text("important")

    item = _make_file_item(path=str(target), name="keep_me.txt")
    cleaner = Cleaner(backup_manager=bm)

    with pytest.raises(RuntimeError, match="silinmedi"):
        await cleaner.clean([item], create_backup=True)
    assert target.exists()


# --- clean: empty list ---


@pytest.mark.asyncio
async def test_clean_empty_list(tmp_path):
    """Boş liste ile çağrıldığında sorunsuz döner."""
    backup_dir = str(tmp_path / "backups")
    bm = BackupManager(backup_dir=backup_dir)
    cleaner = Cleaner(backup_manager=bm)

    result = await cleaner.clean([], create_backup=False)

    assert result.total_cleaned == 0
    assert result.total_failed == 0
    assert result.space_freed == 0
    assert result.results == []


# --- clean: summary accuracy ---


@pytest.mark.asyncio
async def test_clean_summary_totals_match(tmp_path):
    """total_cleaned + total_failed = toplam öğe sayısı."""
    backup_dir = str(tmp_path / "backups")
    bm = BackupManager(backup_dir=backup_dir)

    existing = tmp_path / "ok.txt"
    existing.write_text("ok")

    items = [
        _make_file_item(path=str(existing), name="ok.txt", item_id="ok"),
        _make_file_item(
            path=str(tmp_path / "nope.txt"), name="nope.txt", item_id="nope"
        ),
    ]

    cleaner = Cleaner(backup_manager=bm)
    result = await cleaner.clean(items, create_backup=False)

    assert result.total_cleaned + result.total_failed == len(items)
    assert len(result.results) == len(items)


@pytest.mark.asyncio
async def test_clean_space_freed_only_counts_successful(tmp_path):
    """space_freed yalnızca başarıyla silinen dosyaların boyutunu sayar."""
    backup_dir = str(tmp_path / "backups")
    bm = BackupManager(backup_dir=backup_dir)

    real = tmp_path / "real.dat"
    real.write_bytes(b"x" * 500)
    real_size = real.stat().st_size

    items = [
        _make_file_item(path=str(real), name="real.dat", size=real_size, item_id="real"),
        _make_file_item(
            path=str(tmp_path / "fake.dat"), name="fake.dat", size=999, item_id="fake"
        ),
    ]

    cleaner = Cleaner(backup_manager=bm)
    result = await cleaner.clean(items, create_backup=False)

    assert result.space_freed == real_size
