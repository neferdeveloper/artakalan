"""Scan pipeline used by the desktop worker."""
import asyncio
import time
import uuid

from models.schemas import OnlineResearchSummary, ScanProgress, ScanResult
from services.file_scanner import FileScanner
from services.registry_scanner import RegistryScanner
from services.identifier import Identifier
from services.risk_assessor import RiskAssessor
from services.online_identifier import OnlineIdentifier, apply_research


async def run_scan(progress=None, scan_id=None, online_enabled=True):
    started = time.monotonic()
    scan_id = scan_id or uuid.uuid4().hex[:12]

    async def report(percent, path, count, status, online_summary=None):
        if progress:
            await progress(ScanProgress(scan_id=scan_id, percent=percent, current_path=path, items_found=count, status=status, online_summary=online_summary))

    identifier = Identifier()
    await report(1, "32/64 bit kurulum kayıtları okunuyor", 0, "inventory")
    await asyncio.to_thread(identifier.windows.refresh)
    files = FileScanner()
    registry = RegistryScanner()
    items = []
    for scanner, offset, span in ((files, 5, 40), (registry, 45, 20)):
        async def callback(p):
            await report(offset + int(p.percent * span / 100), p.current_path, len(items) + p.items_found, "scanning")
        items.extend(await scanner.scan(callback, scan_id))
    assessor = RiskAssessor()
    for index, item in enumerate(items):
        await report(65 + int(index * 20 / max(len(items), 1)), item.path, len(items), "identifying")
        result = await asyncio.to_thread(identifier._native_evidence, item)
        result = result or identifier._match_local(item) or identifier._extract_app_name_heuristic(item)
        if result:
            for field in ("app_name", "company_name", "confidence", "evidence", "ownership_status", "signer", "signature_status"):
                setattr(item, field, getattr(result, field))
            item.identification_source = result.source
        item.evidence.append("Kurulum kaydı bulunmaması, öğenin gereksiz olduğunu tek başına kanıtlamaz.")
        if identifier.windows.inventory_errors:
            item.evidence.append("Bazı kurulum kayıtlarına erişilemedi; envanter eksik olabilir.")
    candidates = items
    if online_enabled:
        summary = OnlineResearchSummary(total=len(candidates))
        await report(85, f"0/{len(candidates)} öğe", len(items), "researching", summary.model_copy())
        async with OnlineIdentifier() as online:
            async def research(item):
                result = await online.research(item)
                apply_research(item, result)
                summary.completed += 1
                summary.matched += result.status == "matched"
                summary.source_items += bool(result.sources)
                summary.no_match += result.status == "no_match"
                summary.unavailable += result.status == "unavailable"
                summary.skipped += result.status in {"skipped", "limit"}
                summary.cached += result.from_cache
                await report(85 + int(summary.completed * 13 / max(len(candidates), 1)), f"{summary.completed}/{len(candidates)} öğe · {item.name}", len(items), "researching", summary.model_copy())
            await asyncio.gather(*(research(item) for item in candidates))
    else:
        for item in candidates:
            item.online_status = "disabled"
            item.online_message = "Otomatik internet araştırması kapalı. Öğeyi elle araştırabilirsiniz."
    for item in items:
        assessment = assessor.assess(item)
        item.risk_level, item.risk_score, item.risk_reasons = assessment.level, assessment.score, assessment.reasons
        if item.confidence < 0.6:
            item.risk_reasons.append("Sahiplik doğrulanamadı; elle inceleme gerekli.")
    await report(100, "", len(items), "completed")
    return ScanResult(scan_id=scan_id, items=items, total_files=sum(i.item_type.value == "file" for i in items),
        total_registry=sum(i.item_type.value == "registry" for i in items), total_size=sum(i.size or 0 for i in items),
        scan_duration=round(time.monotonic() - started, 2))
