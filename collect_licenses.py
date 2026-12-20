"""Collect redistributable notices for the local Windows build, without absolute paths."""
import json
from importlib.metadata import distributions
from pathlib import Path
from shutil import copyfile
import sys
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parent


def notice(name):
    return name.lower().startswith(("license", "licence", "copying", "notice", "third-party-notices", "thirdpartynotices"))


def collect(output):
    docs = output / "licenses"
    docs.mkdir(exist_ok=True)
    for name in ["LICENSE", "THIRD_PARTY_NOTICES.md"]:
        copyfile(ROOT / name, output / name)
    copyfile(Path(sys.base_prefix) / "LICENSE.txt", docs / "Python.txt")
    for package in distributions():
        if package.name.lower() in {"pip", "wheel"}:
            continue
        for index, file in enumerate(package.files or []):
            if notice(file.name) and ".dist-info/" in str(file):
                copyfile(package.locate_file(file), docs / f"{package.name}-{package.version}-{index}.txt")

    assets = json.loads((ROOT / "Desktop/obj/project.assets.json").read_text(encoding="utf-8-sig"))
    roots = [Path(p) for p in assets["packageFolders"]]
    packages = {v["path"] for v in assets["libraries"].values() if v["type"] == "package"}
    version = ElementTree.parse(ROOT / "Desktop/Artakalan.Desktop.csproj").findtext(".//RuntimeFrameworkVersion")
    for runtime in ("netcore", "windowsdesktop"):
        packages.add(f"microsoft.{runtime}.app.runtime.win-x64/{version}")
    for name in sorted(packages):
        folder = next((p / name for p in roots if (p / name).is_dir()), None)
        if folder is None:
            raise FileNotFoundError(name)
        for file in folder.iterdir():
            if file.is_file() and notice(file.name):
                copyfile(file, docs / (name.replace("/", "-") + "-" + file.name))

    for key in ["wpf-ui-", "microsoft.windowsdesktop.", "microsoft.netcore.", "httpx-", "pydantic-", "pyinstaller-"]:
        if not any(docs.glob(key + "*")):
            raise RuntimeError("Missing distribution notice for " + key)


if __name__ == "__main__":
    collect(Path(sys.argv[1]))
