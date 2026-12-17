"""Bounded, cached online research. Search hits are references, not deletion proof."""
import asyncio
from datetime import datetime, timezone
import hashlib
import html
import ipaddress
import json
import logging
import re
import time
from urllib.parse import urlparse
import xml.etree.ElementTree as ET

import httpx
from pydantic import BaseModel, Field

from models.schemas import OnlineSource, ResidualItem
from services.paths import DATA_DIR

logger = logging.getLogger(__name__)
GENERIC = {"common", "data", "cache", "logs", "temp", "crashes", "settings", "config", "unknown", "software", "application", "app", "programs", "shared", "backup", "backups", "downloads", "users", "user", "system", "windows"}
SOFTWARE_WORDS = ("software", "application", "video game", "web browser", "computer program", "media player", "text editor", "game engine", "development environment", "package manager", "game launcher")


def safe_url(value: str) -> bool:
    try:
        parsed = urlparse(value)
        host = (parsed.hostname or "").lower()
        if parsed.scheme not in {"https", "http"} or not host or parsed.username or parsed.password:
            return False
        if host == "localhost" or host.endswith((".local", ".internal", ".localhost")) or "." not in host:
            return False
        try:
            return ipaddress.ip_address(host).is_global
        except ValueError:
            return not re.fullmatch(r"[\d.]+", host)
    except (ValueError, TypeError):
        return False


def fingerprint(value: str) -> str:
    return re.sub(r"[^\w]", "", value.casefold())


def search_term(item: ResidualItem) -> str | None:
    # Never derive a query from a full path or an evidence paragraph.
    value = item.app_name if item.confidence >= .6 and item.app_name else item.name
    value = (value or "").strip()
    if not 1 <= len(value) <= 255 or any(c in value for c in ("\\", "/", ":", "@", "\n", "\r", "?", "=")):
        return None
    value = re.sub(r"\.(exe|dll|log|tmp|dat|json|ini|cfg)$", "", value, flags=re.I)
    return value or None


def catalogue_identity_allowed(term: str) -> bool:
    # General folder names, numeric identifiers and GUIDs are researched too,
    # but an identically named catalogue entry cannot establish their owner.
    return (len(term) >= 3 and fingerprint(term) not in GENERIC
        and bool(re.search(r"[^\W\d_]", term))
        and not re.fullmatch(r"\{?[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}\}?", term, re.I)
        and not re.fullmatch(r"[\da-f]{16,}", term, re.I))


class OnlineResult(BaseModel):
    query: str = ""
    status: str
    message: str = ""
    app_name: str | None = None
    company_name: str | None = None
    sources: list[OnlineSource] = Field(default_factory=list)
    checked_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    from_cache: bool = False


