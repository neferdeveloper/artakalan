"""Read-only Windows ownership evidence. Never executes inspected binaries."""
import base64
import ctypes
from ctypes import wintypes
import json
import ntpath
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

try:
    import winreg
except ImportError:
    winreg = None


def normalized(value):
    return ntpath.normcase(ntpath.normpath(os.path.expandvars(value.strip().strip('"'))))


def within(path, root):
    return bool(root) and (normalized(path) == normalized(root) or normalized(path).startswith(normalized(root).rstrip("\\") + "\\"))


def executable_path(value):
    value = os.path.expandvars(value.strip())
    match = re.match(r'^"([^"]+\.(?:exe|dll))"|^(.+?\.(?:exe|dll))(?=,|\s|$)', value, re.I)
    return (match.group(1) or match.group(2)) if match else None


@dataclass
class InstalledApp:
    name: str
    company: str = ""
    location: str = ""
    executable: str = ""
    key: str = ""


class WindowsEvidence:
    def __init__(self):
        self.apps = []
        self.cache = {}
        self.signature_budget = 32
        self.inventory_errors = []

    def refresh(self):
        self.apps = []
        self.cache.clear()
        self.signature_budget = 32
        self.inventory_errors = []
        if winreg is None:
            return
        seen = set()
        for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
                for branch in (r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall", r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"):
                    try:
                        with winreg.OpenKey(hive, branch, 0, winreg.KEY_READ | view) as parent:
                            for i in range(winreg.QueryInfoKey(parent)[0]):
                                try:
                                    child = winreg.EnumKey(parent, i)
                                    with winreg.OpenKey(parent, child) as key:
                                        def read(name):
                                            try:
                                                val = winreg.QueryValueEx(key, name)[0]
                                                return val.strip() if isinstance(val, str) else ""
                                            except OSError:
                                                return ""
                                        name = read("DisplayName")
                                        exe = executable_path(read("DisplayIcon")) or ""
                                        if branch.endswith("App Paths"):
                                            exe = executable_path(read("")) or ""
                                            name = child
                                        if not name:
                                            continue
                                        app = InstalledApp(name, read("Publisher"), read("InstallLocation"), exe, child)
                                        token = (app.name, app.location, app.executable)
                                        if token not in seen:
                                            seen.add(token)
                                            self.apps.append(app)
                                except OSError:
                                    continue
                    except FileNotFoundError:
                        pass
                    except OSError as exc:
                        self.inventory_errors.append(str(exc))

    def installed_match(self, path, name):
        # Prefer actual path containment over names; publisher alone proves no product.
        for app in sorted(self.apps, key=lambda a: len(a.location), reverse=True):
            root = os.path.expandvars(app.location.strip('"')).rstrip("\\/")
            if root and len(ntpath.basename(root)) > 2 and within(path, root):
                return app, "Kurulum konumu ile eşleşiyor"
            if app.executable and normalized(path) == normalized(app.executable):
                return app, "Kayıtlı çalıştırılabilir dosya ile eşleşiyor"
        folded = re.sub(r"[^\w]", "", name.casefold())
        if len(folded) >= 4:
            for app in self.apps:
                if folded in {re.sub(r"[^\w]", "", app.name.casefold()), app.key.casefold()}:
                    return app, "Yüklü uygulama adı / ürün kodu ile tam eşleşme"
        return None

    def registry_references(self, path):
        if winreg is None:
            return [], []
        prefix, _, branch = path.partition("\\")
        hive = {"HKCU": winreg.HKEY_CURRENT_USER, "HKLM": winreg.HKEY_LOCAL_MACHINE, "HKCR": winreg.HKEY_CLASSES_ROOT}.get(prefix)
        if hive is None:
            return [], []
        refs, labels = [], []
        queue = [(branch, 0)]
        visited = 0
        while queue and visited < 24:
            branch, depth = queue.pop(0)
            visited += 1
            try:
                with winreg.OpenKey(hive, branch) as key:
                    children, values, _ = winreg.QueryInfoKey(key)
                    for i in range(min(values, 40)):
                        label, val, _ = winreg.EnumValue(key, i)
                        if isinstance(val, str):
                            exe = executable_path(val)
                            if exe and exe not in refs:
                                refs.append(exe)
                            if label.lower() in {"publisher", "displayname", "productname", "companyname"}:
                                labels.append((label, val[:240]))
                    if depth < 2:
                        for i in range(min(children, 12)):
                            queue.append((branch + "\\" + winreg.EnumKey(key, i), depth + 1))
            except OSError:
                continue
        return refs[:4], labels

    def samples(self, path):
        if os.path.isfile(path):
            return [path] if Path(path).suffix.lower() in {".exe", ".dll"} else []
        found = []
        base_depth = len(Path(path).parts)
        visited = 0
        for root, dirs, files in os.walk(path, followlinks=False):
            visited += 1
            dirs[:] = sorted(d for d in dirs if not is_reparse(os.path.join(root, d)))[:12] if len(Path(root).parts) - base_depth < 2 else []
            for name in sorted(files, key=lambda n: (not n.lower().endswith(".exe"), n.lower())):
                if name.lower().endswith((".exe", ".dll")) and not is_reparse(os.path.join(root, name)):
                    found.append(os.path.join(root, name))
                    if len(found) >= 3:
                        return found
            if visited >= 24:
                break
        return found

    def inspect(self, path):
        try:
            stat = os.stat(path)
            token = (path, stat.st_mtime_ns, stat.st_size)
        except OSError:
            return {}
        if token in self.cache:
            return self.cache[token]
        data = version_info(path)
        if self.signature_budget > 0 and os.name == "nt":
            self.signature_budget -= 1
            # Data travels in the environment; paths never become PowerShell code.
            script = "$OutputEncoding=[Console]::OutputEncoding=[Text.UTF8Encoding]::new(); $s=Get-AuthenticodeSignature -LiteralPath $env:ARTAKALAN_INSPECT_PATH; @{status=[string]$s.Status;subject=[string]$s.SignerCertificate.Subject}|ConvertTo-Json -Compress"
            try:
                result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", base64.b64encode(script.encode("utf-16le")).decode()], env={**os.environ, "ARTAKALAN_INSPECT_PATH": path}, capture_output=True, timeout=5, creationflags=subprocess.CREATE_NO_WINDOW)
                signature = json.loads(result.stdout.decode("utf-8-sig"))
                data["signature_status"] = signature.get("status")
                if signature.get("status") == "Valid":
                    data["signer"] = signature.get("subject")
            except (OSError, subprocess.TimeoutExpired, ValueError):
                data["signature_status"] = "Kontrol edilemedi"
        else:
            data["signature_status"] = "Kontrol edilmedi (tarama sınırı)"
        self.cache[token] = data
        return data


