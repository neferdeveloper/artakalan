"""Kayıt defteri tarayıcı servisi - Windows kayıt defterinde artık girdileri tespit eder."""

import logging
import uuid
import asyncio
from typing import Callable, Awaitable

from models.schemas import ItemType, ResidualItem, ScanProgress

logger = logging.getLogger(__name__)

# winreg yalnızca Windows'ta mevcut; test ortamları için graceful fallback
try:
    import winreg  # type: ignore[import-not-found]
except ImportError:
    winreg = None  # type: ignore[assignment]

# Kısa ön ekler için hive → prefix eşlemesi (winreg mevcut olduğunda doldurulur)
_HIVE_PREFIX: dict = {}


def _init_hive_prefix() -> None:
    """winreg mevcutsa hive prefix haritasını oluşturur."""
    global _HIVE_PREFIX
    if winreg is not None:
        _HIVE_PREFIX = {
            winreg.HKEY_CURRENT_USER: "HKCU",
            winreg.HKEY_LOCAL_MACHINE: "HKLM",
            winreg.HKEY_CLASSES_ROOT: "HKCR",
        }


_init_hive_prefix()


# HKEY_CLASSES_ROOT altında taranacak belirli alt anahtar desenleri.
# Dosya uzantıları (.) ve sistem girdileri (CLSID, Interface vb.) atlanır.
_HKCR_SKIP_PREFIXES = (".", "CLSID", "Interface", "TypeLib", "Wow6432Node", "AppID")


