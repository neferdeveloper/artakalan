"""Integrity for local privileged backup restores.

The HMAC key is machine-local, admin-only and not part of the backup archive.
A legacy unsigned archive is data to recover manually, not an executable plan.
"""
import ctypes
from ctypes import wintypes
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import stat

from services.windows_evidence import is_reparse

_STATE_NAME = "Artakalan-Backup-Integrity-v1"
_REGISTRY_HIVES = {
    "hkcu": "hkey_current_user", "hkey_current_user": "hkey_current_user",
    "hklm": "hkey_local_machine", "hkey_local_machine": "hkey_local_machine",
}


def refuse_reparse(path, *, tree=False):
    """Reject links, junctions and special files, including ancestor components."""
    path = Path(os.path.abspath(path))
    for child in (path, *path.parents):
        if os.path.lexists(child) and is_reparse(str(child)):
            raise PermissionError("Bağlantı/junction içeren yedek yolu")
    if tree and path.is_dir():
        for parent, dirs, files in os.walk(path, followlinks=False):
            for name in dirs + files:
                child = Path(parent, name)
                mode = child.lstat().st_mode
                if is_reparse(str(child)) or not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
                    raise PermissionError("Bağlantı veya özel dosya içeren yedek")
    elif tree and path.exists() and not path.is_file():
        raise PermissionError("Geçersiz yedek dosyası")


def state_path():
    """Use the Windows-known protected Common Program Files, not mutable env vars."""
    if os.name != "nt":
        raise PermissionError("Yedek bütünlüğü için Windows yönetici yetkisi gerekli")
    root = ctypes.create_unicode_buffer(32768)
    if ctypes.windll.shell32.SHGetFolderPathW(None, 0x2B, None, 0, root) != 0:
        raise OSError("Güvenli yedek anahtarı konumu bulunamadı")
    return Path(root.value) / _STATE_NAME


def state_dir(create=False):
    """Only Administrators and SYSTEM may own/access the persistent local key."""
    path = state_path()
    refuse_reparse(path)
    if not ctypes.windll.shell32.IsUserAnAdmin():
        raise PermissionError("Güvenli yedek için yönetici yetkisi gerekli")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p]
    advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL

    class SecurityAttributes(ctypes.Structure):
        _fields_ = [("nLength", wintypes.DWORD), ("lpSecurityDescriptor", ctypes.c_void_p),
                    ("bInheritHandle", wintypes.BOOL)]

    if create and not path.exists():
        sd = ctypes.c_void_p()
        # Administrator owner, protected DACL and admin/system-only inherited access.
        if not advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW(
                "O:BAD:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)", 1, ctypes.byref(sd), None):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            attrs = SecurityAttributes(ctypes.sizeof(SecurityAttributes), sd, False)
            kernel.CreateDirectoryW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(SecurityAttributes)]
            kernel.CreateDirectoryW.restype = wintypes.BOOL
            if not kernel.CreateDirectoryW(str(path), ctypes.byref(attrs)):
                code = ctypes.get_last_error()
                if code != 183:  # concurrent creator; verify its actual ACL below
                    raise ctypes.WinError(code)
        finally:
            kernel.LocalFree(sd)
    refuse_reparse(path)
    if not path.is_dir():
        raise FileNotFoundError("Güvenli yedek anahtarı bulunamadı")

    _verify_acl(path, directory=True)
    return path


def _verify_acl(path, *, directory):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    advapi.GetNamedSecurityInfoW.argtypes = [
        wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    advapi.GetNamedSecurityInfoW.restype = wintypes.DWORD
    advapi.ConvertSecurityDescriptorToStringSecurityDescriptorW.argtypes = [
        ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p]
    advapi.ConvertSecurityDescriptorToStringSecurityDescriptorW.restype = wintypes.BOOL
    sd, sddl = ctypes.c_void_p(), ctypes.c_void_p()
    rc = advapi.GetNamedSecurityInfoW(str(path), 1, 5, None, None, None, None, ctypes.byref(sd))
    if rc:
        raise ctypes.WinError(rc)
    try:
        if not advapi.ConvertSecurityDescriptorToStringSecurityDescriptorW(
                sd, 1, 5, ctypes.byref(sddl), None):
            raise ctypes.WinError(ctypes.get_last_error())
        value = ctypes.wstring_at(sddl)
        owner, _, dacl = value.partition("D:")
        flags = dacl.split("(", 1)[0]
        entries = re.findall(r"\([^)]*\)", dacl)
        inheritance = "OICI" if directory else ""
        expected = {f"(A;{inheritance};FA;;;SY)", f"(A;{inheritance};FA;;;BA)"}
        if (owner not in {"O:BA", "O:S-1-5-32-544"} or "P" not in flags
                or len(entries) != 2 or set(entries) != expected):
            raise PermissionError("Yedek anahtarının erişim izinleri güvenli değil")
    finally:
        if sddl:
            kernel.LocalFree(sddl)
        kernel.LocalFree(sd)


def integrity_key(create=False):
    path = state_dir(create) / "key.bin"
    refuse_reparse(path)
    if create and not path.exists():
        import msvcrt
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        advapi = ctypes.WinDLL("advapi32", use_last_error=True)
        kernel.LocalFree.argtypes = [ctypes.c_void_p]
        kernel.LocalFree.restype = ctypes.c_void_p
        advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
            wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p]
        advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL

        class SecurityAttributes(ctypes.Structure):
            _fields_ = [("nLength", wintypes.DWORD), ("lpSecurityDescriptor", ctypes.c_void_p),
                        ("bInheritHandle", wintypes.BOOL)]

        sd = ctypes.c_void_p()
        if not advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW(
                "O:BAD:P(A;;FA;;;SY)(A;;FA;;;BA)", 1, ctypes.byref(sd), None):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            attrs = SecurityAttributes(ctypes.sizeof(SecurityAttributes), sd, False)
            kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                ctypes.POINTER(SecurityAttributes), wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
            kernel.CreateFileW.restype = wintypes.HANDLE
            handle = kernel.CreateFileW(str(path), 0x40000000, 0, ctypes.byref(attrs), 1, 0x80, None)
            if handle == ctypes.c_void_p(-1).value:
                err = ctypes.get_last_error()
                if err not in {80, 183}:
                    raise ctypes.WinError(err)
            else:
                fd = msvcrt.open_osfhandle(handle, os.O_WRONLY | os.O_BINARY)
                with os.fdopen(fd, "wb") as stream:
                    stream.write(secrets.token_bytes(32))
                    stream.flush()
                    os.fsync(stream.fileno())
        finally:
            kernel.LocalFree(sd)
    refuse_reparse(path)
    _verify_acl(path, directory=False)
    with path.open("rb") as stream:
        key = stream.read(33)
    if len(key) != 32:
        raise PermissionError("Yedek bütünlük anahtarı geçersiz")
    return key


