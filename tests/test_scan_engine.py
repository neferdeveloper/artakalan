"""The scan's optional network stage cannot replace stronger local evidence."""
from types import SimpleNamespace

import pytest

from models.schemas import IdentificationResult, OnlineSource, ResidualItem
from services import scan_engine
from services.online_identifier import OnlineResult


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled", [True, False])
async def test_optional_research_targets_every_item_and_preserves_installed_evidence(monkeypatch, enabled):
    candidates = [ResidualItem(id="unknown", item_type="file", path="C:/test.log", name="Example Player"),
        ResidualItem(id="installed", item_type="file", path="C:/installed", name="Installed Product"),
        ResidualItem(id="registry", item_type="registry", path=r"HKCU\Software\Common", name="Common"),
        ResidualItem(id="none", item_type="file", path="C:/none", name="Unknown Product"),
        ResidualItem(id="private", item_type="registry", path=r"HKCU\Software\Private", name="C:/Private")]
    class Files:
        async def scan(self, *_): return candidates
    class Registry:
        async def scan(self, *_): return []
    class Local:
        windows = SimpleNamespace(refresh=lambda: None, inventory_errors=[])
        def _native_evidence(self, item):
            return IdentificationResult(app_name=item.name, confidence=.96, ownership_status="installed", source="installed_inventory") if item.id == "installed" else None
        def _match_local(self, _): return None
        def _extract_app_name_heuristic(self, _): return None
    queried = []
    class Online:
        async def __aenter__(self):
            assert enabled, "Disabled scans must never open a network client"
            return self
        async def __aexit__(self, *_): pass
        async def research(self, item):
            queried.append(item.id)
            status = {"unknown": "matched", "installed": "references", "registry": "unavailable", "none": "no_match", "private": "skipped"}[item.id]
            return OnlineResult(status=status, app_name="Example Player", company_name="Example Company",
                sources=[OnlineSource(title="Example", url="https://example.com")] if status == "references" else [], from_cache=item.id == "installed")
    monkeypatch.setattr(scan_engine, "FileScanner", Files)
    monkeypatch.setattr(scan_engine, "RegistryScanner", Registry)
    monkeypatch.setattr(scan_engine, "Identifier", Local)
    monkeypatch.setattr(scan_engine, "OnlineIdentifier", Online)
    progress = []
    async def report(value): progress.append(value)
    result = await scan_engine.run_scan(report, online_enabled=enabled)
    assert queried == (["unknown", "installed", "registry", "none", "private"] if enabled else [])
    assert result.items[0].online_status == ("matched" if enabled else "disabled")
    assert result.items[1].confidence == .96 and result.items[1].ownership_status == "installed"
    assert result.items[1].app_name == "Installed Product"
    assert result.items[2].online_status == ("unavailable" if enabled else "disabled")
    assert result.items[0].risk_score >= 4 and result.items[1].risk_score >= 8
    percents = [p.percent for p in progress]
    assert percents == sorted(percents) and percents[-1] == 100
    summaries = [p.online_summary for p in progress if p.online_summary is not None]
    if enabled:
        assert summaries[0].completed == 0 and summaries[0].total == 5
        assert summaries[-1].model_dump() == {"total": 5, "completed": 5, "matched": 1, "source_items": 1,
            "no_match": 1, "unavailable": 1, "skipped": 1, "cached": 1}
        assert result.items[1].online_from_cache
    else:
        assert not summaries
