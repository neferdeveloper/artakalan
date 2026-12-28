"""Pipe protocol tests use isolated data directories, never the real archive."""
import json
import os
from pathlib import Path
import subprocess
import sys



def invoke(tmp_path, request):
    # Invoke the actual JSON-lines entry point with an isolated signing-key
    # provider instead of requiring administration or creating a live key.
    bootstrap = ("from services import backup_integrity as i; "
                 "i.integrity_key = lambda create=False: b'a'*32; "
                 "from desktop_worker import main; raise SystemExit(main())")
    process = subprocess.run([sys.executable, "-c", bootstrap],
        cwd=str(Path(__file__).resolve().parents[1]),
        input=json.dumps(request, ensure_ascii=False) + "\n", text=True, encoding="utf-8",
        env={**os.environ, "ARTAKALAN_DATA_DIR": str(tmp_path), "PYTHONIOENCODING": "utf-8"}, capture_output=True, timeout=20)
    return process, [json.loads(line) for line in process.stdout.splitlines() if line.strip()]


def test_status_pipe_and_data_directory(tmp_path):
    process, messages = invoke(tmp_path / "Türkçe Çalışma", {"command": "status"})
    assert process.returncode == 0
    assert messages[-1]["type"] == "result"
    assert "Türkçe Çalışma" in messages[-1]["data"]["data_dir"]
    assert messages[-1]["data"]["version"] == "3.0"


def test_list_isolated_backups(tmp_path):
    process, messages = invoke(tmp_path, {"command": "backups"})
    assert process.returncode == 0
    assert messages == [{"type": "result", "data": []}]


def test_unknown_operation_reports_error(tmp_path):
    process, messages = invoke(tmp_path, {"command": "unknown"})
    assert process.returncode == 1
    assert messages[-1]["type"] == "error"


def test_empty_cleanup_cannot_start(tmp_path):
    process, messages = invoke(tmp_path, {"command": "clean", "items": []})
    assert process.returncode == 1
    assert messages[-1]["type"] == "error"
    assert "seçilmedi" in messages[-1]["data"]


def test_restore_rejects_archive_escape(tmp_path):
    process, messages = invoke(tmp_path, {"command": "restore", "backup_id": "../outside"})
    assert process.returncode == 1
    assert messages[-1]["type"] == "error"


def test_lookup_skips_private_path_without_network(tmp_path):
    process, messages = invoke(tmp_path, {"command": "lookup", "item": {
        "id": "test", "item_type": "file", "path": "C:/test/cache", "name": "C:/Private"}})
    assert process.returncode == 0
    assert messages[-1]["data"]["online_status"] == "skipped"
    assert messages[-1]["data"]["ownership_status"] == "unverified"


def test_delete_backup_command(tmp_path):
    backup = tmp_path / "backups" / "backup_test"
    backup.mkdir(parents=True)
    (backup / "manifest.json").write_text("{}", encoding="utf-8")
    process, _ = invoke(tmp_path, {"command": "delete_backup", "backup_id": "backup_test"})
    assert process.returncode == 0 and not backup.exists()
    for bad in ("backup_test", "../outside"):
        assert invoke(tmp_path, {"command": "delete_backup", "backup_id": bad})[0].returncode == 1


def test_cleaning_keeps_the_rest_of_the_saved_scan(tmp_path):
    data, targets = tmp_path / "data", tmp_path / "targets"
    data.mkdir()
    entries = []
    for name in ("ArtakalanTestA", "ArtakalanTestB"):
        (targets / name).mkdir(parents=True)
        (targets / name / "a.txt").write_text("data")
        entries.append({"id": name, "item_type": "file", "path": str(targets / name), "name": name, "size": 4})
    saved = data / "last_scan.json"
    saved.write_text(json.dumps({"scan_id": "x", "items": entries, "total_files": 2, "total_registry": 0, "total_size": 8, "scan_duration": 1}), encoding="utf-8")
    os.utime(saved, (1_700_000_000, 1_700_000_000))
    process, messages = invoke(data, {"command": "clean", "items": entries[:1]})
    assert process.returncode == 0 and messages[-1]["data"]["total_cleaned"] == 1
    scan = json.loads(saved.read_text(encoding="utf-8"))
    assert [i["id"] for i in scan["items"]] == ["ArtakalanTestB"]
    assert (scan["total_files"], scan["total_size"]) == (1, 4)
    assert saved.stat().st_mtime == 1_700_000_000


def test_pipe_clean_restore_and_tampered_manifest(tmp_path):
    data = tmp_path / "data"
    target = tmp_path / "approved.log"
    target.write_bytes(b"approved file")
    entry = {"id": "file", "item_type": "file", "path": str(target), "name": target.name}
    process, messages = invoke(data, {"command": "clean", "items": [entry]})
    assert process.returncode == 0, messages
    backup_id = messages[-1]["data"]["backup_id"]
    assert not target.exists()
    result = invoke(data, {"command": "restore", "backup_id": backup_id})[1][-1]["data"]
    assert result["restored_count"] == 1 and target.read_bytes() == b"approved file"

    manifest = data / "backups" / backup_id / "manifest.json"
    changed = json.loads(manifest.read_text(encoding="utf-8"))
    changed["items"][0]["path"] = str(tmp_path / "unapproved.log")
    manifest.write_text(json.dumps(changed), encoding="utf-8")
    result = invoke(data, {"command": "restore", "backup_id": backup_id})[1][-1]["data"]
    assert result["restored_count"] == 0 and result["failed_count"] == 1
    assert not (tmp_path / "unapproved.log").exists()
