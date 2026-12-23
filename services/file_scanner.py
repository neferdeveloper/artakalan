"""Dosya tarayici servisi - Windows dosya sisteminde artik dosyalari tespit eder."""

import logging
import os
import uuid
import asyncio
from services.protection import is_own_folder
from services.windows_evidence import is_reparse
from datetime import datetime, timezone
from typing import Callable, Awaitable

from models.schemas import ItemType, ResidualItem, ScanProgress

logger = logging.getLogger(__name__)

try:
    import winreg
except ImportError:
    winreg = None


# Sistem / aktif yazilim klasorleri - bunlari ASLA orphan olarak gosterme
_SKIP_DIRS = frozenset([
    # Windows sistem
    "microsoft", "windows", "windowsapps", "packages", "systemapps",
    "microsoft.net", ".net", "common files", "internet explorer",
    "windows defender", "windows mail", "windows media player",
    "windows multimedia platform", "windows nt", "windows photo viewer",
    "windows portable devices", "windows security", "windows sidebar",
    "windowspowershell", "desktop", "documents", "downloads",
    "music", "pictures", "videos", "onedrive", "appdata",
    "default", "public", "all users", "defaultapppool",
    "microsoft shared", "reference assemblies", "msbuild",
    "package cache", "installer", "assembly", "winsxs",
    "system32", "syswow64", "temp", "tmp",
    # Donanim / surucu
    "realtek", "intel", "nvidia", "nvidia corporation", "amd",
    "asus", "asustek", "asus framework service",
    # Guvenlik yazilimlari
    "kaspersky", "kaspersky lab",
    "eset", "bitdefender", "trend micro", "sophos",
    "windows defender advanced threat protection",
    # Aktif servisler / platformlar
    "razer", "razer inc",
    "rockstar games", "launcher",
    "tencent", "qqpcmgr",
    "usoprivate", "expeditedappregistrations",
    "uwp",
    "whesvc", "aifabric_usage_summary",
    # Windows dahili
    "connecteddevicesplatform", "comms", "identitycrl",
    "speech", "speech_onecore", "inputpersonalization",
    "webcache", "inetcache", "networker",
    "microsoft\\crypto", "microsoft\\protect",
    "microsoft\\windows", "microsoft\\edge",
    "microsoft\\teams", "microsoft\\onedrive",
    # Genel sistem klasorleri
    "programs", "publishers", "crashdumps", "crashreportclient",
    "diagnostics", "dbg", "nuget", "cef",
    "toastnotificationmanagercompat", "ngconsentmanager",
    "cloud", "mssdk", "link2ea", "eacrashreporter",
    "acsdkinslog", "pc manager store",
])

MAX_ITEMS = 800


