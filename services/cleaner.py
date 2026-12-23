"""Temizleyici servisi - Kullanıcının seçtiği artık öğeleri siler."""

import asyncio
import ctypes
import logging
import os
import shutil
import stat

from models.schemas import CleanItemResult, CleanResult, ItemType, ResidualItem
from typing import Callable
from services.backup_manager import BackupManager
from services.protection import is_own_folder, is_system_registry_path
from services.windows_evidence import is_reparse, within, WindowsEvidence

logger = logging.getLogger(__name__)

try:
    import winreg
except ImportError:
    winreg = None


def _is_admin() -> bool:
    """Mevcut process yönetici haklarıyla mı çalışıyor?"""
    try:
        return ctypes.windll.shell32.IsUserAnAdmin() != 0
    except Exception:
        return False


def _force_remove_readonly(func, path, _exc_info):
    """shutil.rmtree onerror callback: readonly flag'i kaldırıp tekrar dene."""
    try:
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
        func(path)
    except Exception:
        pass


# Hive prefix → winreg hive eşlemesi
_HIVE_MAP: dict[str, int] = {}
if winreg is not None:
    _HIVE_MAP = {
        "HKCU": winreg.HKEY_CURRENT_USER,
        "HKEY_CURRENT_USER": winreg.HKEY_CURRENT_USER,
        "HKLM": winreg.HKEY_LOCAL_MACHINE,
        "HKEY_LOCAL_MACHINE": winreg.HKEY_LOCAL_MACHINE,
        "HKCR": winreg.HKEY_CLASSES_ROOT,
        "HKEY_CLASSES_ROOT": winreg.HKEY_CLASSES_ROOT,
    }