def is_reparse(path):
    try:
        return bool(getattr(os.lstat(path), "st_file_attributes", 0) & 0x400) or os.path.islink(path)
    except OSError:
        return True


def version_info(path):
    if os.name != "nt":
        return {}
    api = ctypes.WinDLL("version", use_last_error=True)
    api.GetFileVersionInfoSizeW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
    api.GetFileVersionInfoSizeW.restype = wintypes.DWORD
    api.GetFileVersionInfoW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
    api.VerQueryValueW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.UINT)]
    size = api.GetFileVersionInfoSizeW(path, None)
    if not size or size > 4 * 1024 * 1024:
        return {}
    buf = ctypes.create_string_buffer(size)
    if not api.GetFileVersionInfoW(path, 0, size, buf):
        return {}
    ptr, length = ctypes.c_void_p(), wintypes.UINT()
    translations = ["040904b0", "040904e4"]
    if api.VerQueryValueW(buf, r"\VarFileInfo\Translation", ctypes.byref(ptr), ctypes.byref(length)):
        words = ctypes.cast(ptr, ctypes.POINTER(wintypes.WORD))
        translations = [f"{words[i]:04x}{words[i+1]:04x}" for i in range(0, min(length.value // 2, 32) - 1, 2)] + translations
    data = {}
    for field in ("CompanyName", "ProductName", "FileDescription", "OriginalFilename"):
        for translation in translations:
            if api.VerQueryValueW(buf, f"\\StringFileInfo\\{translation}\\{field}", ctypes.byref(ptr), ctypes.byref(length)) and length.value:
                data[field] = ctypes.wstring_at(ptr, length.value).rstrip("\x00")[:500]
                break
    return data
