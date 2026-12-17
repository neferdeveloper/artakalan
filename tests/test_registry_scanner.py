"""Kayıt defteri tarayıcı birim testleri."""

from unittest.mock import patch, MagicMock

import pytest

from models.schemas import ItemType, ScanProgress
from services.registry_scanner import RegistryScanner


# ------------------------------------------------------------------
# Fixtures
# ------------------------------------------------------------------


@pytest.fixture
def scanner() -> RegistryScanner:
    """Temiz bir RegistryScanner örneği döndürür."""
    return RegistryScanner()


# ------------------------------------------------------------------
# _is_orphaned tests
# ------------------------------------------------------------------


class TestIsOrphaned:
    """_is_orphaned metodu testleri."""

    def test_exact_match_not_orphaned(self, scanner: RegistryScanner):
        """Anahtar adı yüklü uygulama adıyla eşleşirse orphan değil."""
        assert scanner._is_orphaned("Adobe", ["Adobe Creative Suite"]) is False

    def test_case_insensitive_match(self, scanner: RegistryScanner):
        """Eşleşme büyük/küçük harf duyarsız olmalı."""
        assert scanner._is_orphaned("google", ["Google Chrome"]) is False
        assert scanner._is_orphaned("GOOGLE", ["google chrome"]) is False

    def test_app_name_in_key_name(self, scanner: RegistryScanner):
        """Uygulama adı anahtar adında geçiyorsa orphan değil."""
        assert scanner._is_orphaned("Mozilla Firefox Data", ["Firefox"]) is False

    def test_word_match(self, scanner: RegistryScanner):
        """Uygulama adının anlamlı kelimeleri anahtar adında geçiyorsa orphan değil."""
        assert scanner._is_orphaned("SteamLibrary", ["Valve Steam Client"]) is False

    def test_no_match_is_orphaned(self, scanner: RegistryScanner):
        """Hiçbir eşleşme yoksa orphan."""
        assert scanner._is_orphaned("SomeRandomApp", ["Google Chrome", "Firefox"]) is True

    def test_empty_installed_apps(self, scanner: RegistryScanner):
        """Yüklü uygulama listesi boşsa her şey orphan."""
        assert scanner._is_orphaned("AnyKey", []) is True

    def test_short_words_ignored(self, scanner: RegistryScanner):
        """2 karakter veya daha kısa kelimeler eşleşmede kullanılmamalı."""
        assert scanner._is_orphaned("VBRuntime", ["VB 6.0"]) is True

    def test_key_name_in_app_name(self, scanner: RegistryScanner):
        """Anahtar adı uygulama adının içinde geçiyorsa orphan değil."""
        assert scanner._is_orphaned("Spotify", ["Spotify Music Player"]) is False


# ------------------------------------------------------------------
# _should_skip_hkcr_key tests
# ------------------------------------------------------------------


class TestShouldSkipHkcrKey:
    """_should_skip_hkcr_key statik metodu testleri."""

    def test_skip_file_extensions(self):
        """Dosya uzantıları (. ile başlayan) atlanmalı."""
        assert RegistryScanner._should_skip_hkcr_key(".txt") is True
        assert RegistryScanner._should_skip_hkcr_key(".exe") is True
        assert RegistryScanner._should_skip_hkcr_key(".mp3") is True

    def test_skip_system_entries(self):
        """Bilinen sistem girdileri atlanmalı."""
        assert RegistryScanner._should_skip_hkcr_key("CLSID") is True
        assert RegistryScanner._should_skip_hkcr_key("Interface") is True
        assert RegistryScanner._should_skip_hkcr_key("TypeLib") is True
        assert RegistryScanner._should_skip_hkcr_key("Wow6432Node") is True
        assert RegistryScanner._should_skip_hkcr_key("AppID") is True

    def test_allow_app_specific_entries(self):
        """Uygulama-spesifik girdiler atlanmamalı."""
        assert RegistryScanner._should_skip_hkcr_key("AdobeAcrobat") is False
        assert RegistryScanner._should_skip_hkcr_key("GoogleChrome") is False
        assert RegistryScanner._should_skip_hkcr_key("SomeApp.Document") is False

    def test_skip_prefixed_subkeys(self):
        """Sistem girdilerinin alt anahtarları da atlanmalı."""
        assert RegistryScanner._should_skip_hkcr_key("CLSID\\{some-guid}") is True