class Cleaner:
    """Seçili artık dosya ve kayıt defteri öğelerini silen temizleyici."""

    def __init__(self, backup_manager: BackupManager):
        self.backup_manager = backup_manager

    async def clean(
        self,
        items: list[ResidualItem],
        create_backup: bool = True,
        on_event: Callable[[str], None] | None = None,
    ) -> CleanResult:
        """Seçili öğeleri sil. Önce yedek oluştur (opsiyonel)."""
        def emit(message: str) -> None:
            logger.info(message)
            if on_event:
                on_event(message)

        backup_id: str | None = None

        # Re-check the installed inventory at deletion time; scan results may be stale.
        inventory = WindowsEvidence()
        await asyncio.to_thread(inventory.refresh)
        results: list[CleanItemResult] = []
        allowed: list[ResidualItem] = []
        for item in items:
            try:
                await asyncio.to_thread(self._check_allowed, item, inventory)
                allowed.append(item)
            except OSError as e:
                # One refused item must not block the rest of the selection.
                results.append(CleanItemResult(item_id=item.id, success=False, error=f"'{item.name}' atlandı — {e}"))
                emit(f"Atlandı: {item.name} — {e}")
        if items and not allowed:
            raise PermissionError("Hiçbir öğe silinmedi.\n" + "\n".join(r.error or "" for r in results))
        items = allowed

        if create_backup and items:
            emit("Yedek alınıyor (" + str(len(items)) + " öğe)…")
            try:
                # No overall time limit: large folders legitimately take minutes to copy.
                backup_id = await self.backup_manager.create_backup(items, on_event=emit)
                emit("Yedek hazır: " + str(backup_id))
            except Exception as e:
                raise RuntimeError("Yedek alınamadı; hiçbir öğe silinmedi: " + str(e)) from e

        space_freed = 0
        space_in_backup = 0
        backup_drive = os.path.splitdrive(os.path.abspath(self.backup_manager.BACKUP_DIR))[0].casefold() if backup_id else None
        total = len(items)

        for index, item in enumerate(items, start=1):
            emit(f"[{index}/{total}] Siliniyor: {item.name}")
            try:
                if item.item_type == ItemType.FILE:
                    freed = await asyncio.to_thread(self._delete_file, item.path)
                    space_freed += freed
                    if os.path.splitdrive(os.path.abspath(item.path))[0].casefold() == backup_drive:
                        space_in_backup += freed
                elif item.item_type == ItemType.REGISTRY:
                    await asyncio.to_thread(self._delete_registry_key, item.path)

                results.append(CleanItemResult(
                    item_id=item.id, success=True
                ))
                emit(f"[{index}/{total}] Silindi: {item.name}")
            except Exception as e:
                logger.warning("Silme hatası (%s): %s", item.path, e)
                results.append(CleanItemResult(
                    item_id=item.id, success=False, error=str(e)
                ))
                emit(f"[{index}/{total}] Silinemedi: {item.name} — {e}")

        total_cleaned = sum(1 for r in results if r.success)
        total_failed = sum(1 for r in results if not r.success)

        return CleanResult(
            results=results,
            backup_id=backup_id,
            total_cleaned=total_cleaned,
            total_failed=total_failed,
            space_freed=space_freed,
            space_in_backup=space_in_backup,
        )

    def _check_allowed(self, item: ResidualItem, inventory: WindowsEvidence) -> None:
        """Raise PermissionError when the item must not be cleaned."""
        if item.ownership_status in {"installed", "shared"} or inventory.installed_match(item.path, item.name):
            raise PermissionError("Yüklü veya paylaşılan uygulama öğesi temizlenemez")
        if item.item_type == ItemType.FILE:
            self._validate_target(item.path)
        elif is_system_registry_path(item.path):
            raise PermissionError("Sistem kayıt defteri dalı temizlenemez")

    @staticmethod
    def _validate_target(path):
        target = os.path.abspath(path)
        if within(target, os.environ.get("WINDIR", r"C:\Windows")) or is_own_folder(target):
            raise PermissionError("Sistem veya uygulamanın kendi dosyaları temizlenemez")
        roots = [os.path.abspath(os.sep)] + [os.environ.get(k, "") for k in ("USERPROFILE", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)")]
        # The root itself, or any folder that contains it.
        if any(p and within(os.path.abspath(p), target) for p in roots):
            raise PermissionError("Kök klasörler temizlenemez")
        parent = target
        while os.path.dirname(parent) != parent:
            if os.path.lexists(parent) and is_reparse(parent):
                raise PermissionError("Bağlantı/junction içeren yollar temizlenemez")
            parent = os.path.dirname(parent)
        if os.path.isdir(target):
            for root, dirs, files in os.walk(target, followlinks=False):
                link = next((n for n in dirs + files if is_reparse(os.path.join(root, n))), None)
                if link is not None:
                    raise PermissionError(f"Klasör bağlantı/junction içeriyor: {os.path.join(root, link)}")

    def _check_file_in_use(self, path: str) -> bool:
        """Dosya başka bir process tarafından kullanılıyor mu kontrol et."""
        if not os.path.exists(path):
            return False
        
        try:
            # Windows'ta dosyayı exclusive mode'da açmayı dene
            if os.path.isfile(path):
                with open(path, 'a'):
                    pass
            return False
        except (PermissionError, IOError):
            return True

    def _delete_file(self, path: str) -> int:
        """Dosya veya dizini sil, serbest bırakılan bayt sayısını döndür."""
        if not os.path.exists(path):
            raise FileNotFoundError(f"Dosya bulunamadı: {path}")

        name = os.path.basename(path)
        
        try:
            if os.path.isdir(path):
                size = self._get_dir_size(path)
                # Önce normal dene, hata olursa readonly flag kaldırarak tekrar dene
                shutil.rmtree(path, onerror=_force_remove_readonly)
                # rmtree onerror ile sessizce geçebilir, klasör hala varsa hata ver
                if os.path.exists(path):
                    raise PermissionError(f"Klasör tamamen silinemedi: {path}")
            else:
                size = os.path.getsize(path)
                try:
                    os.remove(path)
                except PermissionError:
                    os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
                    os.remove(path)
            return size
        except PermissionError:
            # Dosya kullanımda mı kontrol et
            if self._check_file_in_use(path):
                raise PermissionError(
                    f"'{name}' kullanımda — Dosyayı kullanan programı kapatıp tekrar deneyin"
                )
            # Admin hakları gerekiyor mu kontrol et
            elif not _is_admin():
                raise PermissionError(
                    f"'{name}' için yönetici hakları gerekiyor — Uygulamayı yönetici olarak çalıştırın"
                )
            else:
                # Diğer izin sorunları
                raise PermissionError(
                    f"'{name}' erişim engellendi — Dosya sistem tarafından korunuyor olabilir"
                )
        except OSError as e:
            error_msg = getattr(e, 'strerror', str(e))
            raise OSError(f"'{name}' silinemedi — {error_msg}")

    @staticmethod
    def _get_dir_size(path: str) -> int:
        """Dizinin toplam boyutunu hesapla."""
        total = 0
        for dirpath, _dirnames, filenames in os.walk(path):
            for fname in filenames:
                fp = os.path.join(dirpath, fname)
                try:
                    total += os.path.getsize(fp)
                except OSError:
                    pass
        return total

    def _delete_registry_key(self, path: str) -> None:
        """Kayıt defteri anahtarını winreg API ile sil (subprocess yerine)."""
        if winreg is None:
            raise RuntimeError("winreg modülü mevcut değil — yalnızca Windows'ta çalışır")

        hive, subkey = self._parse_registry_path(path)
        if hive is None:
            raise ValueError(f"Geçersiz kayıt defteri yolu: {path}")

        try:
            # Önce alt anahtarları recursive sil
            self._delete_registry_tree(hive, subkey)
        except PermissionError:
            key_name = subkey.split("\\")[-1] if "\\" in subkey else subkey
            if not _is_admin():
                raise PermissionError(
                    f"'{key_name}' için yönetici hakları gerekiyor — Uygulamayı yönetici olarak çalıştırın"
                )
            else:
                raise PermissionError(
                    f"'{key_name}' erişim engellendi — Bu kayıt defteri anahtarı sistem tarafından korunuyor"
                )
        except FileNotFoundError:
            # Zaten silinmiş, sorun yok
            pass
        except OSError as e:
            key_name = subkey.split("\\")[-1] if "\\" in subkey else subkey
            raise OSError(f"Registry silinemedi: '{key_name}' — {e.strerror}")

    @staticmethod
    def _parse_registry_path(path: str) -> tuple[int | None, str]:
        """'HKCU\\Software\\Foo' → (winreg.HKEY_CURRENT_USER, 'Software\\Foo')"""
        parts = path.split("\\", 1)
        if len(parts) < 2:
            return None, path
        hive_str = parts[0].upper()
        hive = _HIVE_MAP.get(hive_str)
        return hive, parts[1]

    @staticmethod
    def _delete_registry_tree(hive: int, subkey: str) -> None:
        """Kayıt defteri anahtarını ve tüm alt anahtarlarını recursive sil."""
        # Önce alt anahtarları sil
        try:
            with winreg.OpenKey(hive, subkey) as key:
                while True:
                    try:
                        child = winreg.EnumKey(key, 0)
                        child_path = f"{subkey}\\{child}"
                        Cleaner._delete_registry_tree(hive, child_path)
                    except OSError:
                        break
        except FileNotFoundError:
            return
        except PermissionError:
            raise

        # Şimdi anahtarın kendisini sil
        parent_key = "\\".join(subkey.split("\\")[:-1])
        key_name = subkey.split("\\")[-1]
        if parent_key:
            with winreg.OpenKey(hive, parent_key, 0, winreg.KEY_WRITE) as parent:
                winreg.DeleteKey(parent, key_name)
        else:
            winreg.DeleteKey(hive, key_name)
