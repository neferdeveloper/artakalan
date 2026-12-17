"""Tanımlayıcı servisi testleri."""

import json
import pytest


from models.schemas import ResidualItem, ItemType
from services.identifier import Identifier


# --- Fixtures ---


@pytest.fixture
def tmp_signatures(tmp_path):
    """Geçici imza veritabanı dosyası oluşturur."""
    db = {
        "signatures": [
            {
                "patterns": ["adobe", "Adobe", "AdobeARM"],
                "app_name": "Adobe Creative Suite",
                "company": "Adobe Inc.",
                "common_paths": ["Adobe"],
                "registry_keys": ["Adobe"],
            },
            {
                "patterns": ["chrome", "Chrome", "GoogleChrome"],
                "app_name": "Google Chrome",
                "company": "Google LLC",
                "common_paths": ["Google\\Chrome"],
                "registry_keys": ["Google\\Chrome"],
            },
            {
                "patterns": ["discord", "Discord", "discordapp"],
                "app_name": "Discord",
                "company": "Discord Inc.",
                "common_paths": ["Discord"],
                "registry_keys": ["Discord"],
            },
            {
                "patterns": ["microsoft office", "MSOffice", "Office16"],
                "app_name": "Microsoft Office",
                "company": "Microsoft Corporation",
                "common_paths": ["Microsoft\\Office"],
                "registry_keys": ["Microsoft\\Office"],
            },
        ]
    }
    db_path = tmp_path / "signatures.json"
    db_path.write_text(json.dumps(db), encoding="utf-8")
    return str(db_path)


@pytest.fixture
def identifier(tmp_signatures):
    return Identifier(local_db_path=tmp_signatures)


def _make_item(path: str, name: str, item_type: ItemType = ItemType.FILE) -> ResidualItem:
    return ResidualItem(
        id="test-1",
        item_type=item_type,
        path=path,
        name=name,
    )


# --- DB Loading Tests ---


class TestLoadLocalDB:
    def test_loads_signatures_from_valid_file(self, tmp_signatures):
        ident = Identifier(local_db_path=tmp_signatures)
        assert len(ident.signatures) == 4

    def test_missing_file_results_in_empty_signatures(self, tmp_path):
        ident = Identifier(local_db_path=str(tmp_path / "nonexistent.json"))
        assert ident.signatures == []

    def test_invalid_json_results_in_empty_signatures(self, tmp_path):
        bad_file = tmp_path / "bad.json"
        bad_file.write_text("not valid json {{{", encoding="utf-8")
        ident = Identifier(local_db_path=str(bad_file))
        assert ident.signatures == []

    def test_missing_signatures_key_results_in_empty(self, tmp_path):
        no_key = tmp_path / "nokey.json"
        no_key.write_text(json.dumps({"other": []}), encoding="utf-8")
        ident = Identifier(local_db_path=str(no_key))
        assert ident.signatures == []


# --- Local Matching Tests ---


class TestMatchLocal:
    def test_matches_adobe_in_path(self, identifier):
        item = _make_item(r"C:\Users\User\AppData\Roaming\Adobe\config.dat", "config.dat")
        result = identifier._match_local(item)
        assert result is not None
        assert result.app_name == "Adobe Creative Suite"
        assert result.company_name == "Adobe Inc."
        assert result.source == "local_db"
        assert 0.6 <= result.confidence <= 0.9

    def test_matches_chrome_in_name(self, identifier):
        item = _make_item(r"C:\Program Files\Google", "Chrome")
        result = identifier._match_local(item)
        assert result is not None
        assert result.app_name == "Google Chrome"
        assert result.company_name == "Google LLC"

    def test_case_insensitive_matching(self, identifier):
        item = _make_item(r"C:\Users\User\AppData\Local\DISCORD\cache", "update.exe")
        result = identifier._match_local(item)
        assert result is not None
        assert result.app_name == "Discord"

    def test_no_match_returns_none(self, identifier):
        item = _make_item(r"C:\Users\User\AppData\Local\UnknownApp\data", "file.txt")
        result = identifier._match_local(item)
        assert result is None

    def test_prefers_longest_pattern_match(self, identifier):
        """'microsoft office' deseni 'microsoft' gibi kısa bir desenden daha spesifik."""
        item = _make_item(r"C:\Program Files\Microsoft Office\root", "WINWORD.EXE")
        result = identifier._match_local(item)
        assert result is not None
        assert result.app_name == "Microsoft Office"

    def test_matches_registry_item(self, identifier):
        item = _make_item(
            r"HKCU\Software\Adobe\Acrobat",
            "AdobeARM",
            item_type=ItemType.REGISTRY,
        )
        result = identifier._match_local(item)
        assert result is not None
        assert result.company_name == "Adobe Inc."

    def test_confidence_within_range(self, identifier):
        item = _make_item(r"C:\Users\User\AppData\Local\Discord", "Discord.exe")
        result = identifier._match_local(item)
        assert result is not None
        assert 0.6 <= result.confidence <= 0.9


# --- Local identification pipeline ---


class TestIdentify:
    @pytest.mark.asyncio
    async def test_local_match_is_identified(self, identifier):
        item = _make_item(r"C:\Users\User\AppData\Roaming\Adobe\prefs", "settings.xml")
        result = await identifier.identify(item)
        assert result.source == "local_db"
        assert result.app_name == "Adobe Creative Suite"

    @pytest.mark.asyncio
    async def test_unknown_item_without_internet(self, identifier):
        """Yerel eşleşme ve heuristic yoksa 'unknown' döner."""
        item = _make_item(r"C:\\x", "ab")
        result = await identifier.identify(item)
        assert result.source in ("unknown", "heuristic")
        assert 0.0 <= result.confidence <= 1.0

    @pytest.mark.asyncio
    async def test_result_always_has_valid_confidence(self, identifier):
        item = _make_item(r"C:\Users\User\AppData\Local\Chrome\data", "prefs.json")
        result = await identifier.identify(item)
        assert 0.0 <= result.confidence <= 1.0

    @pytest.mark.asyncio
    async def test_result_always_has_valid_source(self, identifier):
        item = _make_item(r"C:\Users\User\AppData\Local\Chrome\data", "prefs.json")
        result = await identifier.identify(item)
        assert result.source in ("local_db", "unknown", "heuristic")


def test_registry_reference_reads_existing_file_metadata(tmp_path, monkeypatch):
    from types import SimpleNamespace
    sample = tmp_path / "product.exe"
    sample.write_bytes(b"test fixture")
    ident = Identifier()
    ident.windows = SimpleNamespace(
        installed_match=lambda *_: None,
        registry_references=lambda _: ([str(sample), str(tmp_path / "missing.exe")], []),
        inspect=lambda path: {"ProductName": "Registry Product", "CompanyName": "Example Company"},
    )
    result = ident._native_evidence(_make_item(r"HKCU\Software\Example", "Example", item_type=ItemType.REGISTRY))
    assert result.app_name == "Registry Product" and result.source == "version_info"
