"""Online evidence is bounded, private, optional and never deletion proof."""
import asyncio
import json

import httpx
import pytest

from models.schemas import ResidualItem
from services.online_identifier import OnlineIdentifier, OnlineResult, apply_research, safe_url, search_term
from services.risk_assessor import RiskAssessor


def item(name="Example Player", **values):
    return ResidualItem(id="test", item_type="file", name=name, path=r"C:\Users\Private Name\Temp\example.log", **values)


@pytest.mark.parametrize("name", ["", "a" * 256, r"C:\Users\Private", "name@example.com", "query?token=secret"])
def test_private_or_unusable_names_are_not_sent(name):
    assert search_term(item(name)) is None


@pytest.mark.parametrize("name", ["cache", "Common", "123456", "a" * 45, "{12345678-abcd-abcd-abcd-123456789abc}", "ab"])
def test_all_folder_and_identifier_names_are_researched(name):
    assert search_term(item(name)) == name


def test_only_product_label_is_queried():
    assert search_term(item("Example.exe")) == "Example"
    assert search_term(item("cache", app_name="Known Product", confidence=.8)) == "Known Product"


@pytest.mark.parametrize("url", ["file:///C:/Windows", "javascript:alert(1)", "http://localhost/test", "http://127.0.0.1",
    "https://192.168.1.1", "https://user:password@example.com", "http://device.local", "http://intranet"])
def test_non_public_links_are_rejected(url):
    assert not safe_url(url)


def catalogue_transport(request):
    params = request.url.params
    if params.get("action") == "wbsearchentities":
        return httpx.Response(200, json={"search": [{"id": "Q1", "label": "Example Player", "description": "media player software"}]})
    if params.get("props") == "claims":
        return httpx.Response(200, json={"entities": {"Q1": {"claims": {
            "P178": [{"mainsnak": {"datavalue": {"value": {"id": "Q2"}}}}],
            "P856": [{"mainsnak": {"datavalue": {"value": "https://example.com/player"}}}]
        }}}})
    return httpx.Response(200, json={"entities": {"Q2": {"labels": {"en": {"value": "Example Company"}}}}})


@pytest.mark.asyncio
async def test_exact_software_catalogue_match_keeps_deletion_caution(tmp_path):
    async with OnlineIdentifier(tmp_path / "cache.json", transport=httpx.MockTransport(catalogue_transport)) as online:
        result = await online.research(item())
    assert result.status == "matched" and result.company_name == "Example Company"
    target = item()
    apply_research(target, result)
    assert target.confidence == .65 and target.identification_source == "online_catalog"
    assert target.ownership_status == "unverified"
    assert RiskAssessor().assess(target).score >= 4
    assert len(result.sources) == 3


@pytest.mark.asyncio
async def test_search_references_do_not_invent_ownership(tmp_path):
    def handler(request):
        if request.url.host == "www.wikidata.org":
            return httpx.Response(403)
        assert "Private Name" not in str(request.url)
        return httpx.Response(200, text="""<rss><channel>
            <item><title>Unrelated result</title><link>https://other.example.com</link></item>
            <item><title>Example Player</title><link>file:///C:/test</link></item>
            <item><title>Example Player download</title><link>https://example.com/player</link><description>Product details</description></item>
        </channel></rss>""")
    async with OnlineIdentifier(tmp_path / "cache.json", transport=httpx.MockTransport(handler)) as online:
        result = await online.research(item())
    target = item()
    apply_research(target, result)
    assert result.status == "references" and len(result.sources) == 1
    assert target.app_name is None and target.company_name is None and target.confidence == 0


@pytest.mark.asyncio
async def test_ambiguous_catalogue_is_never_first_hit_wins(tmp_path):
    def handler(request):
        if request.url.host == "www.wikidata.org":
            return httpx.Response(200, json={"search": [
                {"id": "Q1", "label": "Example Player", "description": "media player"},
                {"id": "Q2", "label": "Example Player", "description": "software application"}]})
        return httpx.Response(200, text="<rss><channel/></rss>")
    async with OnlineIdentifier(tmp_path / "cache.json", transport=httpx.MockTransport(handler)) as online:
        result = await online.research(item())
    assert result.status == "references" and result.app_name is None
    assert len(result.sources) == 2


