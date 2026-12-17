"""Yedekleme yöneticisi servisi - Silme öncesi yedek oluşturur ve geri yükleme yapar."""

import asyncio
import json
import logging
import os
import shutil
import subprocess
import uuid
import re
from datetime import datetime

from models.schemas import BackupInfo, ItemType, ResidualItem, RestoreResult

logger = logging.getLogger(__name__)


class BackupManager:
    """Dosya ve kayıt defteri öğeleri için yedekleme ve geri yükleme yöneticisi."""

    BACKUP_DIR = "backups"

    def __init__(self, backup_dir: str = "backups"):
        self.BACKUP_DIR = backup_dir
        os.makedirs(self.BACKUP_DIR, exist_ok=True)

    async def create_backup(self, items: list[ResidualItem]) -> str:
        """Öğelerin yedeğini oluştur, backup_id döndür."""
        backup_id = f"backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}"
        backup_path = os.path.join(self.BACKUP_DIR, backup_id)
        os.makedirs(backup_path, exist_ok=True)

        manifest = {
            "backup_id": backup_id,
            "created_at": datetime.now().isoformat(),
            "items": [],
        }

        for item in items:
            entry = {
                "id": item.id,
                "item_type": item.item_type.value,
                "path": item.path,
                "name": item.name,
                "size": item.size,
            }

            try:
                if item.item_type == ItemType.FILE:
                    await asyncio.to_thread(self._backup_file, item, backup_path)
                elif item.item_type == ItemType.REGISTRY:
                    await self._backup_registry(item, backup_path)
                entry["backed_up"] = True
            except Exception as e:
                logger.warning("Yedekleme hatası (%s): %s", item.path, e)
                entry["backed_up"] = False
                entry["error"] = str(e)

            manifest["items"].append(entry)

        manifest_path = os.path.join(backup_path, "manifest.json")
        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(manifest, f, ensure_ascii=False, indent=2)

        failures = [e for e in manifest["items"] if not e.get("backed_up")]
        if failures:
            raise RuntimeError(f"{len(failures)} öğe yedeklenemedi; silme durduruldu. Ayrıntılar: {manifest_path}")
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
                    self._restore_file(entry, backup_path)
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
        shutil.rmtree(backup_path)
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

    def _backup_file(self, item: ResidualItem, backup_path: str) -> None:
        """Dosya veya klasoru yedek dizinine kopyala."""
        if not os.path.exists(item.path):
            raise FileNotFoundError(f"Dosya bulunamadi: {item.path}")

        rel_path = os.path.splitdrive(item.path)[1].lstrip(os.sep)
        dest = os.path.join(backup_path, "files", rel_path)

        if os.path.isdir(item.path):
            parent = os.path.dirname(dest)
            if parent:
                os.makedirs(parent, exist_ok=True)
            if os.path.exists(dest):
                shutil.rmtree(dest)
            shutil.copytree(item.path, dest, ignore_dangling_symlinks=True)
        else:
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copy2(item.path, dest)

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
        stdout, stderr = await process.communicate()

        if process.returncode != 0:
            error_msg = stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(
                f"Registry dışa aktarma hatası: {error_msg}"
            )

    def _restore_file(self, entry: dict, backup_path: str) -> None:
        """Yedeklenmiş dosya veya klasörü orijinal konumuna geri kopyala."""
        original_path = entry["path"]
        rel_path = os.path.splitdrive(original_path)[1].lstrip(os.sep)
        src = os.path.join(backup_path, "files", rel_path)

        if not os.path.exists(src):
            raise FileNotFoundError(f"Yedek dosya bulunamadı: {src}")

        dest_dir = os.path.dirname(original_path)
        if dest_dir:
            os.makedirs(dest_dir, exist_ok=True)

        if os.path.isdir(src):
            if os.path.exists(original_path):
                if os.path.isdir(original_path):
                    shutil.rmtree(original_path)
                else:
                    os.remove(original_path)
            shutil.copytree(src, original_path)
        else:
            shutil.copy2(src, original_path)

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
        stdout, stderr = await process.communicate()

        if process.returncode != 0:
            error_msg = stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(
                f"Registry içe aktarma hatası: {error_msg}"
            )
