"""Yedekleme yöneticisi servisi - Silme öncesi yedek oluşturur ve geri yükleme yapar."""

import asyncio
import json
import hashlib
import hmac
import tempfile
import ntpath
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
from services.protection import is_system_registry_path, is_own_folder
from services import backup_integrity as integrity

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
        integrity.refuse_reparse(self.BACKUP_DIR)
        os.makedirs(self.BACKUP_DIR, exist_ok=True)

    @staticmethod
    def _validate_file_path(path):
        if not isinstance(path, str) or not os.path.isabs(path) or "\x00" in path:
            raise PermissionError("Yedek özgün yolu mutlak olmalı")
        if os.name == "nt":
            drive, tail = ntpath.splitdrive(path)
            if not re.fullmatch(r"[a-zA-Z]:", drive) or not tail.startswith(("\\", "/")):
                raise PermissionError("Yedek yalnızca yerel sürücü yoluna geri yüklenebilir")
            if any(p in {".", ".."} or p.endswith((" ", ".")) or ":" in p
                   or re.fullmatch(r"(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?", p, re.I)
                   for p in re.split(r"[\\/]+", tail) if p):
                raise PermissionError("Geçersiz Windows dosya yolu")
        target = os.path.realpath(path)
        roots = [os.path.splitdrive(target)[0] + os.sep] + [
            os.environ.get(k, "") for k in ("USERPROFILE", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)")
        ]
        if os.name == "nt":
            windows = os.environ.get("WINDIR", r"C:\Windows")
            if within(target, windows) or within(windows, target):
                raise PermissionError("Sistem dosyaları geri yüklenemez")
        if is_own_folder(target) or any(root and within(root, target) for root in roots):
            raise PermissionError("Kök veya uygulamanın kendi dizini geri yüklenemez")
        integrity.refuse_reparse(path, tree=True)
        return target

    @staticmethod
    def _registry_file(entry, backup_path):
        file_id = hashlib.sha256(entry["id"].encode("utf-8")).hexdigest()
        return os.path.join(backup_path, "registry", file_id + ".reg")

    @staticmethod
    def _validate_registry_path(path):
        canonical = integrity.canonical_registry_path(path)
        if is_system_registry_path(canonical):
            raise PermissionError("Sistem kayıt defteri dalı geri yüklenemez")

    async def create_backup(
        self, items: list[ResidualItem], on_event: Callable[[str], None] | None = None
    ) -> str:
        """Öğelerin yedeğini oluştur, backup_id döndür. Tek hata bile yedeği geçersiz kılar."""
        await asyncio.to_thread(self._require_free_space, items)
        backup_id = f"backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}"
        key = await asyncio.to_thread(integrity.integrity_key, True)
        backup_path = self._backup_path(backup_id)
        os.makedirs(backup_path, exist_ok=False)

        manifest = {
            "backup_id": backup_id,
            "created_at": datetime.now().isoformat(),
            "integrity_version": 1,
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
                    source = self._validate_file_path(item.path)
                    expected = await asyncio.to_thread(integrity.payload_digest, source)
                    await asyncio.to_thread(self._backup_file, item, backup_path, on_event, label)
                    _, archive = self._archive_path(item.path, backup_path)
                    if expected != await asyncio.to_thread(integrity.payload_digest, archive):
                        raise PermissionError("Yedek kopyası özgün verilerle eşleşmedi")
                    entry["sha256"] = expected
                elif item.item_type == ItemType.REGISTRY:
                    self._validate_registry_path(item.path)
                    entry["sha256"] = await self._backup_registry(item, backup_path)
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

        if not failures:
            manifest["integrity"] = integrity.manifest_mac(manifest, key)
        manifest_path = os.path.join(backup_path, "manifest.json")
        integrity.refuse_reparse(backup_path, tree=True)
        with open(manifest_path, "x", encoding="utf-8") as f:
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

        try:
            integrity.refuse_reparse(manifest_path)
            with open(manifest_path, "r", encoding="utf-8") as f:
                manifest = json.load(f)
            if not any(e.get("backed_up") for e in manifest["items"]):
                return RestoreResult(backup_id=backup_id, restored_count=0, failed_count=0, errors=[])
            if manifest.get("integrity_version") != 1:
                raise PermissionError("Eski, imzasız yedek. Dosyaları Yedekler klasöründen elle kurtarabilirsiniz; .reg dosyalarını doğrulamadan çalıştırmayın.")
            key = await asyncio.to_thread(integrity.integrity_key)
            integrity.verify_manifest(manifest, backup_id, key)
        except (ValueError, OSError, TypeError, KeyError, AttributeError) as e:
            return RestoreResult(backup_id=backup_id, restored_count=0, failed_count=1,
                                 errors=[str(e)])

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
            try:
                entry_path = self._backup_path(entry_name)
            except (OSError, ValueError):
                continue
            if not os.path.isdir(entry_path):
                continue

            manifest_path = os.path.join(entry_path, "manifest.json")
            if not os.path.exists(manifest_path):
                continue

            try:
                integrity.refuse_reparse(manifest_path)
                with open(manifest_path, "r", encoding="utf-8") as f:
                    manifest = json.load(f)

                if manifest.get("aborted") or manifest.get("backup_id") != entry_name:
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
        integrity.refuse_reparse(backup_path, tree=True)
        _remove_path(backup_path)
        return True

    def _backup_path(self, backup_id: str) -> str:
        if not re.fullmatch(r"[\w-]+", backup_id):
            raise ValueError("Geçersiz yedek kimliği")
        integrity.refuse_reparse(self.BACKUP_DIR)
        root = os.path.realpath(self.BACKUP_DIR)
        candidate = os.path.join(root, backup_id)
        integrity.refuse_reparse(candidate)
        target = os.path.realpath(candidate)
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
        source = BackupManager._validate_file_path(path)
        rel_path = os.path.splitdrive(source)[1].lstrip("\\/")
        root = os.path.abspath(os.path.join(backup_path, "files"))
        dest = os.path.abspath(os.path.join(root, rel_path))
        if not rel_path or dest == root or not within(dest, root):
            raise ValueError(f"Geçersiz yedek yolu: {path}")
        integrity.refuse_reparse(dest)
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
            shutil.copytree(source, dest, copy_function=copy)
        else:
            copy(source, dest)

    async def _backup_registry(self, item: ResidualItem, backup_path: str) -> str:
        """Export to an administrator-only staging directory before authenticating bytes."""
        reg_dir = os.path.join(backup_path, "registry")
        os.makedirs(reg_dir, exist_ok=True)
        reg_file = self._registry_file({"id": item.id}, backup_path)
        state = integrity.state_dir(True)
        with tempfile.TemporaryDirectory(prefix="reg-export-", dir=state) as scratch:
            staged = os.path.join(scratch, "export.reg")
            process = await asyncio.create_subprocess_exec(
                integrity.reg_executable(), "export", item.path, staged, "/y",
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            )
            try:
                _stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=_REG_TIMEOUT)
            except asyncio.TimeoutError:
                process.kill()
                raise RuntimeError("Kayıt defteri aracı yanıt vermedi") from None
            if process.returncode:
                raise RuntimeError("Registry dışa aktarma hatası: " + stderr.decode("utf-8", errors="replace"))
            with open(staged, "rb") as f:
                data = f.read()
            integrity.validate_registry_payload(data, item.path, is_system_registry_path)
            integrity.refuse_reparse(reg_file)
            with open(reg_file, "xb") as f:
                f.write(data)
            return hashlib.sha256(data).hexdigest()

    def _restore_file(self, entry: dict, backup_path: str) -> str | None:
        """Yedeği özgün konumuna geri koy.

        Kopya önce yan bir ada yazılır; mevcut veri ancak kopya tamamlanınca değiştirilir.
        Mevcut verinin eski hali kaldırılamazsa uyarı metni döner.
        """
        original_path, src = self._archive_path(entry["path"], backup_path)
        if not os.path.exists(src):
            raise FileNotFoundError(f"Yedek dosya bulunamadı: {src}")
        expected = entry["sha256"]
        if not hmac.compare_digest(integrity.payload_digest(src), expected):
            raise PermissionError("Yedek verisi değiştirilmiş")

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
            if not hmac.compare_digest(integrity.payload_digest(staged), expected):
                raise PermissionError("Geri yükleme kopyası doğrulanamadı")
            self._validate_file_path(original_path)
            integrity.refuse_reparse(staged, tree=True)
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
        """Import only exact authenticated bytes from admin-only local staging."""
        self._validate_registry_path(entry["path"])
        reg_file = self._registry_file(entry, backup_path)
        integrity.refuse_reparse(reg_file)
        with open(reg_file, "rb") as f:
            data = f.read()
        if not hmac.compare_digest(hashlib.sha256(data).hexdigest(), entry["sha256"]):
            raise PermissionError("Kayıt defteri yedeği değiştirilmiş")
        integrity.validate_registry_payload(data, entry["path"], is_system_registry_path)
        with tempfile.TemporaryDirectory(prefix="reg-import-", dir=integrity.state_dir()) as scratch:
            staged = os.path.join(scratch, "import.reg")
            with open(staged, "xb") as f:
                f.write(data)
            process = await asyncio.create_subprocess_exec(
                integrity.reg_executable(), "import", staged,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            )
            try:
                _stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=_REG_TIMEOUT)
            except asyncio.TimeoutError:
                process.kill()
                raise RuntimeError("Kayıt defteri aracı yanıt vermedi") from None
            if process.returncode:
                raise RuntimeError("Registry içe aktarma hatası: " + stderr.decode("utf-8", errors="replace"))
