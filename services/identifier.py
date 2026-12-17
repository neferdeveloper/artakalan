"""Tanımlayıcı servisi - Artık öğelerin hangi uygulamaya ait olduğunu belirler."""

import json
import logging
import os
import re
import asyncio


from models.schemas import IdentificationResult, ResidualItem
from services.windows_evidence import WindowsEvidence
from services.paths import RESOURCE_DIR

logger = logging.getLogger(__name__)


class Identifier:
    """Identify ownership using local Windows evidence and a signature dictionary."""

    def __init__(self, local_db_path: str | None = None):
        self.signatures: list[dict] = []
        self.windows = WindowsEvidence()
        self._load_local_db(local_db_path or str(RESOURCE_DIR / "data/signatures.json"))

    def _load_local_db(self, path: str) -> None:
        """Yerel imza veritabanını JSON dosyasından yükler."""
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.signatures = data.get("signatures", [])
            logger.info("Yerel imza veritabanı yüklendi: %d imza", len(self.signatures))
        except FileNotFoundError:
            logger.warning("İmza veritabanı bulunamadı: %s", path)
            self.signatures = []
        except (json.JSONDecodeError, KeyError) as e:
            logger.warning("İmza veritabanı okunamadı: %s", e)
            self.signatures = []

    async def identify(self, item: ResidualItem) -> IdentificationResult:
        native = await asyncio.to_thread(self._native_evidence, item)
        return (native or self._match_local(item)
                or self._extract_app_name_heuristic(item) or IdentificationResult())

    def _native_evidence(self, item):
        match = self.windows.installed_match(item.path, item.name)
        if match:
            app, reason = match
            return IdentificationResult(app_name=app.name, company_name=app.company or None,
                confidence=0.96, source="installed_inventory", ownership_status="installed",
                evidence=[reason, "Yüklü yazılım kaydı mevcut; artık olduğu doğrulanmadı."])
        labels = []
        if item.item_type.value == "registry":
            samples, labels = self.windows.registry_references(item.path)
            samples = [p for p in samples if os.path.isfile(p)]
        else:
            samples = self.windows.samples(item.path)
        candidates = []
        for sample in samples:
            data = self.windows.inspect(sample)
            product = data.get("ProductName") or data.get("FileDescription")
            company = data.get("CompanyName")
            if not product and not company and not data.get("signer"):
                continue
            evidence = [f"Örnek dosya: {sample}"]
            evidence += [f"{key}: {data[key]}" for key in ("ProductName", "CompanyName", "FileDescription") if data.get(key)]
            signer = data.get("signer")
            if signer:
                evidence.append("Geçerli Authenticode imzası: " + signer)
            else:
                evidence.append("Dijital imza: " + str(data.get("signature_status", "Bilinmiyor")))
            # A signer identifies a publisher, never a product on its own.
            if signer and not company:
                found = re.search(r'(?:^|,\s*)O=("[^"]+"|[^,]+)', signer)
                company = found.group(1).strip('"') if found else signer
            installed = self.windows.installed_match(sample, product or "")
            if installed:
                evidence.append(installed[1])
            candidates.append(IdentificationResult(app_name=product, company_name=company,
                confidence=0.93 if signer and product else (0.78 if product and company else 0.60),
                source="authenticode" if signer else "version_info", evidence=evidence,
                signer=signer, signature_status=data.get("signature_status"),
                ownership_status="installed" if installed else "unverified"))
        if candidates:
            best = max(candidates, key=lambda c: c.confidence)
            products = {c.app_name.casefold() for c in candidates if c.app_name}
            if len(products) > 1:
                best.confidence = min(best.confidence, 0.60)
                best.evidence.append("Klasörde farklı ürünler bulundu; ortak veya birden fazla uygulamaya ait olabilir.")
                best.ownership_status = "shared"
            return best
        if labels:
            data = {k.lower(): v for k, v in labels}
            return IdentificationResult(app_name=data.get("displayname") or data.get("productname"),
                company_name=data.get("publisher") or data.get("companyname"), confidence=0.65,
                source="registry_values", evidence=[f"Kayıt değeri {k}: {v}" for k, v in labels])
        return None

    def _match_local(self, item: ResidualItem) -> IdentificationResult | None:
        """Yerel imza veritabanından eşleşme arar (case-insensitive)."""
        path_lower = item.path.lower()
        name_lower = item.name.lower()
        search_text = f"{path_lower}\\{name_lower}"

        best_match: dict | None = None
        best_pattern_len = 0

        for sig in self.signatures:
            for pattern in sig.get("patterns", []):
                pattern_lower = pattern.lower()
                # Match path/name components, not arbitrary substrings (e.g. steam in steamroller).
                if re.search(r"(?<![\w])" + re.escape(pattern_lower) + r"(?![\w])", search_text):
                    if len(pattern_lower) > best_pattern_len:
                        best_pattern_len = len(pattern_lower)
                        best_match = sig

        if best_match is None:
            return None

        confidence = min(0.6 + (best_pattern_len / 50.0) * 0.3, 0.9)

        return IdentificationResult(
            app_name=best_match.get("app_name"),
            company_name=best_match.get("company"),
            confidence=round(confidence, 2),
            source="local_db",
            evidence=[f"Yerel sözlük deseni: {best_pattern_len} karakterlik eşleşme", "Ad/yol eşleşmesi; dijital imza doğrulaması değildir."],
        )

    def _extract_app_name_heuristic(self, item: ResidualItem) -> IdentificationResult | None:
        """Yol ve isimden heuristic ile uygulama adı çıkarır."""
        path_lower = item.path.lower()
        parts = item.path.replace("\\", "/").split("/")
        
        # Sistem klasörlerini atla
        skip_parts = {
            "c:", "d:", "users", "user", "appdata", "local", "roaming",
            "programdata", "program files", "program files (x86)",
            "windows", "temp", "microsoft", "packages", "software",
            "hkcu", "hklm", "hkcr", "classes", "wow6432node"
        }
        
        # Anlamlı parçaları bul
        meaningful_parts = []
        for part in parts:
            part_clean = part.strip()
            if (len(part_clean) > 2 and
                part_clean.lower() not in skip_parts and
                not part_clean.startswith("{") and  # GUID'leri atla
                not part_clean.endswith(".exe") and
                not part_clean.endswith(".dll")):
                meaningful_parts.append(part_clean)
        
        if not meaningful_parts:
            return None
        
        # En anlamlı parçayı seç (genellikle AppData/Program Files'dan sonraki ilk klasör)
        app_name_candidate = None
        
        # AppData\Local\AppName veya AppData\Roaming\AppName pattern'i
        for i, part in enumerate(parts):
            if part.lower() in ["local", "roaming", "programdata"] and i + 1 < len(parts):
                candidate = parts[i + 1]
                if candidate.lower() not in skip_parts and len(candidate) > 2:
                    app_name_candidate = candidate
                    break
        
        # Program Files\AppName pattern'i
        if not app_name_candidate:
            for i, part in enumerate(parts):
                if "program files" in part.lower() and i + 1 < len(parts):
                    candidate = parts[i + 1]
                    if candidate.lower() not in skip_parts and len(candidate) > 2:
                        app_name_candidate = candidate
                        break
        
        # Registry Software\AppName pattern'i
        if not app_name_candidate and "software" in path_lower:
            for i, part in enumerate(parts):
                if part.lower() == "software" and i + 1 < len(parts):
                    candidate = parts[i + 1]
                    if candidate.lower() not in skip_parts and len(candidate) > 2:
                        app_name_candidate = candidate
                        break
        
        # User names and drive letters are not application ownership evidence.
        
        if not app_name_candidate:
            return None
        if re.fullmatch(r"\{?[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\}?", app_name_candidate, re.IGNORECASE):
            return None
        
        # Temizle: versiyon numaralarını, yaygın ekleri kaldır
        app_name = self._clean_app_name(app_name_candidate)
        
        if len(app_name) < 3:
            return None
        
        # Güven skoru: yol derinliğine ve isim uzunluğuna göre
        confidence = 0.25
        if len(app_name) > 5:
            confidence = 0.35
        if any(keyword in path_lower for keyword in ["appdata", "program files", "programdata"]):
            confidence += 0.05
        
        return IdentificationResult(
            app_name=app_name,
            company_name=None,
            confidence=round(min(confidence, 0.45), 2),
            source="heuristic",
            evidence=["Yolun uygulama klasörü bölümü; düşük güvenli tahmin."],
        )
    
    def _clean_app_name(self, name: str) -> str:
        """Uygulama adını temizler (versiyon, ek bilgiler)."""
        # Versiyon numaralarını kaldır (v1.0, 2.0.1, vb.)
        name = re.sub(r'\s*v?\d+(\.\d+)*\s*', ' ', name, flags=re.IGNORECASE)
        
        # Yaygın ekleri kaldır
        suffixes = [
            "app", "application", "software", "program", "tool", "utility",
            "x64", "x86", "win32", "win64", "windows", "portable", "setup"
        ]
        for suffix in suffixes:
            name = re.sub(rf'\b{suffix}\b', ' ', name, flags=re.IGNORECASE)
        
        # Özel karakterleri temizle
        name = re.sub(r'[_\-\.]+', ' ', name)
        
        # Fazla boşlukları temizle
        name = ' '.join(name.split())
        
        # İlk harfleri büyük yap
        name = name.title()
        
        return name.strip()
