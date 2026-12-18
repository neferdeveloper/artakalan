import json
from importlib.metadata import PathDistribution
from pathlib import Path

import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch

import release_notices


def check_dotnet_notices(case, tmp_path):
    output = tmp_path / "publish"
    output.mkdir()
    cache = tmp_path / "packages"
    libraries = {"Artakalan/4.2.1": {}}
    for package, files in release_notices.NUGET_NOTICES.items():
        version = "10.0.7" if package.startswith("runtimepack.") else "4.3.0"
        name = package.removeprefix("runtimepack.")
        libraries[f"{package}/{version}"] = {}
        installed = cache / name.lower() / version
        installed.mkdir(parents=True)
        for file in files:
            (installed / file).write_bytes(f"{name}:{file}\r\n".encode())
    deps = output / "Artakalan.deps.json"
    deps.write_text(json.dumps({"libraries": libraries}), encoding="utf-8")
    release_notices.dotnet_notices(output, cache)
    assert {file.name for file in (output / "licenses" / "nuget").rglob("*") if file.is_file()} == {
        name for names in release_notices.NUGET_NOTICES.values() for name in names
    }
    assert (
        output / "licenses" / "nuget" / "WPF-UI-4.3.0" / "ThirdPartyNotices.txt"
    ).read_bytes() == b"WPF-UI:ThirdPartyNotices.txt\r\n"
    libraries["Unreviewed/1.0"] = {}
    deps.write_text(json.dumps({"libraries": libraries}), encoding="utf-8")
    with case.assertRaisesRegex(RuntimeError, "Unreviewed/1.0"):
        release_notices.dotnet_notices(output, cache)


def check_wheel_notices(case, tmp_path):
    distributions = []
    collected = []
    for name in ("pydantic", "pydantic_core", "httpx", "certifi", "unbundled"):
        dist_info = tmp_path / f"{name}-1.0.dist-info"
        dist_info.mkdir()
        (dist_info / "METADATA").write_text(f"Name: {name}\nVersion: 1.0\n", encoding="utf-8")
        license = dist_info / "licenses" / "LICENSE"
        license.parent.mkdir()
        license.write_text(f"copyright {name}", encoding="utf-8")
        module = tmp_path / f"{name}.py"
        module.write_text("", encoding="utf-8")
        (dist_info / "RECORD").write_text(
            f"{module.name},,\n{dist_info.name}/licenses/LICENSE,,\n",
            encoding="utf-8",
        )
        if name == "pydantic":
            nested = Path("pydantic") / "_vendor" / "other-1.0.dist-info" / "LICENSE.txt"
            (tmp_path / nested).parent.mkdir(parents=True)
            (tmp_path / nested).write_text("vendored license", encoding="utf-8")
            with (dist_info / "RECORD").open("a", encoding="utf-8") as record:
                record.write(f"{nested.as_posix()},,\n")
        distributions.append(PathDistribution(dist_info))
        if name != "unbundled":
            collected.append((name, str(module), "PYMODULE"))
    (tmp_path / "LICENSE.txt").write_text("Python's Windows license", encoding="utf-8")
    with (
        patch.object(release_notices, "distributions", return_value=distributions),
        patch.object(release_notices.sys, "base_prefix", str(tmp_path)),
    ):
        result = release_notices.wheel_notices((collected,))
        assert len(result) == 6
        assert any(dest.endswith('other-1.0.dist-info') for _, dest in result)
        assert all("unbundled" not in path for path, _ in result)
        assert str(Path("licenses") / "python-wheels" / "certifi-1.0" / "licenses") in {
            dest for _, dest in result
        }
        (tmp_path / "httpx-1.0.dist-info" / "licenses" / "LICENSE").unlink()
        with case.assertRaisesRegex(RuntimeError, "httpx"):
            release_notices.wheel_notices((collected,))



class ReleaseNoticeTests(unittest.TestCase):
    def test_dotnet_notices(self):
        with TemporaryDirectory() as tmp:
            check_dotnet_notices(self, Path(tmp))

    def test_python_wheel_notices(self):
        with TemporaryDirectory() as tmp:
            check_wheel_notices(self, Path(tmp))
