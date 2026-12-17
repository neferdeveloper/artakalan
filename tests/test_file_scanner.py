"""Dosya tarayici birim testleri."""

import pytest

from models.schemas import ItemType, ScanProgress
from services.file_scanner import FileScanner


@pytest.fixture
def scanner() -> FileScanner:
    return FileScanner()


@pytest.fixture
def temp_tree(tmp_path):
    orphan_dir = tmp_path / 'OrphanApp'
    orphan_dir.mkdir()
    (orphan_dir / 'config.ini').write_text('0123456789')
    (orphan_dir / 'data.dat').write_text('01234567890123456789')
    installed_dir = tmp_path / 'InstalledApp'
    installed_dir.mkdir()
    (installed_dir / 'readme.txt').write_text('hello')
    return tmp_path


class TestIsOrphaned:
    def test_exact_match_not_orphaned(self, scanner: FileScanner):
        assert scanner._is_orphaned("Adobe", {"adobe", "creative", "suite"}) is False

    def test_case_insensitive_match(self, scanner: FileScanner):
        assert scanner._is_orphaned("google", {"google", "chrome"}) is False
        assert scanner._is_orphaned("GOOGLE", {"google", "chrome"}) is False

    def test_app_name_in_dir_name(self, scanner: FileScanner):
        assert scanner._is_orphaned("Mozilla Firefox Data", {"firefox"}) is False

    def test_keyword_in_folder(self, scanner: FileScanner):
        assert scanner._is_orphaned("Steam", {"steam", "valve"}) is False

    def test_no_match_is_orphaned(self, scanner: FileScanner):
        assert scanner._is_orphaned("SomeRandomApp", {"google", "chrome", "firefox"}) is True

    def test_empty_installed_apps(self, scanner: FileScanner):
        assert scanner._is_orphaned("AnyFolder", set()) is True

    def test_short_words_ignored(self, scanner: FileScanner):
        assert scanner._is_orphaned("VBRuntime", {"vb"}) is True

    def test_dir_name_in_app_name(self, scanner: FileScanner):
        assert scanner._is_orphaned("Spotify", {"spotify music player", "spotify"}) is False


class TestScanDirectory:
    def test_finds_orphan_folders(self, scanner: FileScanner, temp_tree):
        items = scanner._scan_directory(str(temp_tree), {"installedapp"})
        names = {item.name for item in items}
        assert names == {"OrphanApp"}
        assert items[0].item_type == ItemType.FILE
        assert items[0].file_count == 2

    def test_skips_installed_app_dirs(self, scanner: FileScanner, temp_tree):
        items = scanner._scan_directory(str(temp_tree), {"installedapp", "orphanapp"})
        assert items == []

    def test_all_orphaned_when_no_apps(self, scanner: FileScanner, temp_tree):
        items = scanner._scan_directory(str(temp_tree), set())
        names = {item.name for item in items}
        assert names == {"OrphanApp", "InstalledApp"}



class TestScan:
    @pytest.mark.asyncio
    async def test_scan_with_custom_paths(self, tmp_path, monkeypatch):
        orphan = tmp_path / "UnknownApp"
        orphan.mkdir()
        (orphan / "file.txt").write_text("data")
        scanner = FileScanner()
        scanner.SCAN_PATHS = [str(tmp_path)]
        monkeypatch.setattr(scanner, "_get_installed_apps", lambda: ([], []))
        items = await scanner.scan(scan_id="test-scan")
        assert len(items) == 1
        assert items[0].name == "UnknownApp"
        assert items[0].item_type == ItemType.FILE
        assert items[0].file_count == 1

    @pytest.mark.asyncio
    async def test_scan_progress_callback(self, tmp_path, monkeypatch):
        orphan = tmp_path / "SomeApp"
        orphan.mkdir()
        (orphan / "a.txt").write_text("x")
        scanner = FileScanner()
        scanner.SCAN_PATHS = [str(tmp_path)]
        monkeypatch.setattr(scanner, "_get_installed_apps", lambda: ([], []))
        progress_updates = []

        async def on_progress(p: ScanProgress):
            progress_updates.append(p)

        await scanner.scan(progress_callback=on_progress, scan_id="prog-test")
        assert len(progress_updates) >= 2
        last = progress_updates[-1]
        assert last.status == "completed"
        assert last.percent == 100
        assert last.scan_id == "prog-test"

    @pytest.mark.asyncio
    async def test_scan_handles_permission_errors(self, tmp_path, monkeypatch):
        good = tmp_path / "GoodApp"
        good.mkdir()
        (good / "ok.txt").write_text("ok")
        scanner = FileScanner()
        scanner.SCAN_PATHS = ["/nonexistent/path", str(tmp_path)]
        monkeypatch.setattr(scanner, "_get_installed_apps", lambda: ([], []))
        items = await scanner.scan(scan_id="err-test")
        assert len(items) == 1
        assert items[0].name == "GoodApp"

    @pytest.mark.asyncio
    async def test_scan_returns_folder_metadata(self, tmp_path, monkeypatch):
        app_dir = tmp_path / "TestApp"
        app_dir.mkdir()
        (app_dir / "data.bin").write_bytes(b"\x00" * 100)
        scanner = FileScanner()
        scanner.SCAN_PATHS = [str(tmp_path)]
        monkeypatch.setattr(scanner, "_get_installed_apps", lambda: ([], []))
        items = await scanner.scan(scan_id="meta-test")
        assert len(items) == 1
        item = items[0]
        assert item.path == str(app_dir)
        assert item.size == 100
        assert item.last_modified is not None
        assert item.name == "TestApp"

    @pytest.mark.asyncio
    async def test_scan_no_callback(self, tmp_path):
        scanner = FileScanner()
        scanner.SCAN_PATHS = [str(tmp_path)]
        items = await scanner.scan()
        assert isinstance(items, list)

    @pytest.mark.asyncio
    async def test_scan_generates_unique_ids(self, tmp_path, monkeypatch):
        (tmp_path / "AppA").mkdir()
        (tmp_path / "AppA" / "a.txt").write_text("a")
        (tmp_path / "AppB").mkdir()
        (tmp_path / "AppB" / "b.txt").write_text("b")
        scanner = FileScanner()
        scanner.SCAN_PATHS = [str(tmp_path)]
        monkeypatch.setattr(scanner, "_get_installed_apps", lambda: ([], []))
        items = await scanner.scan(scan_id="id-test")
        ids = [item.id for item in items]
        assert len(ids) == len(set(ids))


class TestGetInstalledApps:
    def test_returns_tuple_of_lists(self, scanner: FileScanner):
        names, publishers = scanner._get_installed_apps()
        assert isinstance(names, list)
        assert isinstance(publishers, list)

    def test_no_duplicates(self, scanner: FileScanner):
        names, publishers = scanner._get_installed_apps()
        assert len(names) == len(set(names))
        assert len(publishers) == len(set(publishers))
