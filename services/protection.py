"""Single source for registry keys and folders the application must never remove."""
import os

from services.paths import APP_DIR, DATA_DIR, RESOURCE_DIR
from services.windows_evidence import within
from services import backup_integrity

# These names are protected at any depth below Software.
_PROTECTED_ANYWHERE = frozenset({"microsoft", "classes", "policies", "registeredapplications", "clients"})
# Shared Windows/driver/runtime branches. They have no uninstall entry of their own, so
# "not in the installed list" says nothing about them.
_PROTECTED_TOP_LEVEL = frozenset({
    "odbc", "khronos", "openssh", "asio", "dotnet", "oem", "partner", "windows",
    "defaultuserenvironment", "intel", "nvidia corporation", "amd",
})
SYSTEM_REGISTRY_KEYS = _PROTECTED_ANYWHERE | _PROTECTED_TOP_LEVEL | {"wow6432node"}

OWN_FOLDERS = tuple(dict.fromkeys(str(path) for path in (
    RESOURCE_DIR, APP_DIR, DATA_DIR,
    os.path.join(os.environ.get("LOCALAPPDATA", str(APP_DIR)), "ArtakalanSilici"),
)))


def is_system_registry_path(path: str) -> bool:
    """True for anything outside HKxx\\Software\\<app>, and for shared system branches."""
    parts = path.casefold().rstrip("\\").split("\\")
    if len(parts) < 3 or parts[1] != "software" or parts[-1] == "wow6432node":
        return True
    names = parts[3:] if parts[2] == "wow6432node" else parts[2:]
    return any(name in _PROTECTED_ANYWHERE for name in names) or names[0] in _PROTECTED_TOP_LEVEL


def is_own_folder(path: str) -> bool:
    """True when the path is inside the application's folders or contains one of them."""
    own_folders = list(OWN_FOLDERS)
    if os.name == "nt":
        try:
            own_folders.append(str(backup_integrity.state_path()))
        except OSError:
            pass
    return any(within(path, own) or within(own, path) for own in own_folders)
