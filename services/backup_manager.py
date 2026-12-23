"""Yedekleme yöneticisi servisi - Silme öncesi yedek oluşturur ve geri yükleme yapar."""

import asyncio
import json
import logging
import os
import shutil
import stat
import subprocess
import time
import uuid
import re
from datetime import datetime
from typing import Callable

from models.schemas import BackupInfo, ItemType, ResidualItem, RestoreResult
from services.windows_evidence import is_reparse, within

logger = logging.getLogger(__name__)

_REG_TIMEOUT = 60  # seconds, per registry key


def _format_size(size: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}".replace(".", ",")
        size /= 1024
    return ""


def _path_size(path: str) -> int:
    if not os.path.isdir(path):
        return os.path.getsize(path) if os.path.exists(path) else 0
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                pass
    return total


def _retry_writable(func, path, _exc_info):
    """rmtree callback: read-only files (for example git objects) need one more try."""
    os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
    func(path)


def _remove_path(path: str) -> None:
    """Remove a file or folder; a link is removed without touching its target."""
    if not os.path.lexists(path):
        return
    if os.path.isdir(path):
        if is_reparse(path):
            os.rmdir(path)
        else:
            shutil.rmtree(path, onerror=_retry_writable)
    else:
        if not is_reparse(path):
            os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
        os.remove(path)


