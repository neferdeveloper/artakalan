"""JSON-lines worker for the C# desktop. Uses pipes; no listening socket."""
import asyncio
import ctypes
import json
import logging
import os
import sys

from models.schemas import ResidualItem
from services.paths import DATA_DIR
from services.backup_manager import BackupManager
from services.cleaner import Cleaner
from services.scan_engine import run_scan
from services.online_identifier import OnlineIdentifier, apply_research
from services.risk_assessor import RiskAssessor


def emit(kind, payload):
    if hasattr(payload, "model_dump"):
        payload = payload.model_dump(mode="json")
    print(json.dumps({"type": kind, "data": payload}, ensure_ascii=False), flush=True)


def forget_cleaned(cleaned_ids, requested_paths):
    """Keep the rest of the saved scan. Its timestamp still means "when the scan ran"."""
    saved = DATA_DIR / "last_scan.json"
    if not cleaned_ids or not saved.exists():
        return
    try:
        stamp = saved.stat()
        scan = json.loads(saved.read_text(encoding="utf-8"))
        scan["items"] = [i for i in scan["items"] if not (i["id"] in cleaned_ids and i["path"] in requested_paths)]
        kinds = [i.get("item_type") for i in scan["items"]]
        scan.update(total_files=kinds.count("file"), total_registry=kinds.count("registry"),
            total_size=sum(i.get("size") or 0 for i in scan["items"]))
        temporary = saved.with_suffix(".tmp")
        temporary.write_text(json.dumps(scan, ensure_ascii=False, indent=2), encoding="utf-8")
        os.utime(temporary, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        temporary.replace(saved)
    except (OSError, ValueError, KeyError, TypeError):
        # A list that still shows deleted entries is worse than no list.
        logging.exception("Saved scan could not be updated")
        saved.unlink(missing_ok=True)


async def execute(request):
    backups = BackupManager(str(DATA_DIR / "backups"))
    command = request.get("command")
    if command == "status":
        try:
            admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
        except (AttributeError, OSError):
            admin = False
        return {"admin": admin, "data_dir": str(DATA_DIR), "version": "3.0"}
    if command == "scan":
        async def progress(value):
            emit("progress", value)
        result = await run_scan(progress, online_enabled=bool(request.get("online_enabled", True)))
        destination = DATA_DIR / "last_scan.json"
        temporary = destination.with_suffix(".tmp")
        temporary.write_text(result.model_dump_json(indent=2), encoding="utf-8")
        temporary.replace(destination)
        return result
    if command == "lookup":
        item = ResidualItem.model_validate(request["item"])
        async with OnlineIdentifier(max_queries=1, time_budget=15) as online:
            research = await online.research(item, force=True)
        apply_research(item, research)
        assessment = RiskAssessor().assess(item)
        # Internet research can raise concern, never reduce an existing deletion risk.
        if assessment.score >= item.risk_score:
            item.risk_level, item.risk_score, item.risk_reasons = assessment.level, assessment.score, assessment.reasons
        return item
    if command == "backups":
        return [b.model_dump(mode="json") for b in backups.list_backups()]
    if command == "clean":
        items = [ResidualItem.model_validate(i) for i in request.get("items", [])]
        if not items:
            raise ValueError("Temizlenecek öğe seçilmedi")
        # The native UI always requests a backup. Failure prevents deletion.
        result = await Cleaner(backups).clean(items, create_backup=True,
            on_event=lambda message: emit("event", message))
        forget_cleaned({r.item_id for r in result.results if r.success}, {i.path for i in items})
        return result
    if command == "restore":
        return await backups.restore_backup(request["backup_id"])
    if command == "delete_backup":
        if not backups.delete_backup(request["backup_id"]):
            raise ValueError("Yedek bulunamadı")
        return {"backup_id": request["backup_id"]}
    raise ValueError("Bilinmeyen işlem")


def main():
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    (DATA_DIR / "logs").mkdir(exist_ok=True)
    logging.basicConfig(filename=str(DATA_DIR / "logs/engine.log"), encoding="utf-8", level=logging.INFO)
    try:
        request = json.loads(sys.stdin.readline())
        emit("result", asyncio.run(execute(request)))
    except Exception as exc:
        logging.exception("Worker operation failed")
        emit("error", str(exc))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