class OnlineIdentifier:
    def __init__(self, cache_path=None, max_queries=None, time_budget=None, transport=None):
        self.cache_path = cache_path or DATA_DIR / "online_cache.json"
        self.max_queries = max_queries
        self.deadline = time.monotonic() + time_budget if time_budget is not None else None
        self.queries = 0
        self.cache = {}
        self.semaphore = asyncio.Semaphore(3)
        self.query_locks = {}
        self.transport = transport
        self.client = None
        self.wikidata_available = True
        try:
            data = json.loads(self.cache_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                self.cache = dict(list(data.items())[-500:])
        except (OSError, ValueError):
            pass

    async def __aenter__(self):
        self.client = httpx.AsyncClient(timeout=httpx.Timeout(4, connect=3), follow_redirects=False,
            headers={"User-Agent": "Artakalan/4.1 (desktop application ownership research)", "Accept": "application/json, application/rss+xml"}, transport=self.transport)
        return self

    async def __aexit__(self, *_):
        await self.client.aclose()
        if self.queries:
            try:
                self.cache_path.parent.mkdir(parents=True, exist_ok=True)
                # Independent worker requests may overlap; each write is atomic.
                import uuid
                temporary = self.cache_path.with_name(self.cache_path.name + "." + uuid.uuid4().hex + ".tmp")
                temporary.write_text(json.dumps(dict(list(self.cache.items())[-500:]), ensure_ascii=False), encoding="utf-8")
                temporary.replace(self.cache_path)
            except OSError:
                logger.debug("Online cache could not be saved", exc_info=True)

    async def research(self, item: ResidualItem, force=False) -> OnlineResult:
        term = search_term(item)
        if not term:
            return OnlineResult(status="skipped", message="Aranabilir bir öğe adı yok veya ad özel yol/iletişim bilgisi içeriyor; internete gönderilmedi.")
        key = hashlib.sha256(term.casefold().encode()).hexdigest()
        # Repeated folders from the same product share one request and result.
        async with self.query_locks.setdefault(key, asyncio.Lock()), self.semaphore:
            if not force and key in self.cache:
                try:
                    cached = OnlineResult.model_validate(self.cache[key])
                    age = (datetime.now(timezone.utc) - cached.checked_at).total_seconds()
                    ttl = 120 if cached.status == "unavailable" else (86400 if cached.status == "no_match" else 604800)
                    if 0 <= age < ttl:
                        cached.sources = [source for source in cached.sources if safe_url(source.url)]
                        cached.from_cache = True
                        return cached
                except (ValueError, TypeError):
                    pass
            if ((self.max_queries is not None and self.queries >= self.max_queries)
                or (self.deadline is not None and time.monotonic() >= self.deadline)):
                return OnlineResult(query=term, status="limit", message="Bu taramanın internet araştırma sınırına ulaşıldı. Öğeyi elle araştırabilirsiniz.")
            self.queries += 1
            try:
                async with asyncio.timeout(10):
                    result = await self._research(term)
            except (httpx.HTTPError, TimeoutError, ValueError, KeyError, TypeError, AttributeError, ET.ParseError):
                logger.debug("Online research failed", exc_info=True)
                result = OnlineResult(query=term, status="unavailable", message="İnternet kaynaklarına erişilemedi. Yerel sonuç korundu; yeniden deneyebilirsiniz.")
            self.cache[key] = result.model_dump(mode="json")
            return result

    async def _get(self, url, params):
        async with self.client.stream("GET", url, params=params) as response:
            response.raise_for_status()
            data = bytearray()
            async for chunk in response.aiter_bytes():
                data.extend(chunk)
                if len(data) > 1_000_000:
                    raise ValueError("Response exceeds research limit")
            return bytes(data)

    async def _research(self, term):
        sources = []
        catalogue = None
        available = False
        if self.wikidata_available:
            try:
                catalogue, sources = await self._wikidata(term)
                available = True
            except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
                self.wikidata_available = False
        if catalogue:
            return OnlineResult(query=term, status="matched", app_name=catalogue[0], company_name=catalogue[1],
                sources=sources, message="Yazılım kataloğunda ad/alias eşleşmesi bulundu. Bu, yerel öğenin artık olduğunu doğrulamaz.")
        try:
            payload = await self._get("https://www.bing.com/search", {"q": f'"{term}" software application publisher', "format": "rss"})
            root = ET.fromstring(payload)
            available = True
            # Reject unrelated search hits; do not turn snippets into publisher claims.
            for entry in root.findall(".//item")[:10]:
                title = html.unescape(entry.findtext("title", ""))[:240]
                description = re.sub(r"<[^>]*>", "", html.unescape(entry.findtext("description", "")))[:600]
                url = entry.findtext("link", "").strip()
                if safe_url(url) and fingerprint(term) in fingerprint(title + " " + description):
                    sources.append(OnlineSource(title=title, url=url, description=description, provider="Bing"))
                if len(sources) >= 4:
                    break
        except (httpx.HTTPError, ValueError, ET.ParseError):
            pass
        return OnlineResult(query=term, status="references" if sources else ("no_match" if available else "unavailable"), sources=sources,
            message="İlgili kaynaklar bulundu; ürün/şirket ilişkisi kesinleştirilemedi." if sources else (
                "İlgili ve ayırt edilebilir bir kaynak bulunamadı." if available else "İnternet kaynaklarına erişilemedi; yeniden deneyebilirsiniz."))

    async def _wikidata(self, term):
        endpoint = "https://www.wikidata.org/w/api.php"
        search = json.loads(await self._get(endpoint, {"action": "wbsearchentities", "search": term, "language": "en", "format": "json", "type": "item", "limit": 5}))
        if "error" in search:
            raise ValueError("Wikidata unavailable")
        matches = []
        for hit in search.get("search", []):
            labels = [hit.get("label", ""), hit.get("match", {}).get("text", "")]
            description = hit.get("description", "").casefold()
            if any(fingerprint(label) == fingerprint(term) for label in labels) and any(word in description for word in SOFTWARE_WORDS) and re.fullmatch(r"Q\d+", hit.get("id", "")):
                matches.append(hit)
        # Ambiguous same-name software remains a set of sources, never an arbitrary first hit.
        sources = [OnlineSource(title=h.get("label", term), description=h.get("description", ""), url=f'https://www.wikidata.org/wiki/{h["id"]}', provider="Wikidata") for h in matches]
        if len(matches) != 1 or not catalogue_identity_allowed(term):
            return None, sources
        hit = matches[0]
        document = json.loads(await self._get(endpoint, {"action": "wbgetentities", "ids": hit["id"], "props": "claims", "format": "json"}))
        claims = document.get("entities", {}).get(hit["id"], {}).get("claims", {})
        companies = []
        for prop in ("P178", "P123"):
            for claim in claims.get(prop, []):
                if claim.get("rank") == "deprecated":
                    continue
                value = claim.get("mainsnak", {}).get("datavalue", {}).get("value", {})
                if isinstance(value, dict) and re.fullmatch(r"Q\d+", value.get("id", "")):
                    companies.append(value["id"])
        company = None
        if companies:
            companies = list(dict.fromkeys(companies))[:4]
            entities = json.loads(await self._get(endpoint, {"action": "wbgetentities", "ids": "|".join(companies), "props": "labels", "languages": "tr|en", "format": "json"})).get("entities", {})
            labels = []
            for key in companies:
                label = entities.get(key, {}).get("labels", {})
                name = label.get("en", label.get("tr", {})).get("value")
                if name:
                    labels.append(name)
                    sources.append(OnlineSource(title=name, url=f"https://www.wikidata.org/wiki/{key}", provider="Wikidata", description="Katalogdaki geliştirici/yayıncı kaydı"))
            company = "; ".join(dict.fromkeys(labels)) or None
        for claim in claims.get("P856", [])[:1]:
            url = claim.get("mainsnak", {}).get("datavalue", {}).get("value", "")
            if isinstance(url, str) and safe_url(url):
                sources.append(OnlineSource(title=hit.get("label", term) + " · katalogdaki web sitesi", url=url, provider="Wikidata"))
        return (hit.get("label", term), company), sources[:6]


def apply_research(item: ResidualItem, result: OnlineResult):
    item.online_sources = result.sources
    item.online_status = result.status
    item.online_query = result.query
    item.online_message = result.message
    item.online_checked_at = result.checked_at
    item.online_from_cache = result.from_cache
    if result.status == "matched" and item.confidence < .65 and item.ownership_status == "unverified":
        item.app_name = result.app_name or item.app_name
        item.company_name = item.company_name or result.company_name
        item.confidence = .65
        item.identification_source = "online_catalog"
        item.evidence.append("Çevrimiçi yazılım kataloğunda ad/alias eşleşmesi; yerel dosyaya ait doğrudan imza kanıtı değildir.")