# ------------------------------------------------------------------
# _get_installed_apps tests
# ------------------------------------------------------------------


class TestGetInstalledApps:
    """_get_installed_apps metodu testleri."""

    def test_returns_list(self, scanner: RegistryScanner):
        """Her zaman bir liste döner (Windows dışında boş)."""
        apps = scanner._get_installed_apps()
        assert isinstance(apps, list)

    def test_no_duplicates(self, scanner: RegistryScanner):
        """Dönen listede tekrar olmamalı."""
        apps = scanner._get_installed_apps()
        assert len(apps) == len(set(apps))


# ------------------------------------------------------------------
# Mock-based scan tests (winreg simülasyonu)
# ------------------------------------------------------------------


def _make_mock_winreg(registry_data: dict):
    """winreg modülünü simüle eden mock oluşturur.

    registry_data format:
    {
        (hive, subkey): {
            "children": ["child1", "child2"],
            "values_list": [("ValueName", "data", 1)],
            "named_values": {"DisplayName": ("App Name", 1)},
        }
    }
    """
    mock_winreg = MagicMock()
    mock_winreg.HKEY_CURRENT_USER = 0x80000001
    mock_winreg.HKEY_LOCAL_MACHINE = 0x80000002
    mock_winreg.HKEY_CLASSES_ROOT = 0x80000000

    class FakeKey:
        def __init__(self, hive, subkey):
            self.hive = hive
            self.subkey = subkey

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

    def _resolve_key(hive_or_key, subkey):
        """Resolve hive and full subkey path from OpenKey arguments.

        Handles both OpenKey(HIVE, path) and OpenKey(FakeKey, child_name).
        """
        if isinstance(hive_or_key, FakeKey):
            hive = hive_or_key.hive
            if hive_or_key.subkey:
                full_subkey = f"{hive_or_key.subkey}\\{subkey}"
            else:
                full_subkey = subkey
        else:
            hive = hive_or_key
            full_subkey = subkey
        return hive, full_subkey

    def open_key(hive_or_key, subkey):
        hive, full_subkey = _resolve_key(hive_or_key, subkey)
        key = (hive, full_subkey)
        if key not in registry_data:
            raise FileNotFoundError(f"Key not found: {full_subkey}")
        return FakeKey(hive, full_subkey)

    def query_info_key(fake_key):
        data = registry_data.get((fake_key.hive, fake_key.subkey), {"children": []})
        children = data.get("children", [])
        num_values = len(data.get("values_list", []))
        return (len(children), num_values, 0)

    def enum_key(fake_key, index):
        data = registry_data.get((fake_key.hive, fake_key.subkey), {"children": []})
        children = data.get("children", [])
        if index >= len(children):
            raise OSError("No more data")
        return children[index]

    def enum_value(fake_key, index):
        data = registry_data.get((fake_key.hive, fake_key.subkey), {})
        values = data.get("values_list", [])
        if index >= len(values):
            raise OSError("No more data")
        return values[index]

    def query_value_ex(fake_key, value_name):
        data = registry_data.get((fake_key.hive, fake_key.subkey), {})
        values = data.get("named_values", {})
        if value_name not in values:
            raise FileNotFoundError(f"Value not found: {value_name}")
        return values[value_name]

    mock_winreg.OpenKey = open_key
    mock_winreg.QueryInfoKey = query_info_key
    mock_winreg.EnumKey = enum_key
    mock_winreg.EnumValue = enum_value
    mock_winreg.QueryValueEx = query_value_ex

    return mock_winreg


