# Risk değerlendirici testleri
import pytest
from datetime import datetime

from models.schemas import ResidualItem, ItemType, RiskLevel
from services.risk_assessor import RiskAssessor


@pytest.fixture
def assessor():
    return RiskAssessor()


def _make_file_item(path: str, name: str = "test.txt") -> ResidualItem:
    return ResidualItem(
        id="test-1",
        item_type=ItemType.FILE,
        path=path,
        name=name,
        confidence=0.8,
        size=1024,
        last_modified=datetime.now(),
    )


def _make_registry_item(path: str, name: str = "TestKey") -> ResidualItem:
    return ResidualItem(
        id="test-reg-1",
        item_type=ItemType.REGISTRY,
        path=path,
        name=name,
        confidence=0.8,
    )


# --- Score-to-level conversion ---

class TestScoreToLevel:
    def test_safe_range(self, assessor):
        assert assessor._score_to_level(0) == RiskLevel.SAFE
        assert assessor._score_to_level(3) == RiskLevel.SAFE

    def test_caution_range(self, assessor):
        assert assessor._score_to_level(4) == RiskLevel.CAUTION
        assert assessor._score_to_level(6) == RiskLevel.CAUTION

    def test_risky_range(self, assessor):
        assert assessor._score_to_level(7) == RiskLevel.RISKY
        assert assessor._score_to_level(10) == RiskLevel.RISKY


# --- Location risk ---

class TestLocationRisk:
    def test_temp_folder_low_risk(self, assessor):
        score = assessor._location_risk(r"C:\Users\User\AppData\Local\Temp\old_app\file.tmp")
        assert score <= 1

    def test_cache_folder_low_risk(self, assessor):
        score = assessor._location_risk(r"C:\Users\User\AppData\Local\Cache\something")
        assert score <= 1

    def test_logs_folder_low_risk(self, assessor):
        score = assessor._location_risk(r"C:\Users\User\AppData\Local\Logs\app.log")
        assert score <= 1

    def test_thumbnails_low_risk(self, assessor):
        score = assessor._location_risk(r"C:\Users\User\AppData\Local\Thumbnails\thumb.db")
        assert score <= 1

    def test_appdata_medium_risk(self, assessor):
        score = assessor._location_risk(r"C:\Users\User\AppData\Roaming\SomeApp\config.dat")
        assert score == 2

    def test_localappdata_medium_risk(self, assessor):
        score = assessor._location_risk(r"C:\Users\User\AppData\Local\SomeApp\data.db")
        assert score == 2

    def test_programdata_medium_risk(self, assessor):
        score = assessor._location_risk(r"C:\ProgramData\SomeApp\settings.ini")
        assert score == 2

    def test_system32_high_risk(self, assessor):
        score = assessor._location_risk(r"C:\Windows\System32\old_driver.sys")
        assert score >= 3

    def test_windows_high_risk(self, assessor):
        score = assessor._location_risk(r"C:\Windows\SomeFolder\file.dll")
        assert score >= 3

    def test_program_files_high_risk(self, assessor):
        score = assessor._location_risk(r"C:\Program Files\OldApp\app.exe")
        assert score >= 3


# --- Type risk ---

class TestTypeRisk:
    def test_log_file_low_risk(self, assessor):
        score = assessor._type_risk(ItemType.FILE, r"C:\temp\app.log")
        assert score == 0

    def test_tmp_file_low_risk(self, assessor):
        score = assessor._type_risk(ItemType.FILE, r"C:\temp\data.tmp")
        assert score == 0

    def test_dll_file_high_risk(self, assessor):
        score = assessor._type_risk(ItemType.FILE, r"C:\app\library.dll")
        assert score == 3

    def test_sys_file_high_risk(self, assessor):
        score = assessor._type_risk(ItemType.FILE, r"C:\drivers\old.sys")
        assert score == 3

    def test_exe_file_high_risk(self, assessor):
        score = assessor._type_risk(ItemType.FILE, r"C:\app\program.exe")
        assert score == 3

    def test_registry_type_risk_zero(self, assessor):
        score = assessor._type_risk(ItemType.REGISTRY, r"HKCU\Software\OldApp")
        assert score == 0

    def test_config_file_medium_risk(self, assessor):
        score = assessor._type_risk(ItemType.FILE, r"C:\app\settings.ini")
        assert score == 1


# --- Sharing risk ---