class RegistryScanner:
    """Windows kayıt defterinde artık girdileri tespit eder.

    HKEY_CURRENT_USER\\Software, HKEY_LOCAL_MACHINE\\SOFTWARE ve
    HKEY_CLASSES_ROOT altındaki anahtarları tarar, yüklü uygulamalar
    listesiyle çapraz kontrol yaparak artık (orphaned) girdileri belirler.
    """

    SCAN_KEYS: list[tuple] = []

    # Uninstall kayıt defteri yolları
    _UNINSTALL_KEYS: list[tuple] = []

    def __init__(self) -> None:
        if winreg is not None:
            self.SCAN_KEYS = [
                (winreg.HKEY_CURRENT_USER, r"Software"),
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE"),
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node"),
            ]
            self._UNINSTALL_KEYS = [
                (
                    winreg.HKEY_LOCAL_MACHINE,
                    r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
                ),
                (
                    winreg.HKEY_CURRENT_USER,
                    r"Software\Microsoft\Windows\CurrentVersion\Uninstall",
                ),
            ]

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def scan(
        self,
        progress_callback: Callable[[ScanProgress], Awaitable[None]] | None = None,
        scan_id: str | None = None,
    ) -> list[ResidualItem]:
        """Kayıt defteri anahtarlarını tarar, artık girdileri döndürür.

        Args:
            progress_callback: İlerleme güncellemesi almak için opsiyonel callback.
            scan_id: Tarama kimliği. Verilmezse otomatik üretilir.

        Returns:
            Tespit edilen artık kayıt defteri girdilerinin listesi.
        """
        scan_id = scan_id or uuid.uuid4().hex[:12]
        installed_apps = self._get_installed_apps()
        logger.info(
            "Kayıt defteri taraması başlatıldı (scan_id=%s). %d yüklü uygulama tespit edildi.",
            scan_id,
            len(installed_apps),
        )

        items: list[ResidualItem] = []
        total_keys = len(self.SCAN_KEYS)
        max_registry_items = 500

        for idx, (hive, subkey) in enumerate(self.SCAN_KEYS):
            if len(items) >= max_registry_items:
                break
            hive_prefix = _HIVE_PREFIX.get(hive, "UNKNOWN")
            display_path = f"{hive_prefix}\\{subkey}" if subkey else hive_prefix

            await self._report_progress(
                progress_callback,
                scan_id=scan_id,
                percent=int((idx / max(total_keys, 1)) * 90),
                current_path=display_path,
                items_found=len(items),
                status="scanning",
            )

            found = await asyncio.to_thread(self._scan_hive, hive, subkey, installed_apps)
            items.extend(found)

        # Tarama tamamlandı
        await self._report_progress(
            progress_callback,
            scan_id=scan_id,
            percent=100,
            current_path="",
            items_found=len(items),
            status="completed",
        )

        logger.info(
            "Kayıt defteri taraması tamamlandı (scan_id=%s). %d artık girdi bulundu.",
            scan_id,
            len(items),
        )
        return items

    # ------------------------------------------------------------------
    # Installed apps detection
    # ------------------------------------------------------------------

    def _get_installed_apps(self) -> list[str]:
        """Uninstall kayıt defterinden yüklü uygulama adları ve publisher'ları döndürür."""
        if winreg is None:
            logger.debug("winreg mevcut değil — yüklü uygulama listesi boş.")
            return []

        apps: list[str] = []
        for hive, subkey in self._UNINSTALL_KEYS:
            try:
                with winreg.OpenKey(hive, subkey) as key:
                    count = winreg.QueryInfoKey(key)[0]
                    for i in range(count):
                        try:
                            subkey_name = winreg.EnumKey(key, i)
                            with winreg.OpenKey(key, subkey_name) as app_key:
                                for val_name in ("DisplayName", "Publisher"):
                                    try:
                                        val, _ = winreg.QueryValueEx(app_key, val_name)
                                        if val and isinstance(val, str):
                                            apps.append(val.strip())
                                    except FileNotFoundError:
                                        pass
                        except OSError:
                            continue
            except OSError as exc:
                logger.debug("Kayıt defteri okunamadı (%s): %s", subkey, exc)

        return list(set(apps))

    # ------------------------------------------------------------------
    # Orphan detection
    # ------------------------------------------------------------------

    def _is_orphaned(self, key_name: str, installed_apps: list[str]) -> bool:
        """Bir kayıt defteri anahtarının yüklü bir uygulamaya ait olup olmadığını kontrol eder.

        Case-insensitive fuzzy karşılaştırma yapar:
        - Anahtar adı bir uygulama adında geçiyorsa → ait (orphaned değil)
        - Uygulama adı anahtar adında geçiyorsa → ait (orphaned değil)

        Args:
            key_name: Kontrol edilecek kayıt defteri anahtar adı.
            installed_apps: Yüklü uygulama adları listesi.

        Returns:
            True ise anahtar artık (orphaned), False ise bir uygulamaya ait.
        """
        key_lower = key_name.lower()

        for app in installed_apps:
            app_lower = app.lower()
            if key_lower in app_lower or app_lower in key_lower:
                return False
            # Uygulama adının anlamlı kelimelerini kontrol et
            app_words = [w for w in app_lower.split() if len(w) > 2]
            for word in app_words:
                if word in key_lower:
                    return False

        return True

    # ------------------------------------------------------------------
    # Hive scanning
    # ------------------------------------------------------------------

    def _scan_hive(
        self, hive: int, subkey: str, installed_apps: list[str],
        max_items: int = 300,
    ) -> list[ResidualItem]:
        """Bir kayıt defteri hive'ının üst düzey alt anahtarlarını tarar."""
        if winreg is None:
            return []

        items: list[ResidualItem] = []
        hive_prefix = _HIVE_PREFIX.get(hive, "UNKNOWN")
        is_hkcr = hive == winreg.HKEY_CLASSES_ROOT

        try:
            with winreg.OpenKey(hive, subkey) as key:
                count = winreg.QueryInfoKey(key)[0]
                for i in range(count):
                    try:
                        child_name = winreg.EnumKey(key, i)
                    except OSError as exc:
                        logger.debug("Alt anahtar numaralandırılamadı (index=%d): %s", i, exc)
                        continue

                    # HKCR filtreleme: dosya uzantıları ve sistem girdilerini atla
                    if child_name.casefold() in {"microsoft", "classes", "policies", "wow6432node", "registeredapplications", "clients", "oem", "intel", "nvidia corporation", "amd"}:
                        continue
                    if is_hkcr and self._should_skip_hkcr_key(child_name):
                        continue

                    if not self._is_orphaned(child_name, installed_apps):
                        continue

                    if len(items) >= max_items:
                        break

                    # Tam kayıt defteri yolunu oluştur
                    if subkey:
                        full_path = f"{hive_prefix}\\{subkey}\\{child_name}"
                    else:
                        full_path = f"{hive_prefix}\\{child_name}"

                    # Anahtar değer bilgisini oku
                    value_info = self._read_key_value_info(hive, subkey, child_name)

                    items.append(
                        ResidualItem(
                            id=uuid.uuid4().hex[:16],
                            item_type=ItemType.REGISTRY,
                            path=full_path,
                            name=child_name,
                            size=value_info.get("size"),
                        )
                    )

        except PermissionError as exc:
            logger.warning("Kayıt defteri erişim reddedildi: %s\\%s — %s", hive_prefix, subkey, exc)
        except OSError as exc:
            logger.warning("Kayıt defteri okunamadı: %s\\%s — %s", hive_prefix, subkey, exc)

        return items

    @staticmethod
    def _should_skip_hkcr_key(key_name: str) -> bool:
        """HKEY_CLASSES_ROOT altında atlanması gereken anahtarları belirler.

        Dosya uzantıları (. ile başlayan) ve bilinen sistem girdilerini atlar.
        """
        if key_name.startswith("."):
            return True
        for prefix in _HKCR_SKIP_PREFIXES:
            if key_name == prefix or key_name.startswith(prefix + "\\"):
                return True
        return False

    def _read_key_value_info(
        self, hive: int, parent_subkey: str, child_name: str
    ) -> dict:
        """Bir kayıt defteri anahtarının değer bilgisini okur.

        Returns:
            Anahtar hakkında bilgi içeren dict. Hata durumunda boş dict.
        """
        if winreg is None:
            return {}

        info: dict = {}
        try:
            if parent_subkey:
                full_subkey = f"{parent_subkey}\\{child_name}"
            else:
                full_subkey = child_name

            with winreg.OpenKey(hive, full_subkey) as key:
                num_values = winreg.QueryInfoKey(key)[1]
                info["num_values"] = num_values
                # Toplam değer boyutunu tahmin et
                total_size = 0
                for j in range(num_values):
                    try:
                        _name, data, _dtype = winreg.EnumValue(key, j)
                        if isinstance(data, (str, bytes)):
                            total_size += len(data)
                        elif isinstance(data, int):
                            total_size += 4
                    except OSError:
                        continue
                info["size"] = total_size if total_size > 0 else None
        except (PermissionError, OSError) as exc:
            logger.debug("Anahtar değer bilgisi okunamadı (%s): %s", child_name, exc)

        return info

    # ------------------------------------------------------------------
    # Progress reporting
    # ------------------------------------------------------------------

    @staticmethod
    async def _report_progress(
        callback: Callable[[ScanProgress], Awaitable[None]] | None,
        *,
        scan_id: str,
        percent: int,
        current_path: str,
        items_found: int,
        status: str,
    ) -> None:
        """İlerleme callback'ini güvenli şekilde çağırır."""
        if callback is None:
            return
        progress = ScanProgress(
            scan_id=scan_id,
            percent=percent,
            current_path=current_path,
            items_found=items_found,
            status=status,
        )
        try:
            await callback(progress)
        except Exception as exc:
            logger.debug("İlerleme callback hatası: %s", exc)