class TestScanWithMockRegistry:
    """Mock winreg ile scan metodu testleri."""

    @pytest.mark.asyncio
    async def test_scan_finds_orphaned_keys(self):
        """Orphan kayıt defteri anahtarlarını bulur."""
        mock_wr = _make_mock_winreg({
            # HKCU\Software — 2 child: one installed, one orphan
            (0x80000001, r"Software"): {
                "children": ["InstalledApp", "OrphanApp"],
            },
            # OrphanApp subkey for value reading
            (0x80000001, r"Software\OrphanApp"): {
                "children": [],
                "values_list": [("Setting", "value", 1)],
            },
            # InstalledApp subkey
            (0x80000001, r"Software\InstalledApp"): {
                "children": [],
            },
            # HKLM\SOFTWARE — empty
            (0x80000002, r"SOFTWARE"): {
                "children": [],
            },
            # HKCR — empty
            (0x80000000, ""): {
                "children": [],
            },
            # Uninstall keys — InstalledApp is installed
            (0x80000002, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"): {
                "children": ["InstalledApp"],
            },
            (0x80000002, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\InstalledApp"): {
                "children": [],
                "named_values": {"DisplayName": ("InstalledApp", 1)},
            },
            (0x80000001, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"): {
                "children": [],
            },
        })

        with patch("services.registry_scanner.winreg", mock_wr), \
             patch("services.registry_scanner._HIVE_PREFIX", {
                 0x80000001: "HKCU",
                 0x80000002: "HKLM",
                 0x80000000: "HKCR",
             }):
            scanner = RegistryScanner.__new__(RegistryScanner)
            scanner.SCAN_KEYS = [
                (0x80000001, r"Software"),
                (0x80000002, r"SOFTWARE"),
                (0x80000000, ""),
            ]
            scanner._UNINSTALL_KEYS = [
                (0x80000002, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
                (0x80000001, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
            ]

            items = await scanner.scan(scan_id="test-reg")

        assert len(items) == 1
        assert items[0].name == "OrphanApp"
        assert items[0].item_type == ItemType.REGISTRY
        assert items[0].path == r"HKCU\Software\OrphanApp"

    @pytest.mark.asyncio
    async def test_scan_skips_hkcr_system_entries(self):
        """HKCR altında dosya uzantıları ve sistem girdilerini atlar."""
        mock_wr = _make_mock_winreg({
            (0x80000001, r"Software"): {"children": []},
            (0x80000002, r"SOFTWARE"): {"children": []},
            (0x80000000, ""): {
                "children": [".txt", "CLSID", "Interface", "SomeOrphanApp"],
            },
            (0x80000000, "SomeOrphanApp"): {
                "children": [],
            },
            # Uninstall — empty
            (0x80000002, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"): {
                "children": [],
            },
            (0x80000001, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"): {
                "children": [],
            },
        })

        with patch("services.registry_scanner.winreg", mock_wr), \
             patch("services.registry_scanner._HIVE_PREFIX", {
                 0x80000001: "HKCU",
                 0x80000002: "HKLM",
                 0x80000000: "HKCR",
             }):
            scanner = RegistryScanner.__new__(RegistryScanner)
            scanner.SCAN_KEYS = [
                (0x80000001, r"Software"),
                (0x80000002, r"SOFTWARE"),
                (0x80000000, ""),
            ]
            scanner._UNINSTALL_KEYS = [
                (0x80000002, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
                (0x80000001, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
            ]

            items = await scanner.scan(scan_id="hkcr-test")

        # Yalnızca SomeOrphanApp bulunmalı; .txt, CLSID, Interface atlanmalı
        assert len(items) == 1
        assert items[0].name == "SomeOrphanApp"
        assert items[0].path == r"HKCR\SomeOrphanApp"

    @pytest.mark.asyncio
    async def test_scan_progress_callback(self):
        """Progress callback doğru şekilde çağrılır."""
        mock_wr = _make_mock_winreg({
            (0x80000001, r"Software"): {"children": []},
            (0x80000002, r"SOFTWARE"): {"children": []},
            (0x80000000, ""): {"children": []},
            (0x80000002, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"): {
                "children": [],
            },
            (0x80000001, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"): {
                "children": [],
            },
        })

        progress_updates: list[ScanProgress] = []

        async def on_progress(p: ScanProgress):
            progress_updates.append(p)

        with patch("services.registry_scanner.winreg", mock_wr), \
             patch("services.registry_scanner._HIVE_PREFIX", {
                 0x80000001: "HKCU",
                 0x80000002: "HKLM",
                 0x80000000: "HKCR",
             }):
            scanner = RegistryScanner.__new__(RegistryScanner)
            scanner.SCAN_KEYS = [
                (0x80000001, r"Software"),
                (0x80000002, r"SOFTWARE"),
                (0x80000000, ""),
            ]
            scanner._UNINSTALL_KEYS = [
                (0x80000002, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
                (0x80000001, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
            ]

            await scanner.scan(progress_callback=on_progress, scan_id="prog-test")

        # En az 4 güncelleme: 3 hive scanning + 1 completed
        assert len(progress_updates) >= 4
        last = progress_updates[-1]
        assert last.status == "completed"
        assert last.percent == 100
        assert last.scan_id == "prog-test"

    @pytest.mark.asyncio
    async def test_scan_handles_permission_errors(self):
        """Erişim hatası olan anahtarları atlayıp devam eder."""
        mock_wr = _make_mock_winreg({
            (0x80000002, r"SOFTWARE"): {"children": []},
            (0x80000000, ""): {"children": []},
            (0x80000002, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"): {
                "children": [],
            },
            (0x80000001, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"): {
                "children": [],
            },
        })
        # HKCU\Software erişim reddedilsin
        # (key not in registry_data → FileNotFoundError from OpenKey)

        with patch("services.registry_scanner.winreg", mock_wr), \
             patch("services.registry_scanner._HIVE_PREFIX", {
                 0x80000001: "HKCU",
                 0x80000002: "HKLM",
                 0x80000000: "HKCR",
             }):
            scanner = RegistryScanner.__new__(RegistryScanner)
            scanner.SCAN_KEYS = [
                (0x80000001, r"Software"),  # Bu hata verecek
                (0x80000002, r"SOFTWARE"),
                (0x80000000, ""),
            ]
            scanner._UNINSTALL_KEYS = [
                (0x80000002, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
                (0x80000001, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
            ]

            # Hata vermeden tamamlanmalı
            items = await scanner.scan(scan_id="err-test")
            assert isinstance(items, list)

    @pytest.mark.asyncio
    async def test_scan_no_callback(self):
        """Callback olmadan tarama çalışır."""
        mock_wr = _make_mock_winreg({
            (0x80000001, r"Software"): {"children": []},
            (0x80000002, r"SOFTWARE"): {"children": []},
            (0x80000000, ""): {"children": []},
            (0x80000002, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"): {
                "children": [],
            },
            (0x80000001, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"): {
                "children": [],
            },
        })

        with patch("services.registry_scanner.winreg", mock_wr), \
             patch("services.registry_scanner._HIVE_PREFIX", {
                 0x80000001: "HKCU",
                 0x80000002: "HKLM",
                 0x80000000: "HKCR",
             }):
            scanner = RegistryScanner.__new__(RegistryScanner)
            scanner.SCAN_KEYS = [
                (0x80000001, r"Software"),
                (0x80000002, r"SOFTWARE"),
                (0x80000000, ""),
            ]
            scanner._UNINSTALL_KEYS = [
                (0x80000002, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
                (0x80000001, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
            ]

            items = await scanner.scan()
            assert isinstance(items, list)

    @pytest.mark.asyncio
    async def test_scan_generates_unique_ids(self):
        """Her kayıt defteri girdisi için benzersiz ID üretilir."""
        mock_wr = _make_mock_winreg({
            (0x80000001, r"Software"): {
                "children": ["Orphan1", "Orphan2", "Orphan3"],
            },
            (0x80000001, r"Software\Orphan1"): {"children": []},
            (0x80000001, r"Software\Orphan2"): {"children": []},
            (0x80000001, r"Software\Orphan3"): {"children": []},
            (0x80000002, r"SOFTWARE"): {"children": []},
            (0x80000000, ""): {"children": []},
            (0x80000002, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"): {
                "children": [],
            },
            (0x80000001, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"): {
                "children": [],
            },
        })

        with patch("services.registry_scanner.winreg", mock_wr), \
             patch("services.registry_scanner._HIVE_PREFIX", {
                 0x80000001: "HKCU",
                 0x80000002: "HKLM",
                 0x80000000: "HKCR",
             }):
            scanner = RegistryScanner.__new__(RegistryScanner)
            scanner.SCAN_KEYS = [
                (0x80000001, r"Software"),
                (0x80000002, r"SOFTWARE"),
                (0x80000000, ""),
            ]
            scanner._UNINSTALL_KEYS = [
                (0x80000002, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
                (0x80000001, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
            ]

            items = await scanner.scan(scan_id="id-test")

        ids = [item.id for item in items]
        assert len(ids) == len(set(ids)), "IDs should be unique"
        assert len(items) == 3

    @pytest.mark.asyncio
    async def test_scan_cross_references_installed_apps(self):
        """Yüklü uygulamalara ait anahtarlar filtrelenir."""
        mock_wr = _make_mock_winreg({
            (0x80000001, r"Software"): {
                "children": ["Google", "OrphanTool", "Microsoft"],
            },
            (0x80000001, r"Software\Google"): {"children": []},
            (0x80000001, r"Software\OrphanTool"): {"children": []},
            (0x80000001, r"Software\Microsoft"): {"children": []},
            (0x80000002, r"SOFTWARE"): {"children": []},
            (0x80000000, ""): {"children": []},
            # Uninstall: Google Chrome ve Microsoft Edge yüklü
            (0x80000002, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"): {
                "children": ["GoogleChrome", "MicrosoftEdge"],
            },
            (0x80000002, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\GoogleChrome"): {
                "children": [],
                "named_values": {"DisplayName": ("Google Chrome", 1)},
            },
            (0x80000002, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\MicrosoftEdge"): {
                "children": [],
                "named_values": {"DisplayName": ("Microsoft Edge", 1)},
            },
            (0x80000001, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"): {
                "children": [],
            },
        })

        with patch("services.registry_scanner.winreg", mock_wr), \
             patch("services.registry_scanner._HIVE_PREFIX", {
                 0x80000001: "HKCU",
                 0x80000002: "HKLM",
                 0x80000000: "HKCR",
             }):
            scanner = RegistryScanner.__new__(RegistryScanner)
            scanner.SCAN_KEYS = [
                (0x80000001, r"Software"),
                (0x80000002, r"SOFTWARE"),
                (0x80000000, ""),
            ]
            scanner._UNINSTALL_KEYS = [
                (0x80000002, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
                (0x80000001, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
            ]

            items = await scanner.scan(scan_id="cross-ref-test")

        # Google ve Microsoft yüklü → yalnızca OrphanTool orphan
        assert len(items) == 1
        assert items[0].name == "OrphanTool"

    @pytest.mark.asyncio
    async def test_scan_reports_registry_path_and_key_info(self):
        """Her bulunan öğe için kayıt defteri yolu ve anahtar adı raporlanır."""
        mock_wr = _make_mock_winreg({
            (0x80000001, r"Software"): {
                "children": ["OrphanApp"],
            },
            (0x80000001, r"Software\OrphanApp"): {
                "children": [],
                "values_list": [("Config", "some_value", 1)],
            },
            (0x80000002, r"SOFTWARE"): {"children": []},
            (0x80000000, ""): {"children": []},
            (0x80000002, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"): {
                "children": [],
            },
            (0x80000001, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"): {
                "children": [],
            },
        })

        with patch("services.registry_scanner.winreg", mock_wr), \
             patch("services.registry_scanner._HIVE_PREFIX", {
                 0x80000001: "HKCU",
                 0x80000002: "HKLM",
                 0x80000000: "HKCR",
             }):
            scanner = RegistryScanner.__new__(RegistryScanner)
            scanner.SCAN_KEYS = [
                (0x80000001, r"Software"),
                (0x80000002, r"SOFTWARE"),
                (0x80000000, ""),
            ]
            scanner._UNINSTALL_KEYS = [
                (0x80000002, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
                (0x80000001, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
            ]

            items = await scanner.scan(scan_id="info-test")

        assert len(items) == 1
        item = items[0]
        assert item.path == r"HKCU\Software\OrphanApp"
        assert item.name == "OrphanApp"
        assert item.item_type == ItemType.REGISTRY
        # id should be a non-empty string
        assert len(item.id) == 16


# ------------------------------------------------------------------
# Non-Windows graceful fallback tests
# ------------------------------------------------------------------


class TestNonWindowsFallback:
    """winreg mevcut olmadığında graceful fallback testleri."""

    def test_get_installed_apps_returns_empty(self):
        """winreg yoksa boş liste döner."""
        with patch("services.registry_scanner.winreg", None):
            scanner = RegistryScanner.__new__(RegistryScanner)
            scanner._UNINSTALL_KEYS = []
            apps = scanner._get_installed_apps()
            assert apps == []

    def test_scan_hive_returns_empty(self):
        """winreg yoksa _scan_hive boş liste döner."""
        with patch("services.registry_scanner.winreg", None):
            scanner = RegistryScanner.__new__(RegistryScanner)
            items = scanner._scan_hive(0, "Software", [])
            assert items == []

    @pytest.mark.asyncio
    async def test_scan_returns_empty_on_non_windows(self):
        """winreg yoksa scan boş liste döner."""
        with patch("services.registry_scanner.winreg", None):
            scanner = RegistryScanner.__new__(RegistryScanner)
            scanner.SCAN_KEYS = []
            scanner._UNINSTALL_KEYS = []
            items = await scanner.scan(scan_id="non-win")
            assert items == []