@pytest.mark.asyncio
async def test_cache_deduplicates_concurrent_and_later_requests(tmp_path):
    requests = []
    async def handler(request):
        requests.append(request)
        await asyncio.sleep(.01)
        return catalogue_transport(request)
    cache = tmp_path / "cache.json"
    async with OnlineIdentifier(cache, transport=httpx.MockTransport(handler)) as online:
        results = await asyncio.gather(*(online.research(item()) for _ in range(8)))
        assert online.queries == 1
    assert len(requests) == 3 and all(r.status == "matched" for r in results)
    assert sum(r.from_cache for r in results) == 7
    async with OnlineIdentifier(cache, transport=httpx.MockTransport(lambda _: pytest.fail("Cached query used network"))) as online:
        cached = await online.research(item())
        assert cached.status == "matched" and cached.from_cache
        assert online.queries == 0


@pytest.mark.asyncio
async def test_request_budget_and_force_refresh(tmp_path):
    async with OnlineIdentifier(tmp_path / "cache.json", max_queries=1, transport=httpx.MockTransport(catalogue_transport)) as online:
        assert (await online.research(item())).status == "matched"
        assert (await online.research(item("Other Player"))).status == "limit"
        assert (await online.research(item(), force=True)).status == "limit"


@pytest.mark.asyncio
@pytest.mark.parametrize("response", ["offline", "malformed", "oversized"])
async def test_provider_failure_preserves_local_evidence(tmp_path, response):
    def handler(request):
        if response == "offline":
            raise httpx.ConnectError("offline", request=request)
        if response == "oversized":
            return httpx.Response(200, content=b"x" * 1_000_001)
        return httpx.Response(200, text='{"search": [null]}')
    async with OnlineIdentifier(tmp_path / "cache.json", transport=httpx.MockTransport(handler)) as online:
        result = await online.research(item())
    assert result.status == "unavailable"
    target = item(app_name="Local product", company_name="Local company", confidence=.93, identification_source="authenticode")
    apply_research(target, result)
    assert target.company_name == "Local company" and target.confidence == .93


def test_online_catalogue_does_not_overwrite_installed_ownership():
    target = item(confidence=.5, ownership_status="installed", app_name="Installed Product")
    apply_research(target, OnlineResult(status="matched", app_name="Other product", company_name="Other company"))
    assert target.app_name == "Installed Product" and target.ownership_status == "installed"


@pytest.mark.asyncio
async def test_corrupt_cache_and_expired_deadline_fail_soft(tmp_path):
    cache = tmp_path / "cache.json"
    cache.write_text("not JSON", encoding="utf-8")
    async with OnlineIdentifier(cache, time_budget=-1, transport=httpx.MockTransport(lambda _: pytest.fail("Deadline used network"))) as online:
        assert (await online.research(item())).status == "limit"


def test_online_fields_roundtrip_with_old_scan_compatibility():
    target = item()
    assert ResidualItem.model_validate_json(target.model_dump_json()).online_status == "not_searched"
    result = OnlineResult(status="references", query="Example Player")
    apply_research(target, result)
    assert json.loads(target.model_dump_json())["online_query"] == "Example Player"


@pytest.mark.asyncio
async def test_full_research_has_no_32_item_or_global_time_cutoff(tmp_path):
    active = peak = 0
    async def handler(request):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(.001)
        active -= 1
        if request.url.host == "www.wikidata.org":
            return httpx.Response(200, json={"search": []})
        return httpx.Response(200, text="<rss><channel/></rss>")
    async with OnlineIdentifier(tmp_path / "cache.json", transport=httpx.MockTransport(handler)) as online:
        assert online.deadline is None and online.max_queries is None
        results = await asyncio.gather(*(online.research(item(f"Product {number}")) for number in range(45)))
        assert online.queries == 45
        assert all(result.status == "no_match" for result in results)
    assert peak == 3


@pytest.mark.asyncio
async def test_generic_catalogue_name_remains_a_reference(tmp_path):
    def handler(request):
        if request.url.host == "www.wikidata.org":
            assert request.url.params["action"] == "wbsearchentities"
            return httpx.Response(200, json={"search": [{"id": "Q1", "label": "Common", "description": "software application"}]})
        return httpx.Response(200, text="<rss><channel/></rss>")
    async with OnlineIdentifier(tmp_path / "cache.json", transport=httpx.MockTransport(handler)) as online:
        result = await online.research(item("Common"))
    assert result.status == "references" and result.app_name is None
