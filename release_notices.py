"""Assemble notices from the same inputs that were used to build a release."""
import argparse
from importlib.metadata import distributions
import json
import os
from pathlib import Path
from shutil import copyfile
import sys


def existing_nonempty(path):
    if not path.is_file() or not path.stat().st_size:
        raise RuntimeError(f"Missing or empty release notice: {path}")
    return path


def wheel_notices(tocs):
    """Return PyInstaller data declarations for licenses of collected wheel files."""
    collected = {
        os.path.normcase(os.path.abspath(source))
        for toc in tocs for _, source, _ in toc if source
    }
    result = []
    bundled_wheels = {}
    for wheel in distributions():
        files = wheel.files or ()
        if not any(os.path.normcase(os.path.abspath(wheel.locate_file(file))) in collected for file in files):
            continue
        name = wheel.metadata["Name"]
        found = []
        for file in files:
            parts = file.parts
            for index, part in enumerate(parts[:-1]):
                if not part.endswith((".dist-info", ".egg-info")):
                    continue
                if parts[index + 1].lower() == "licenses" or file.name.lower().startswith(
                    ("license", "copying", "notice", "thirdpartynotices")
                ):
                    # Keep nested metadata paths intact for vendored dependencies.
                    copied_parts = parts[1:] if index == 0 else parts
                    source = existing_nonempty(Path(wheel.locate_file(file)))
                    dest = Path("licenses", "python-wheels", f"{name}-{wheel.version}", *copied_parts[:-1])
                    result.append((str(source), str(dest)))
                    found.append(str(Path(*copied_parts)))
                break
        if not found:
            raise RuntimeError(f"No installed license files found for bundled wheel: {name} {wheel.version}")
        bundled_wheels[name.lower().replace("_", "-")] = wheel.version
    for required in ("pydantic", "pydantic-core", "httpx", "certifi"):
        if required not in bundled_wheels:
            raise RuntimeError(f"Expected bundled wheel not identified: {required}")

    # CPython's Windows installer includes notices for its embedded libraries;
    # do not substitute the shorter source-only LICENSE for this file.
    runtime = Path(sys.base_prefix)
    notice = existing_nonempty(runtime / "LICENSE.txt")
    result.append((str(notice), str(Path("licenses") / f"CPython-{sys.version.split()[0]}-Windows")))
    return result


# Names and paths as shipped in the official NuGet archives. If a tag changes
# the dependency graph, review newly shipped packages instead of silently
# labelling them with the application's own MIT license.
NUGET_NOTICES = {
    "runtimepack.Microsoft.NETCore.App.Runtime.win-x64": ("LICENSE.TXT", "THIRD-PARTY-NOTICES.TXT"),
    "runtimepack.Microsoft.WindowsDesktop.App.Runtime.win-x64": ("LICENSE",),
    "WPF-UI": ("LICENSE.md", "ThirdPartyNotices.txt"),
    "WPF-UI.Abstractions": ("LICENSE.md", "ThirdPartyNotices.txt"),
}


def dotnet_notices(output, package_cache):
    metadata = json.loads((output / "Artakalan.deps.json").read_text(encoding="utf-8-sig"))
    found = set()
    for reference in metadata["libraries"]:
        package, version = reference.split("/", 1)
        if package == "Artakalan":
            continue
        if package not in NUGET_NOTICES:
            raise RuntimeError(f"Review third-party notices for new NuGet package: {reference}")
        dest = output / "licenses" / "nuget" / f"{package.removeprefix('runtimepack.')}-{version}"
        dest.mkdir(parents=True, exist_ok=True)
        installed = package_cache / package.removeprefix("runtimepack.").lower() / version
        for file in NUGET_NOTICES[package]:
            copyfile(existing_nonempty(installed / file), dest / file)
        found.add(package)
    if found != set(NUGET_NOTICES):
        raise RuntimeError(f"Missing expected NuGet packages: {sorted(set(NUGET_NOTICES) - found)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("package_cache", type=Path)
    args = parser.parse_args()
    dotnet_notices(args.output, args.package_cache)
