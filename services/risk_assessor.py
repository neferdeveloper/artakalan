# Risk değerlendirici servisi
import os
import re

from models.schemas import ResidualItem, RiskAssessment, RiskLevel, ItemType


class RiskAssessor:
    """Her artık öğe için risk seviyesi hesaplar.

    Risk puanlama kriterleri:
    - Konum riski (0-4): Dosyanın bulunduğu klasöre göre
    - Tür riski (0-3): Dosya uzantısına göre
    - Paylaşım riski (0-2): Birden fazla uygulama tarafından kullanılabilirlik
    - Kritiklik riski (0-3): Kayıt defteri anahtarının kritikliği
    """

    # --- Low risk location patterns (score 0-1) ---
    _LOW_RISK_LOCATION_PATTERNS: list[tuple[re.Pattern, int]] = [
        (re.compile(r"\\temp\\", re.IGNORECASE), 0),
        (re.compile(r"\\tmp\\", re.IGNORECASE), 0),
        (re.compile(r"\\cache\\", re.IGNORECASE), 0),
        (re.compile(r"\\caches\\", re.IGNORECASE), 0),
        (re.compile(r"\\logs?\\", re.IGNORECASE), 1),
        (re.compile(r"\\thumbnails\\", re.IGNORECASE), 0),
        (re.compile(r"\\thumbcache", re.IGNORECASE), 0),
        (re.compile(r"\\recent\\", re.IGNORECASE), 1),
        (re.compile(r"\\cookies\\", re.IGNORECASE), 0),
    ]

    # --- Medium risk location patterns (score 2) ---
    _MEDIUM_RISK_LOCATION_PATTERNS: list[tuple[re.Pattern, int]] = [
        (re.compile(r"\\appdata\\roaming\\", re.IGNORECASE), 2),
        (re.compile(r"\\appdata\\local\\", re.IGNORECASE), 2),
        (re.compile(r"\\programdata\\", re.IGNORECASE), 2),
    ]

    # --- High risk location patterns (score 3-4) ---
    _HIGH_RISK_LOCATION_PATTERNS: list[tuple[re.Pattern, int]] = [
        (re.compile(r"\\system32\\", re.IGNORECASE), 4),
        (re.compile(r"\\syswow64\\", re.IGNORECASE), 4),
        (re.compile(r"\\windows\\", re.IGNORECASE), 3),
        (re.compile(r"\\program files\\", re.IGNORECASE), 3),
        (re.compile(r"\\program files \\(x86\\)\\", re.IGNORECASE), 3),
    ]

    # --- File type risk mappings ---
    _LOW_RISK_EXTENSIONS: set[str] = {
        ".log", ".tmp", ".cache", ".txt", ".bak",
        ".old", ".dmp", ".etl", ".chk",
    }
    _HIGH_RISK_EXTENSIONS: set[str] = {
        ".dll", ".sys", ".exe", ".ocx", ".drv",
        ".cpl", ".msi", ".com",
    }

    # --- Shared location indicators ---
    _SHARED_PATH_PATTERNS: list[re.Pattern] = [
        re.compile(r"\\common files\\", re.IGNORECASE),
        re.compile(r"\\shared\\", re.IGNORECASE),
        re.compile(r"\\program files\\", re.IGNORECASE),
        re.compile(r"\\program files \\(x86\\)\\", re.IGNORECASE),
        re.compile(r"\\programdata\\", re.IGNORECASE),
    ]

    # --- Registry risk patterns ---
    _LOW_RISK_REGISTRY: list[tuple[re.Pattern, int]] = [
        (re.compile(r"^HKCU\\Software\\", re.IGNORECASE), 0),
        (re.compile(r"^HKEY_CURRENT_USER\\Software\\", re.IGNORECASE), 0),
    ]
    _MEDIUM_RISK_REGISTRY: list[tuple[re.Pattern, int]] = [
        (re.compile(r"^HKLM\\SOFTWARE\\", re.IGNORECASE), 2),
        (re.compile(r"^HKEY_LOCAL_MACHINE\\SOFTWARE\\", re.IGNORECASE), 2),
    ]
    _HIGH_RISK_REGISTRY: list[tuple[re.Pattern, int]] = [
        (re.compile(r"^HKCR\\", re.IGNORECASE), 3),
        (re.compile(r"^HKEY_CLASSES_ROOT\\", re.IGNORECASE), 3),
        (re.compile(r"\\CLSID\\", re.IGNORECASE), 3),
        (re.compile(r"\\TypeLib\\", re.IGNORECASE), 3),
        (re.compile(r"\\Interface\\", re.IGNORECASE), 3),
    ]

    def assess(self, item: ResidualItem) -> RiskAssessment:
        """Öğenin risk seviyesini hesapla."""
        score = 0
        score += self._location_risk(item.path)
        score += self._type_risk(item.item_type, item.path)
        score += self._sharing_risk(item)
        score += self._criticality_risk(item)
        if item.ownership_status in {"installed", "shared"}:
            score = max(score, 8)
        elif item.confidence < 0.6 or item.identification_source == "online_catalog":
            score = max(score, 4)

        return RiskAssessment(
            level=self._score_to_level(score),
            score=score,
            reasons=self._collect_reasons(item),
        )

    def _score_to_level(self, score: int) -> RiskLevel:
        """Sayısal skoru risk seviyesine dönüştür."""
        if score <= 3:
            return RiskLevel.SAFE
        elif score <= 6:
            return RiskLevel.CAUTION
        else:
            return RiskLevel.RISKY

    def _location_risk(self, path: str) -> int:
        """Dosya/kayıt defteri konumuna göre risk puanı (0-4).

        - Temp/Cache/Logs: 0-1 (düşük)
        - AppData/ProgramData: 2 (orta)
        - System32/Windows/Program Files: 3-4 (yüksek)
        - Registry: HKCU düşük, HKLM orta, HKCR yüksek
        """
        normalized = path.replace("/", "\\")
        upper = normalized.upper()

        # Registry yolları için ayrı değerlendirme
        if upper.startswith("HKCR") or upper.startswith("HKEY_CLASSES_ROOT"):
            return 3
        if upper.startswith("HKLM") or upper.startswith("HKEY_LOCAL_MACHINE"):
            return 2
        if upper.startswith("HKCU") or upper.startswith("HKEY_CURRENT_USER"):
            return 0

        # Dosya yolları: önce düşük risk konumlarını kontrol et (daha spesifik)
        for pattern, score in self._LOW_RISK_LOCATION_PATTERNS:
            if pattern.search(normalized):
                return score

        # Yüksek risk konumları
        for pattern, score in self._HIGH_RISK_LOCATION_PATTERNS:
            if pattern.search(normalized):
                return score

        # Orta risk konumları
        for pattern, score in self._MEDIUM_RISK_LOCATION_PATTERNS:
            if pattern.search(normalized):
                return score

        # Bilinmeyen konum — düşük-orta risk
        return 1


    def _type_risk(self, item_type: ItemType, path: str) -> int:
        """Dosya türüne göre risk puanı (0-3).

        - Log/cache/txt: 0-1 (düşük)
        - DLL/sys/exe: 2-3 (yüksek)
        - Registry öğeleri: tür riski 0 (kritiklik riskinde değerlendirilir)
        """
        if item_type == ItemType.REGISTRY:
            return 0

        ext = os.path.splitext(path)[1].lower()

        if ext in self._LOW_RISK_EXTENSIONS:
            return 0
        if ext in self._HIGH_RISK_EXTENSIONS:
            return 3

        # Orta risk: ini, cfg, dat, xml, json gibi yapılandırma dosyaları
        mid_risk_extensions = {".ini", ".cfg", ".dat", ".xml", ".json", ".reg", ".inf"}
        if ext in mid_risk_extensions:
            return 1

        # Bilinmeyen uzantı
        return 1

    def _sharing_risk(self, item: ResidualItem) -> int:
        """Paylaşım riskini hesapla (0-2).

        Birden fazla uygulama tarafından kullanılabilecek öğeler daha yüksek risk taşır.
        - Shared/Common Files konumları: 2
        - Program Files altındaki DLL'ler: 2
        - Diğer: 0
        """
        normalized = item.path.replace("/", "\\")

        # Paylaşılan konum kontrolü
        for pattern in self._SHARED_PATH_PATTERNS:
            if pattern.search(normalized):
                # Paylaşılan konumdaki DLL/EXE dosyaları en yüksek paylaşım riski
                if item.item_type == ItemType.FILE:
                    ext = os.path.splitext(item.path)[1].lower()
                    if ext in {".dll", ".ocx", ".exe"}:
                        return 2
                return 1

        # Registry HKCR (file associations, COM objects) paylaşım riski
        if item.item_type == ItemType.REGISTRY:
            upper_path = item.path.upper()
            if "HKCR" in upper_path or "HKEY_CLASSES_ROOT" in upper_path:
                return 2
            if "\\CLSID\\" in upper_path or "\\TYPELIB\\" in upper_path:
                return 2

        return 0

    def _criticality_risk(self, item: ResidualItem) -> int:
        """Kritiklik riskini hesapla (0-3).

        - Dosyalar: sistem dosyaları yüksek, kullanıcı dosyaları düşük
        - Registry: HKCR/COM yüksek, HKLM orta, HKCU düşük
        """
        if item.item_type == ItemType.REGISTRY:
            return self._registry_criticality(item.path)

        return self._file_criticality(item.path)

    def _registry_criticality(self, path: str) -> int:
        """Kayıt defteri anahtarının kritiklik puanı (0-3)."""
        # Yüksek risk kayıt defteri
        for pattern, score in self._HIGH_RISK_REGISTRY:
            if pattern.search(path):
                return score

        # Orta risk kayıt defteri
        for pattern, score in self._MEDIUM_RISK_REGISTRY:
            if pattern.search(path):
                return score

        # Düşük risk kayıt defteri (HKCU\Software kullanıcı tercihleri)
        for pattern, score in self._LOW_RISK_REGISTRY:
            if pattern.search(path):
                return score

        # Bilinmeyen kayıt defteri konumu
        return 1

    def _file_criticality(self, path: str) -> int:
        """Dosyanın kritiklik puanı (0-3)."""
        normalized = path.replace("/", "\\").lower()

        # Sistem dizinlerindeki dosyalar kritik
        if "\\system32\\" in normalized or "\\syswow64\\" in normalized:
            return 3
        if "\\windows\\" in normalized and "\\temp\\" not in normalized:
            return 2

        # Kullanıcı temp/cache dosyaları düşük kritiklik
        if "\\temp\\" in normalized or "\\cache\\" in normalized:
            return 0
        if "\\logs\\" in normalized or "\\log\\" in normalized:
            return 0

        return 0

    def _collect_reasons(self, item: ResidualItem) -> list[str]:
        """Risk değerlendirmesinin nedenlerini açıklayan mesajlar üret."""
        reasons: list[str] = []
        normalized = item.path.replace("/", "\\")

        # Konum bazlı nedenler
        reasons.extend(self._location_reasons(normalized, item.item_type))

        # Tür bazlı nedenler
        if item.item_type == ItemType.FILE:
            reasons.extend(self._type_reasons(item.path))

        # Paylaşım bazlı nedenler
        reasons.extend(self._sharing_reasons(item))

        # Kritiklik bazlı nedenler
        reasons.extend(self._criticality_reasons(item))

        if item.identification_source == "online_catalog":
            reasons.append("İnternet eşleşmesi yerel sahipliği veya öğenin gereksiz olduğunu doğrulamaz; elle inceleyin.")

        if not reasons:
            reasons.append("Standart risk seviyesi")

        return reasons

    def _location_reasons(self, normalized_path: str, item_type: ItemType) -> list[str]:
        """Konum bazlı risk nedenleri."""
        reasons: list[str] = []
        lower = normalized_path.lower()

        if "\\temp\\" in lower or "\\tmp\\" in lower:
            reasons.append("Geçici klasörde bulunuyor — güvenle silinebilir")
        elif "\\cache\\" in lower or "\\caches\\" in lower:
            reasons.append("Önbellek klasöründe bulunuyor — güvenle silinebilir")
        elif "\\thumbnails\\" in lower or "\\thumbcache" in lower:
            reasons.append("Küçük resim önbelleğinde bulunuyor")
        elif "\\system32\\" in lower or "\\syswow64\\" in lower:
            reasons.append("Sistem dizininde bulunuyor — dikkatli olunmalı")
        elif "\\windows\\" in lower:
            reasons.append("Windows dizininde bulunuyor — dikkatli olunmalı")
        elif "\\program files\\" in lower or "\\program files (x86)\\" in lower:
            reasons.append("Program Files dizininde — diğer uygulamalar etkilenebilir")
        elif "\\appdata\\" in lower:
            reasons.append("AppData klasöründe bulunuyor")
        elif "\\programdata\\" in lower:
            reasons.append("ProgramData klasöründe bulunuyor")

        return reasons

    def _type_reasons(self, path: str) -> list[str]:
        """Dosya türü bazlı risk nedenleri."""
        reasons: list[str] = []
        ext = os.path.splitext(path)[1].lower()

        if ext in {".log", ".tmp", ".cache"}:
            reasons.append(f"{ext} dosyası — düşük riskli geçici dosya")
        elif ext in {".dll", ".ocx"}:
            reasons.append(f"{ext} dosyası — diğer uygulamalar tarafından kullanılıyor olabilir")
        elif ext in {".sys", ".drv"}:
            reasons.append(f"{ext} dosyası — sistem sürücüsü, silinmesi riskli")
        elif ext in {".exe", ".com"}:
            reasons.append(f"{ext} dosyası — çalıştırılabilir dosya")
        elif ext in {".msi"}:
            reasons.append(f"{ext} dosyası — yükleyici paketi")

        return reasons

    def _sharing_reasons(self, item: ResidualItem) -> list[str]:
        """Paylaşım bazlı risk nedenleri."""
        reasons: list[str] = []
        normalized = item.path.replace("/", "\\").lower()

        if "\\common files\\" in normalized:
            reasons.append("Paylaşılan Common Files dizininde — birden fazla uygulama kullanıyor olabilir")
        elif "\\shared\\" in normalized:
            reasons.append("Paylaşılan dizinde bulunuyor")

        if item.item_type == ItemType.REGISTRY:
            upper_path = item.path.upper()
            if "HKCR" in upper_path or "HKEY_CLASSES_ROOT" in upper_path:
                reasons.append("Dosya ilişkilendirmesi veya COM nesnesi — diğer uygulamaları etkileyebilir")

        return reasons

    def _criticality_reasons(self, item: ResidualItem) -> list[str]:
        """Kritiklik bazlı risk nedenleri."""
        reasons: list[str] = []

        if item.item_type == ItemType.REGISTRY:
            upper_path = item.path.upper()
            if "HKCR" in upper_path or "HKEY_CLASSES_ROOT" in upper_path:
                reasons.append("HKEY_CLASSES_ROOT altında — sistem genelinde dosya ilişkilendirmelerini etkiler")
            elif "HKLM" in upper_path or "HKEY_LOCAL_MACHINE" in upper_path:
                reasons.append("HKEY_LOCAL_MACHINE altında — tüm kullanıcıları etkileyen ayar")
            elif "HKCU" in upper_path or "HKEY_CURRENT_USER" in upper_path:
                reasons.append("HKEY_CURRENT_USER altında — yalnızca kullanıcı tercihi")

            if "\\CLSID\\" in upper_path:
                reasons.append("COM nesnesi kaydı — silinmesi diğer uygulamaları bozabilir")
            if "\\TYPELIB\\" in upper_path:
                reasons.append("Tür kütüphanesi kaydı — silinmesi diğer uygulamaları bozabilir")

        return reasons