class TestSharingRisk:
    def test_common_files_dll_high_sharing(self, assessor):
        item = _make_file_item(r"C:\Program Files\Common Files\OldApp\shared.dll")
        assert assessor._sharing_risk(item) == 2

    def test_program_files_dll_sharing(self, assessor):
        item = _make_file_item(r"C:\Program Files\OldApp\lib.dll", "lib.dll")
        assert assessor._sharing_risk(item) >= 1

    def test_temp_file_no_sharing(self, assessor):
        item = _make_file_item(r"C:\Users\User\AppData\Local\Temp\file.tmp")
        assert assessor._sharing_risk(item) == 0

    def test_hkcr_registry_sharing(self, assessor):
        item = _make_registry_item(r"HKCR\.oldext")
        assert assessor._sharing_risk(item) == 2

    def test_hkcu_registry_no_sharing(self, assessor):
        item = _make_registry_item(r"HKCU\Software\OldApp")
        assert assessor._sharing_risk(item) == 0


# --- Criticality risk ---

class TestCriticalityRisk:
    def test_hkcu_low_criticality(self, assessor):
        item = _make_registry_item(r"HKCU\Software\OldApp\Settings")
        assert assessor._criticality_risk(item) == 0

    def test_hklm_medium_criticality(self, assessor):
        item = _make_registry_item(r"HKLM\SOFTWARE\OldApp")
        assert assessor._criticality_risk(item) == 2

    def test_hkcr_high_criticality(self, assessor):
        item = _make_registry_item(r"HKCR\.oldext")
        assert assessor._criticality_risk(item) == 3

    def test_clsid_high_criticality(self, assessor):
        item = _make_registry_item(r"HKCR\CLSID\{12345-ABCDE}")
        assert assessor._criticality_risk(item) == 3

    def test_temp_file_zero_criticality(self, assessor):
        item = _make_file_item(r"C:\Users\User\AppData\Local\Temp\junk.tmp")
        assert assessor._file_criticality(item.path) == 0

    def test_system32_file_high_criticality(self, assessor):
        item = _make_file_item(r"C:\Windows\System32\old.dll")
        assert assessor._file_criticality(item.path) == 3


# --- Full assess() integration ---

class TestAssess:
    def test_temp_log_file_is_safe(self, assessor):
        item = _make_file_item(r"C:\Users\User\AppData\Local\Temp\old_app.log", "old_app.log")
        result = assessor.assess(item)
        assert result.level == RiskLevel.SAFE
        assert result.score <= 3
        assert len(result.reasons) > 0

    def test_system32_dll_is_risky(self, assessor):
        item = _make_file_item(r"C:\Windows\System32\legacy.dll", "legacy.dll")
        result = assessor.assess(item)
        assert result.level == RiskLevel.RISKY
        assert result.score >= 7

    def test_hkcr_com_object_is_risky(self, assessor):
        item = _make_registry_item(r"HKCR\CLSID\{DEAD-BEEF-1234}")
        result = assessor.assess(item)
        assert result.level == RiskLevel.RISKY
        assert result.score >= 7

    def test_hkcu_user_pref_is_safe(self, assessor):
        item = _make_registry_item(r"HKCU\Software\OldApp\Preferences")
        result = assessor.assess(item)
        assert result.level == RiskLevel.SAFE
        assert result.score <= 3

    def test_appdata_config_is_caution_or_safe(self, assessor):
        item = _make_file_item(r"C:\Users\User\AppData\Roaming\OldApp\config.ini", "config.ini")
        result = assessor.assess(item)
        assert result.level in (RiskLevel.SAFE, RiskLevel.CAUTION)

    def test_program_files_shared_dll_is_risky(self, assessor):
        item = _make_file_item(r"C:\Program Files\Common Files\OldApp\shared.dll", "shared.dll")
        result = assessor.assess(item)
        assert result.level == RiskLevel.RISKY
        assert result.score >= 7

    def test_assess_always_returns_reasons(self, assessor):
        item = _make_file_item(r"D:\SomeRandomPath\file.xyz")
        result = assessor.assess(item)
        assert isinstance(result.reasons, list)
        assert len(result.reasons) > 0

    def test_assess_returns_valid_risk_level(self, assessor):
        item = _make_file_item(r"C:\Temp\test.log")
        result = assessor.assess(item)
        assert result.level in (RiskLevel.SAFE, RiskLevel.CAUTION, RiskLevel.RISKY)

    def test_temp_file_lower_risk_than_system32(self, assessor):
        """Metamorphic property: Temp dosyaları System32'den düşük risk almalı."""
        temp_item = _make_file_item(r"C:\Users\User\AppData\Local\Temp\junk.tmp", "junk.tmp")
        sys_item = _make_file_item(r"C:\Windows\System32\legacy.dll", "legacy.dll")
        temp_result = assessor.assess(temp_item)
        sys_result = assessor.assess(sys_item)
        assert temp_result.score <= sys_result.score
