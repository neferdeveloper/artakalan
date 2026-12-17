"""Pipe protocol tests use isolated data directories, never the real archive."""
import json
import os
from pathlib import Path
import subprocess
import sys



def invoke(tmp_path, request):
    process = subprocess.run([sys.executable, str(Path(__file__).resolve().parents[1] / "desktop_worker.py")],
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
