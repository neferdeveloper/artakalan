from enum import Enum
from pydantic import BaseModel, Field
from datetime import datetime


class ItemType(str, Enum):
    FILE = "file"
    REGISTRY = "registry"


class RiskLevel(str, Enum):
    SAFE = "safe"           # Güvenli - yeşil
    CAUTION = "caution"     # Dikkatli - sarı
    RISKY = "risky"         # Riskli - kırmızı


class OnlineSource(BaseModel):
    title: str
    url: str
    description: str = ""
    provider: str = ""


class ResidualItem(BaseModel):
    id: str
    item_type: ItemType
    path: str
    name: str
    size: int | None = None
    last_modified: datetime | None = None
    app_name: str | None = None
    company_name: str | None = None
    confidence: float = 0.0
    risk_level: RiskLevel = RiskLevel.SAFE
    risk_score: int = 0
    risk_reasons: list[str] = Field(default_factory=list)
    file_count: int | None = None
    identification_source: str = "unknown"
    evidence: list[str] = Field(default_factory=list)
    ownership_status: str = "unverified"
    signer: str | None = None
    signature_status: str | None = None
    size_estimated: bool = False
    online_sources: list[OnlineSource] = Field(default_factory=list)
    online_status: str = "not_searched"
    online_query: str = ""
    online_message: str = ""
    online_checked_at: datetime | None = None
    online_from_cache: bool = False


class OnlineResearchSummary(BaseModel):
    total: int = 0
    completed: int = 0
    matched: int = 0
    source_items: int = 0
    no_match: int = 0
    unavailable: int = 0
    skipped: int = 0
    cached: int = 0


class ScanProgress(BaseModel):
    scan_id: str
    percent: int
    current_path: str
    items_found: int
    status: str
    online_summary: OnlineResearchSummary | None = None


class ScanResult(BaseModel):
    scan_id: str
    items: list[ResidualItem]
    total_files: int
    total_registry: int
    total_size: int
    scan_duration: float


class CleanItemResult(BaseModel):
    item_id: str
    success: bool
    error: str | None = None


class CleanResult(BaseModel):
    results: list[CleanItemResult]
    backup_id: str | None = None
    total_cleaned: int
    total_failed: int
    space_freed: int
    # Part of space_freed still occupied by the backup because it is on the same drive.
    space_in_backup: int = 0


class BackupInfo(BaseModel):
    backup_id: str
    created_at: datetime
    item_count: int
    total_size: int
    items_summary: list[str]


class RestoreResult(BaseModel):
    backup_id: str
    restored_count: int
    failed_count: int
    errors: list[str]


class IdentificationResult(BaseModel):
    app_name: str | None = None
    company_name: str | None = None
    confidence: float = 0.0
    source: str = "unknown"
    evidence: list[str] = Field(default_factory=list)
    ownership_status: str = "unverified"
    signer: str | None = None
    signature_status: str | None = None


class RiskAssessment(BaseModel):
    level: RiskLevel
    score: int
    reasons: list[str]