class BackupManager:
    """Dosya ve kayıt defteri öğeleri için yedekleme ve geri yükleme yöneticisi."""

    BACKUP_DIR = "backups"

    def __init__(self, backup_dir: str = "backups"):
        self.BACKUP_DIR = backup_dir
        os.makedirs(self.BACKUP_DIR, exist_ok=True)

    async def create_backup(
        self, items: list[ResidualItem], on_event: Callable[[str], None] | None = None
    ) -> str:
        """Öğelerin yedeğini oluştur, backup_id döndür. Tek hata bile yedeği geçersiz kılar."""
        await asyncio.to_thread(self._require_free_space, items)
        backup_id = f"backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}"
        backup_path = os.path.join(self.BACKUP_DIR, backup_id)
        os.makedirs(backup_path, exist_ok=True)

        manifest = {
            "backup_id": backup_id,
            "created_at": datetime.now().isoformat(),
            "items": [],
        }

        for index, item in enumerate(items, start=1):
            entry = {
                "id": item.id,
                "item_type": item.item_type.value,
                "path": item.path,
                "name": item.name,
                "size": item.size,
            }

            try:
                if item.item_type == ItemType.FILE:
                    label = f"[{index}/{len(items)}] Yedekleniyor: {item.name}"
                    await asyncio.to_thread(self._backup_file, item, backup_path, on_event, label)
                elif item.item_type == ItemType.REGISTRY:
                    await self._backup_registry(item, backup_path)
                entry["backed_up"] = True
            except Exception as e:
                logger.warning("Yedekleme hatası (%s): %s", item.path, e)
                entry["backed_up"] = False
                entry["error"] = str(e)

            manifest["items"].append(entry)

        failures = [e for e in manifest["items"] if not e.get("backed_up")]
        if failures:
            # Nothing will be deleted, so the partial copy is useless. Keep only the record.
            manifest["aborted"] = True
            for entry in manifest["items"]:
                if entry["backed_up"]:
                    entry.update(backed_up=False, error="Başka bir öğe yedeklenemediği için iptal edildi")
            for folder in ("files", "registry"):
                try:
                    await asyncio.to_thread(_remove_path, os.path.join(backup_path, folder))
                except OSError as e:
                    logger.warning("Yarım yedek kaldırılamadı (%s): %s", backup_path, e)

        manifest_path = os.path.join(backup_path, "manifest.json")
        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(manifest, f, ensure_ascii=False, indent=2)

        if failures:
            details = "\n".join(f"'{e['name']}' — {str(e['error'])[:300]}" for e in failures[:5])
            raise RuntimeError(f"{len(failures)} öğe yedeklenemedi; silme durduruldu.\n{details}\nAyrıntılar: {manifest_path}")
        return backup_id

    async def restore_backup(self, backup_id: str) -> RestoreResult:
        """Yedeği geri yükle: dosyaları kopyala, registry girdilerini içe aktar."""
        backup_path = self._backup_path(backup_id)
        manifest_path = os.path.join(backup_path, "manifest.json")

        if not os.path.exists(manifest_path):
            return RestoreResult(
                backup_id=backup_id,
                restored_count=0,
                failed_count=0,
                errors=[f"Yedek bulunamadı: {backup_id}"],
            )

        with open(manifest_path, "r", encoding="utf-8") as f:
            manifest = json.load(f)

        restored_count = 0
        failed_count = 0
        errors: list[str] = []

        for entry in manifest["items"]:
            if not entry.get("backed_up", False):
                continue

            try:
                if entry["item_type"] == ItemType.FILE.value:
                    warning = await asyncio.to_thread(self._restore_file, entry, backup_path)
                    if warning:
                        errors.append(warning)
                elif entry["item_type"] == ItemType.REGISTRY.value:
                    await self._restore_registry(entry, backup_path)
                restored_count += 1
            except Exception as e:
                failed_count += 1
                errors.append(f"{entry['path']}: {e}")
                logger.warning("Geri yükleme hatası (%s): %s", entry["path"], e)

        return RestoreResult(
            backup_id=backup_id,
            restored_count=restored_count,
            failed_count=failed_count,
            errors=errors,
        )

    def list_backups(self) -> list[BackupInfo]:
        """Mevcut yedeklerin listesini döndür."""
        backups: list[BackupInfo] = []

        if not os.path.exists(self.BACKUP_DIR):
            return backups

        for entry_name in os.listdir(self.BACKUP_DIR):
            entry_path = os.path.join(self.BACKUP_DIR, entry_name)
            if not os.path.isdir(entry_path):
                continue

            manifest_path = os.path.join(entry_path, "manifest.json")
            if not os.path.exists(manifest_path):
                continue

            try:
                with open(manifest_path, "r", encoding="utf-8") as f:
                    manifest = json.load(f)

                if manifest.get("aborted"):
                    continue
                items = manifest.get("items", [])
                total_size = sum(
                    item.get("size", 0) or 0 for item in items
                )
                items_summary = [
                    f"{item['name']} ({item['item_type']})"
                    for item in items[:10]  # İlk 10 öğeyi özetle
                ]
                if len(items) > 10:
                    items_summary.append(f"... ve {len(items) - 10} öğe daha")

                backups.append(
                    BackupInfo(
                        backup_id=manifest["backup_id"],
                        created_at=datetime.fromisoformat(manifest["created_at"]),
                        item_count=len(items),
                        total_size=total_size,
                        items_summary=items_summary,
                    )
                )
            except Exception as e:
                logger.warning("Yedek bilgisi okunamadı (%s): %s", entry_name, e)

        backups.sort(key=lambda b: b.created_at, reverse=True)
        return backups

    def delete_backup(self, backup_id: str) -> bool:
        backup_path = self._backup_path(backup_id)
        if not os.path.isdir(backup_path):
            return False
        _remove_path(backup_path)
        return True

    def _backup_path(self, backup_id: str) -> str:
        if not re.fullmatch(r"[\w-]+", backup_id):
            raise ValueError("Geçersiz yedek kimliği")
        root = os.path.realpath(self.BACKUP_DIR)
        target = os.path.realpath(os.path.join(root, backup_id))
        if os.path.commonpath([root, target]) != root or target == root:
            raise ValueError("Yedek yolu arşiv dışında")
        return target

    # --- Private helper methods ---

    def _require_free_space(self, items: list[ResidualItem]) -> None:
        """Yedek diske sığmayacaksa kopyalamaya hiç başlama."""
        needed = sum(_path_size(i.path) for i in items if i.item_type == ItemType.FILE)
        free = shutil.disk_usage(self.BACKUP_DIR).free
        if needed > free:
            raise RuntimeError(f"Yedek için {_format_size(needed)} gerekli, diskte {_format_size(free)} boş")

    @staticmethod
    def _archive_path(path: str, backup_path: str) -> tuple[str, str]:
        """(normalleştirilmiş kaynak, arşivdeki karşılığı). Karşılık arşivin dışına çıkamaz."""
        source = os.path.normpath(path)
        rel_path = os.path.splitdrive(source)[1].lstrip("\\/")
        root = os.path.abspath(os.path.join(backup_path, "files"))
        dest = os.path.abspath(os.path.join(root, rel_path))
        if not rel_path or dest == root or not within(dest, root):
            raise ValueError(f"Geçersiz yedek yolu: {path}")
        return source, dest

    def _backup_file(
        self, item: ResidualItem, backup_path: str,
        on_event: Callable[[str], None] | None = None, label: str = "",
    ) -> None:
        """Dosya veya klasoru yedek dizinine kopyala."""
        source, dest = self._archive_path(item.path, backup_path)
        if not os.path.exists(source):
            raise FileNotFoundError(f"Dosya bulunamadi: {source}")
        if within(os.path.abspath(backup_path), os.path.abspath(source)):
            raise ValueError("Yedek klasörünü içeren bir klasör yedeklenemez")
        if os.path.exists(dest):
            raise FileExistsError("Bu konum aynı yedekte zaten var; iç içe öğeleri ayrı ayrı temizleyin")

        copied, last_report = 0, time.monotonic()

        def copy(src, dst, **kwargs):
            nonlocal copied, last_report
            shutil.copy2(src, dst, **kwargs)
            copied += os.path.getsize(dst)
            if on_event and time.monotonic() - last_report >= 1:
                last_report = time.monotonic()
                on_event(f"{label} · {_format_size(copied)}")
            return dst

        if on_event:
            on_event(label)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if os.path.isdir(source):
            shutil.copytree(source, dest, ignore_dangling_symlinks=True, copy_function=copy)
        else:
            copy(source, dest)

    async def _backup_registry(self, item: ResidualItem, backup_path: str) -> None:
        """Kayıt defteri anahtarını .reg dosyasına dışa aktar."""
        reg_dir = os.path.join(backup_path, "registry")
        os.makedirs(reg_dir, exist_ok=True)

        # Güvenli dosya adı oluştur
        safe_name = item.id.replace("/", "_").replace("\\", "_")
        reg_file = os.path.join(reg_dir, f"{safe_name}.reg")

        process = await asyncio.create_subprocess_exec(
            "reg", "export", item.path, reg_file, "/y",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            _stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=_REG_TIMEOUT)
        except asyncio.TimeoutError:
            process.kill()
            raise RuntimeError("Kayıt defteri aracı yanıt vermedi") from None

        if process.returncode != 0:
            error_msg = stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(
                f"Registry dışa aktarma hatası: {error_msg}"
            )

    def _restore_file(self, entry: dict, backup_path: str) -> str | None:
        """Yedeği özgün konumuna geri koy.

        Kopya önce yan bir ada yazılır; mevcut veri ancak kopya tamamlanınca değiştirilir.
        Mevcut verinin eski hali kaldırılamazsa uyarı metni döner.
        """
        original_path, src = self._archive_path(entry["path"], backup_path)
        if not os.path.exists(src):
            raise FileNotFoundError(f"Yedek dosya bulunamadı: {src}")

        os.makedirs(os.path.dirname(original_path) or ".", exist_ok=True)
        token = uuid.uuid4().hex[:8]
        staged = f"{original_path}.artakalan-yeni-{token}"
        previous = f"{original_path}.artakalan-eski-{token}"
        moved = False
        try:
            if os.path.isdir(src):
                shutil.copytree(src, staged)
            else:
                shutil.copy2(src, staged)
            if os.path.lexists(original_path):
                os.rename(original_path, previous)
                moved = True
            os.rename(staged, original_path)
        except Exception:
            if moved:
                os.rename(previous, original_path)
            try:
                _remove_path(staged)
            except OSError as e:
                logger.warning("Geçici kopya kaldırılamadı (%s): %s", staged, e)
            raise
        if moved:
            try:
                _remove_path(previous)
            except OSError as e:
                logger.warning("Eski içerik kaldırılamadı (%s): %s", previous, e)
                return f"{original_path}: geri yüklendi, ancak önceki içerik kaldırılamadı: {previous}"
        return None

    async def _restore_registry(self, entry: dict, backup_path: str) -> None:
        """Yedeklenmiş .reg dosyasını kayıt defterine geri yükle."""
        safe_name = entry["id"].replace("/", "_").replace("\\", "_")
        reg_file = os.path.join(backup_path, "registry", f"{safe_name}.reg")

        if not os.path.exists(reg_file):
            raise FileNotFoundError(f"Yedek reg dosyası bulunamadı: {reg_file}")

        process = await asyncio.create_subprocess_exec(
            "reg", "import", reg_file,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            _stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=_REG_TIMEOUT)
        except asyncio.TimeoutError:
            process.kill()
            raise RuntimeError("Kayıt defteri aracı yanıt vermedi") from None

        if process.returncode != 0:
            error_msg = stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(
                f"Registry içe aktarma hatası: {error_msg}"
            )