def manifest_mac(manifest, key):
    unsigned = {k: v for k, v in manifest.items() if k != "integrity"}
    data = json.dumps(unsigned, sort_keys=True, ensure_ascii=False, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")
    return hmac.new(key, data, hashlib.sha256).hexdigest()


def verify_manifest(manifest, backup_id, key):
    if manifest.get("backup_id") != backup_id or manifest.get("integrity_version") != 1:
        raise PermissionError("Eski veya farklı yedek: otomatik geri yükleme güvenli değil")
    supplied = manifest.get("integrity")
    if not isinstance(supplied, str) or not hmac.compare_digest(supplied, manifest_mac(manifest, key)):
        raise PermissionError("Yedek bildirimi değiştirilmiş; geri yükleme durduruldu")


def payload_digest(path):
    """Authenticate regular-file bytes plus complete relative tree shape, including empty dirs."""
    refuse_reparse(path, tree=True)
    root = Path(path)
    digest = hashlib.sha256()

    def visit(child, rel):
        if is_reparse(str(child)):
            raise PermissionError("Bağlantı içeren yedek")
        mode = child.lstat().st_mode
        if stat.S_ISDIR(mode):
            digest.update(json.dumps(["dir", rel], ensure_ascii=False).encode("utf-8") + b"\n")
            for entry in sorted(child.iterdir(), key=lambda x: x.name):
                visit(entry, rel + "/" + entry.name)
        elif stat.S_ISREG(mode):
            file_hash = hashlib.sha256()
            size = 0
            with child.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    file_hash.update(chunk)
                    size += len(chunk)
            digest.update(json.dumps(["file", rel, size, file_hash.hexdigest()],
                                     ensure_ascii=False).encode("utf-8") + b"\n")
        else:
            raise PermissionError("Yedek içerisinde özel dosya var")

    visit(root, "")
    return digest.hexdigest()


def canonical_registry_path(path):
    if not isinstance(path, str) or not path or re.search(r"[\x00-\x1f\[\]]", path):
        raise PermissionError("Geçersiz kayıt defteri yolu")
    parts = path.split("\\")
    hive = _REGISTRY_HIVES.get(parts[0].casefold())
    if not hive or len(parts) < 3 or any(not p or p != p.strip() for p in parts):
        raise PermissionError("Geçersiz kayıt defteri dalı")
    return "\\".join([hive, *parts[1:]]).casefold()


def validate_registry_payload(data, target, is_system_path):
    """Only a normal reg.exe export rooted in the signed, non-system app branch."""
    canonical = canonical_registry_path(target)
    if is_system_path(canonical):
        raise PermissionError("Sistem kayıt defteri dalı geri yüklenemez")
    # Native reg.exe writes UTF-16LE with BOM. Reject ambiguous encodings.
    if not data.startswith(b"\xff\xfe"):
        raise PermissionError("Geçersiz kayıt defteri yedeği kodlaması")
    lines = data.decode("utf-16").splitlines()
    if not lines or lines[0] != "Windows Registry Editor Version 5.00":
        raise PermissionError("Geçersiz kayıt defteri yedeği başlığı")
    found = False
    for raw in lines[1:]:
        line = raw.strip()
        if not line or line.startswith(";"):
            continue
        if line.startswith("["):
            if not line.endswith("]") or line.startswith("[-"):
                raise PermissionError("Silme veya geçersiz kayıt defteri komutu")
            branch = canonical_registry_path(line[1:-1])
            if (branch != canonical and not branch.startswith(canonical + "\\")) or is_system_path(branch):
                raise PermissionError("Yedek izin verilen uygulama dalı dışında")
            found = True
        elif not found or re.match(r'^(?:@|".*")\s*=\s*-\s*$', line):
            raise PermissionError("Geçersiz veya silme içeren kayıt defteri yedeği")
    if not found:
        raise PermissionError("Kayıt defteri yedeği boş")


def reg_executable():
    if os.name != "nt":
        return "reg.exe"  # only used by mock tests off Windows
    directory = ctypes.create_unicode_buffer(32768)
    length = ctypes.windll.kernel32.GetSystemDirectoryW(directory, len(directory))
    if not 0 < length < len(directory):
        raise OSError("Windows kayıt defteri aracı bulunamadı")
    return str(Path(directory.value) / "reg.exe")
