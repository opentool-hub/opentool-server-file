#!/usr/bin/env python3
from __future__ import annotations

import argparse
import os
import pathlib
import shutil
import subprocess
import sys


ROOT = pathlib.Path(__file__).resolve().parents[1]
RECOLL_SOURCE = ROOT / "vendor" / "recoll" / "src"
WORK_ROOT = ROOT / "build" / "recoll-windows-source"
STAGED_SOURCE = WORK_ROOT / "recoll" / "src"
NATIVE_BUILD = ROOT / "build" / "recoll-windows-native"
EXTENSION_BUILD = ROOT / "build" / "recoll-windows-extension"
RUNTIME = ROOT / "build" / "recoll-runtime-windows"
EXTENSION_PROJECT = ROOT / "tool" / "recoll_windows_extension"


def run(args: list[str | os.PathLike[str]], *, cwd: pathlib.Path = ROOT) -> None:
    subprocess.run([str(arg) for arg in args], cwd=cwd, check=True)


def qmake_value(path: pathlib.Path) -> str:
    return str(path.resolve()).replace("\\", "/")


def copy_recoll_source() -> None:
    shutil.rmtree(WORK_ROOT, ignore_errors=True)
    WORK_ROOT.mkdir(parents=True)
    shutil.copytree(
        RECOLL_SOURCE,
        STAGED_SOURCE,
        ignore=shutil.ignore_patterns(".git", "__pycache__", "build"),
    )
    config = (STAGED_SOURCE / "common" / "autoconfig-win.h").read_text(
        encoding="utf-8"
    )
    config = config.replace("#define ENABLE_LIBMAGIC 1", "#undef ENABLE_LIBMAGIC")
    config = config.replace("#define RCL_USE_ASPELL 1", "#undef RCL_USE_ASPELL")
    (STAGED_SOURCE / "common" / "autoconfig.h").write_text(config, encoding="utf-8")


def build_librecoll(qmake: pathlib.Path, vcpkg_prefix: pathlib.Path) -> pathlib.Path:
    build_dir = NATIVE_BUILD / "recoll"
    build_dir.mkdir(parents=True)
    run(
        [
            qmake,
            STAGED_SOURCE / "qmake" / "librecoll.pro",
            "-spec",
            "win32-msvc",
            "CONFIG+=release",
            "CONFIG-=debug",
            f"INCLUDEPATH+={qmake_value(vcpkg_prefix / 'include')}",
            f"INCLUDEPATH+={qmake_value(vcpkg_prefix / 'include' / 'libxml2')}",
            "DEFINES+=LIBXML_STATIC",
            "DEFINES+=LIBXSLT_STATIC",
        ],
        cwd=build_dir,
    )
    run(["nmake", "/NOLOGO"], cwd=build_dir)
    candidates = sorted(build_dir.rglob("recoll.lib"))
    candidates.extend(sorted(build_dir.rglob("librecoll.lib")))
    if not candidates:
        raise SystemExit(f"ERROR: qmake did not produce recoll.lib under {build_dir}")
    return candidates[0].resolve()


def stage_runtime_data() -> None:
    shutil.rmtree(RUNTIME, ignore_errors=True)
    share = RUNTIME / "Share"
    examples = share / "examples"
    filters = share / "filters"
    images = share / "images"
    shutil.copytree(STAGED_SOURCE / "sampleconf", examples)
    shutil.copytree(STAGED_SOURCE / "filters", filters)
    shutil.copytree(STAGED_SOURCE / "qtgui" / "mtpics", images)
    windows_examples = examples / "windows"
    windows_examples.mkdir(parents=True)
    for name in ("mimeconf", "mimeview", "recoll.conf"):
        shutil.copy2(STAGED_SOURCE / "windows" / name, windows_examples / name)
    python_package = STAGED_SOURCE / "python" / "recoll" / "recoll"
    for name in ("conftree.py", "rclconfig.py"):
        shutil.copy2(python_package / name, filters / name)


def build_extension(
    python: pathlib.Path,
    vcpkg_root: pathlib.Path,
    triplet: str,
    recoll_library: pathlib.Path,
) -> pathlib.Path:
    shutil.rmtree(EXTENSION_BUILD, ignore_errors=True)
    toolchain = vcpkg_root / "scripts" / "buildsystems" / "vcpkg.cmake"
    run(
        [
            "cmake",
            "-S",
            EXTENSION_PROJECT,
            "-B",
            EXTENSION_BUILD,
            "-G",
            "NMake Makefiles",
            "-DCMAKE_BUILD_TYPE=Release",
            f"-DCMAKE_TOOLCHAIN_FILE={toolchain}",
            f"-DVCPKG_TARGET_TRIPLET={triplet}",
            f"-DPython3_EXECUTABLE={python}",
            f"-DRECOLL_SOURCE_DIR={STAGED_SOURCE}",
            f"-DRECOLL_LIBRARY={recoll_library}",
            f"-DRECOLL_DATADIR={RUNTIME / 'Share'}",
        ]
    )
    run(["cmake", "--build", EXTENSION_BUILD, "--parallel"])
    package = EXTENSION_BUILD / "package" / "recoll"
    package.mkdir(parents=True, exist_ok=True)
    for source in (STAGED_SOURCE / "python" / "recoll" / "recoll").glob("*.py"):
        shutil.copy2(source, package / source.name)
    if not any(package.glob("_recoll*.pyd")):
        raise SystemExit(f"ERROR: CMake did not produce _recoll.pyd under {package}")
    return package


def validate_import(python: pathlib.Path, package: pathlib.Path) -> None:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(package.parent)
    env["RECOLL_DATADIR"] = str(RUNTIME / "Share")
    subprocess.run(
        [
            str(python),
            "-c",
            "from recoll import _recoll; assert callable(_recoll.connect); print(_recoll.__file__)",
        ],
        env=env,
        check=True,
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build Recoll's Windows Python SDK from source")
    parser.add_argument("--python", required=True, type=pathlib.Path)
    parser.add_argument("--qmake", required=True, type=pathlib.Path)
    parser.add_argument("--vcpkg-root", required=True, type=pathlib.Path)
    parser.add_argument("--triplet", default="x64-windows-static-md")
    return parser.parse_args()


def main() -> None:
    if os.name != "nt":
        raise SystemExit("ERROR: this helper must run on Windows")
    args = parse_args()
    vcpkg_prefix = args.vcpkg_root / "installed" / args.triplet
    for path in (
        args.python,
        args.qmake,
        vcpkg_prefix / "include" / "xapian.h",
        vcpkg_prefix / "include" / "libxml2",
    ):
        if not path.exists():
            raise SystemExit(f"ERROR: required Windows build input is missing: {path}")
    shutil.rmtree(NATIVE_BUILD, ignore_errors=True)
    NATIVE_BUILD.mkdir(parents=True)
    copy_recoll_source()
    recoll_library = build_librecoll(args.qmake, vcpkg_prefix)
    stage_runtime_data()
    package = build_extension(
        args.python,
        args.vcpkg_root,
        args.triplet,
        recoll_library,
    )
    validate_import(args.python, package)
    print(f"Recoll Windows package: {package}")
    print(f"Recoll Windows runtime: {RUNTIME}")


if __name__ == "__main__":
    main()