class FileScanner:
    """Windows dosya sisteminde artik dosyalari tespit eder."""

    SCAN_PATHS: list[str] = [
        os.path.expandvars(r"%APPDATA%"),
        os.path.expandvars(r"%LOCALAPPDATA%"),
        os.path.expandvars(r"%PROGRAMDATA%"),
        os.environ.get("PROGRAMFILES", r"C:\Program Files"),
        os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"),
    ]

    _UNINSTALL_KEYS: list[tuple] = []

    def __init__(self) -> None:
        if winreg is not None:
            self._UNINSTALL_KEYS = [
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
                (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
                (winreg.HKEY_CURRENT_USER, r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
            ]

    async def scan(
        self,
        progress_callback: Callable[[ScanProgress], Awaitable[None]] | None = None,
        scan_id: str | None = None,
    ) -> list[ResidualItem]:
        scan_id = scan_id or uuid.uuid4().hex[:12]
        installed_names, installed_publishers = self._get_installed_apps()
        # Tum bilinen kelimeleri birlestir
        known_keywords = self._build_known_keywords(installed_names, installed_publishers)
        logger.info(
            "Dosya taramasi baslatildi (scan_id=%s). %d yuklu uygulama, %d anahtar kelime.",
            scan_id, len(installed_names), len(known_keywords),
        )

        items: list[ResidualItem] = []
        valid_paths = [p for p in self.SCAN_PATHS if os.path.isdir(p)]
        total_paths = len(valid_paths)

        for idx, scan_path in enumerate(valid_paths):
            if len(items) >= MAX_ITEMS:
                break
            await self._report_progress(
                progress_callback, scan_id=scan_id,
                percent=int((idx / max(total_paths, 1)) * 90),
                current_path=scan_path, items_found=len(items), status="scanning",
            )
            found = await asyncio.to_thread(self._scan_directory, scan_path, known_keywords)
            items.extend(found)

        items = items[:MAX_ITEMS]

        await self._report_progress(
            progress_callback, scan_id=scan_id,
            percent=100, current_path="", items_found=len(items), status="completed",
        )
        logger.info("Dosya taramasi tamamlandi (scan_id=%s). %d artik klasor.", scan_id, len(items))
        return items

    def _get_installed_apps(self) -> tuple[list[str], list[str]]:
        """Registry'den yuklu uygulama adlarini VE publisher'larini dondurur."""
        if winreg is None:
            return [], []

        names: list[str] = []
        publishers: list[str] = []
        for hive, subkey in self._UNINSTALL_KEYS:
            try:
                with winreg.OpenKey(hive, subkey) as key:
                    count = winreg.QueryInfoKey(key)[0]
                    for i in range(count):
                        try:
                            sk_name = winreg.EnumKey(key, i)
                            with winreg.OpenKey(key, sk_name) as app_key:
                                # DisplayName
                                try:
                                    name, _ = winreg.QueryValueEx(app_key, "DisplayName")
                                    if name and isinstance(name, str):
                                        names.append(name.strip())
                                except FileNotFoundError:
                                    pass
                                # Publisher
                                try:
                                    pub, _ = winreg.QueryValueEx(app_key, "Publisher")
                                    if pub and isinstance(pub, str):
                                        publishers.append(pub.strip())
                                except FileNotFoundError:
                                    pass
                                # InstallLocation (klasor yolu)
                                try:
                                    loc, _ = winreg.QueryValueEx(app_key, "InstallLocation")
                                    if loc and isinstance(loc, str) and os.path.isdir(loc):
                                        # Klasor adini da ekle
                                        folder_name = os.path.basename(loc.rstrip("\\/"))
                                        if folder_name:
                                            names.append(folder_name)
                                except FileNotFoundError:
                                    pass
                        except OSError:
                            continue
            except OSError as exc:
                logger.debug("Kayit defteri okunamadi (%s): %s", subkey, exc)

        return list(set(names)), list(set(publishers))

    def _build_known_keywords(self, names: list[str], publishers: list[str]) -> set[str]:
        """Yuklu uygulama ve publisher isimlerinden anahtar kelime seti olusturur."""
        keywords: set[str] = set()
        for text in names + publishers:
            lower = text.lower().strip()
            if len(lower) > 2:
                keywords.add(lower)
            # Kelimelere ayir
            for word in lower.replace("-", " ").replace("_", " ").split():
                if len(word) > 2:
                    keywords.add(word)
        return keywords

    def _should_skip(self, dir_name: str) -> bool:
        """Bu klasor atlanmali mi? (sistem, aktif yazilim, vb.)"""
        lower = dir_name.lower().strip()
        # Bilinen atlanacak klasorler
        if lower in _SKIP_DIRS:
            return True
        # Gizli/GUID klasorleri
        if lower.startswith(".") or lower.startswith("{"):
            return True
        # Cok kisa isimler
        if len(lower) <= 2:
            return True
        return False

    def _is_orphaned(self, dir_name: str, known_keywords: set[str]) -> bool:
        """Klasorun yuklu bir uygulamaya ait olup olmadigini kontrol eder.

        Hem tam isim hem de kelimelere ayirarak kontrol yapar.
        """
        dir_lower = dir_name.lower().strip()

        # Tam isim eslesmesi
        if dir_lower in known_keywords:
            return False

        # Klasor adinin kelimeleri
        dir_words = [w for w in dir_lower.replace("-", " ").replace("_", " ").split() if len(w) > 2]

        # Herhangi bir kelime bilinen keyword'lerde var mi
        for word in dir_words:
            if word in known_keywords:
                return False

        # Keyword'lerden herhangi biri klasor adinda geciyor mu
        for kw in known_keywords:
            if len(kw) > 3 and kw in dir_lower:
                return False
            if len(dir_lower) > 3 and dir_lower in kw:
                return False

        return True

    def _scan_directory(self, base_path: str, known_keywords: set[str]) -> list[ResidualItem]:
        items: list[ResidualItem] = []
        try:
            entries = os.listdir(base_path)
        except (PermissionError, OSError) as exc:
            logger.warning("Klasor listelenemedi: %s - %s", base_path, exc)
            return items

        for entry in entries:
            full_path = os.path.join(base_path, entry)
            if is_reparse(full_path):
                continue
            try:
                if not os.path.isdir(full_path):
                    continue
            except (PermissionError, OSError):
                continue

            if self._should_skip(entry) or is_own_folder(full_path):
                continue
            if not self._is_orphaned(entry, known_keywords):
                continue

            total_size, file_count = self._get_dir_stats(full_path)
            if file_count == 0:
                continue

            try:
                mtime = os.path.getmtime(full_path)
                last_modified = datetime.fromtimestamp(mtime, tz=timezone.utc)
            except (PermissionError, OSError):
                last_modified = None

            items.append(ResidualItem(
                id=uuid.uuid4().hex[:16],
                item_type=ItemType.FILE,
                path=full_path,
                name=entry,
                size=total_size,
                last_modified=last_modified,
                file_count=file_count,
                size_estimated=file_count >= 5000,
            ))
        return items

    def _get_dir_stats(self, directory: str) -> tuple[int, int]:
        total_size = 0
        file_count = 0
        try:
            for root, _dirs, files in os.walk(directory):
                _dirs[:] = [d for d in _dirs if not is_reparse(os.path.join(root, d))]
                for fname in files:
                    if file_count >= 5000:
                        return total_size, file_count
                    try:
                        total_size += os.path.getsize(os.path.join(root, fname))
                    except (PermissionError, OSError):
                        pass
                    file_count += 1
        except (PermissionError, OSError):
            pass
        return total_size, file_count

    @staticmethod
    async def _report_progress(
        callback: Callable[[ScanProgress], Awaitable[None]] | None, *,
        scan_id: str, percent: int, current_path: str, items_found: int, status: str,
    ) -> None:
        if callback is None:
            return
        try:
            await callback(ScanProgress(
                scan_id=scan_id, percent=percent, current_path=current_path,
                items_found=items_found, status=status,
            ))
        except Exception as exc:
            logger.debug("Ilerleme callback hatasi: %s", exc)
