#!/usr/bin/env python3
from __future__ import annotations

import fnmatch
import json
import os
import pathlib
import platform
import shutil
import subprocess
import sys
import venv
import zipfile


ROOT = pathlib.Path(__file__).resolve().parents[1]
VENV_DIR_VALUE = pathlib.Path(os.environ.get("OTS_BUILD_VENV", ".venv"))
VENV_DIR = VENV_DIR_VALUE if VENV_DIR_VALUE.is_absolute() else ROOT / VENV_DIR_VALUE
RECOLL_REPOSITORY_ROOT = ROOT / "vendor" / "recoll"
RECOLL_SOURCE_ROOT = RECOLL_REPOSITORY_ROOT / "src"
RECOLL_SOURCE_MANIFEST = ROOT / "vendor" / "recoll-source.json"
RECOLL_STAGE_SOURCE = ROOT / "build" / "recoll-source-standalone"
RECOLL_BUILD_DIR = ROOT / "build" / "recoll-native-standalone"
RECOLL_RUNTIME_DIR = ROOT / "build" / "recoll-runtime-standalone"
PYINSTALLER_SPEC_DIR = ROOT / "build" / "pyinstaller-spec"
_BUILD_LOCK_HANDLE = None


def acquire_build_lock() -> None:
    global _BUILD_LOCK_HANDLE
    lock_path = ROOT / "build" / ".standalone-build.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    handle = lock_path.open("a+b")
    handle.seek(0)
    if handle.read(1) == b"":
        handle.write(b"0")
        handle.flush()
    handle.seek(0)
    try:
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as error:
        handle.close()
        raise SystemExit(
            "ERROR: another standalone build is already using the build directory."
        ) from error
    _BUILD_LOCK_HANDLE = handle


def venv_python() -> pathlib.Path:
    if os.name == "nt":
        return VENV_DIR / "Scripts" / "python.exe"
    return VENV_DIR / "bin" / "python"


def run(
    args: list[str | os.PathLike[str]],
    *,
    cwd: pathlib.Path = ROOT,
    env: dict[str, str] | None = None,
) -> None:
    subprocess.run([str(arg) for arg in args], cwd=cwd, env=env, check=True)


def quiet_run(
    args: list[str | os.PathLike[str]],
    *,
    cwd: pathlib.Path = ROOT,
    env: dict[str, str] | None = None,
) -> None:
    subprocess.run(
        [str(arg) for arg in args],
        cwd=cwd,
        env=env,
        stdout=subprocess.DEVNULL,
        check=True,
    )


def create_venv_if_needed(python: pathlib.Path) -> None:
    if python.exists():
        return
    venv.EnvBuilder(with_pip=True).create(VENV_DIR)


def require_command(name: str, *, env: dict[str, str] | None = None) -> str:
    path = shutil.which(name, path=(env or os.environ).get("PATH"))
    if path:
        return path
    raise SystemExit(
        f"ERROR: required build command is missing: {name}. "
        "Run the platform build_standalone script first."
    )


def locate_ripgrep() -> pathlib.Path | None:
    configured = os.environ.get("OTS_RIPGREP_PATH")
    found = configured or shutil.which("rg")
    if not found:
        if sys.platform == "darwin":
            raise SystemExit("ERROR: ripgrep is required for macOS standalone builds. Install `rg` or set OTS_RIPGREP_PATH.")
        return None
    binary = pathlib.Path(found).expanduser().resolve()
    if not binary.is_file():
        raise SystemExit(f"ERROR: ripgrep executable does not exist: {binary}")
    result = subprocess.run(
        [str(binary), "--version"], text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE
    )
    first_line = result.stdout.splitlines()[0] if result.stdout.splitlines() else ""
    if result.returncode != 0 or not first_line.startswith("ripgrep "):
        raise SystemExit(f"ERROR: configured executable is not ripgrep: {binary}")
    print(f"Bundling {first_line} from: {binary}")

    if sys.platform == "darwin":
        target_arch = platform.machine().lower()
        if target_arch == "aarch64":
            target_arch = "arm64"
        arch_result = subprocess.run(
            ["lipo", "-archs", str(binary)],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        if arch_result.returncode != 0:
            raise SystemExit(f"ERROR: could not inspect ripgrep architecture: {binary}")
        supported_arches = arch_result.stdout.split()
        if target_arch not in supported_arches:
            raise SystemExit(
                f"ERROR: ripgrep architecture {supported_arches} does not match build host {target_arch}."
            )
    return binary


def create_macos_ots(
    *,
    executable: pathlib.Path,
    notices: pathlib.Path,
    output: pathlib.Path,
    name: str,
    tag: str,
    cpu_arch: str,
) -> None:
    if not executable.is_file():
        raise FileNotFoundError(executable)
    manifest = {
        "name": name,
        "tag": tag,
        "os": "macos",
        "cpuArch": cpu_arch,
        "build": {"args": {}, "runs": []},
        "run": {
            "envs": {},
            "workdir": "build",
            "entrypoint": f"./{executable.name}",
            "cmds": [],
        },
    }
    with zipfile.ZipFile(
        output,
        mode="w",
        compression=zipfile.ZIP_DEFLATED,
        compresslevel=6,
    ) as archive:
        archive.writestr(
            "Opentoolfile.json",
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        )
        for path in sorted(executable.parent.rglob("*")):
            if path.is_file():
                archive.write(path, arcname=f"build/{path.relative_to(executable.parent)}")
        archive.write(notices, arcname="build/THIRD_PARTY_NOTICES.md")


def brew_prefix(formula: str) -> pathlib.Path | None:
    brew = shutil.which("brew")
    if not brew:
        return None
    result = subprocess.run(
        [brew, "--prefix", formula],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    if result.returncode != 0:
        return None
    prefix = pathlib.Path(result.stdout.strip())
    return prefix if prefix.is_dir() else None


def prepend_path(env: dict[str, str], key: str, paths: list[pathlib.Path]) -> None:
    values = [str(path) for path in paths if path.is_dir()]
    current = env.get(key)
    if current:
        values.append(current)
    if values:
        env[key] = os.pathsep.join(values)


def recoll_build_env(python: pathlib.Path) -> dict[str, str]:
    env = os.environ.copy()
    prepend_path(env, "PATH", [python.parent])

    if sys.platform == "darwin":
        prefixes = {
            name: brew_prefix(name)
            for name in ("libiconv", "libxslt", "libxml2", "xapian")
        }
        dependency_prefixes = [prefix for prefix in prefixes.values() if prefix]
        prepend_path(
            env,
            "PKG_CONFIG_PATH",
            [prefix / "lib" / "pkgconfig" for prefix in dependency_prefixes],
        )
        prepend_path(env, "PATH", [prefix / "bin" for prefix in dependency_prefixes])
        env["LDFLAGS"] = " ".join(
            [
                *(f"-L{prefix / 'lib'}" for prefix in dependency_prefixes),
                "-framework CoreFoundation",
                "-framework IOKit",
                env.get("LDFLAGS", ""),
            ]
        ).strip()
        env["CPPFLAGS"] = " ".join(
            [*(f"-I{prefix / 'include'}" for prefix in dependency_prefixes), env.get("CPPFLAGS", "")]
        ).strip()
    return env


def validate_recoll_source() -> dict[str, str]:
    required = (
        RECOLL_SOURCE_ROOT / "meson.build",
        RECOLL_SOURCE_ROOT / "meson_options.txt",
        RECOLL_SOURCE_ROOT / "RECOLL-VERSION.txt",
        RECOLL_SOURCE_ROOT / "python" / "recoll" / "pyrecoll.cpp",
        RECOLL_SOURCE_ROOT / "python" / "recoll" / "meson.build",
        RECOLL_SOURCE_ROOT / "qmake" / "librecoll.pro",
        RECOLL_SOURCE_ROOT / "common" / "autoconfig-win.h",
    )
    missing = [path for path in required if not path.is_file()]
    if missing:
        details = "\n".join(f"  - {path}" for path in missing)
        raise SystemExit("ERROR: vendored Recoll source is incomplete. Missing:\n" + details)
    if not RECOLL_SOURCE_MANIFEST.is_file():
        raise SystemExit(f"ERROR: Recoll source manifest is missing: {RECOLL_SOURCE_MANIFEST}")
    try:
        manifest = json.loads(RECOLL_SOURCE_MANIFEST.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise SystemExit(f"ERROR: invalid Recoll source manifest: {error}") from error

    expected_version = str(manifest.get("version", "")).strip()
    expected_revision = str(manifest.get("revision", "")).strip()
    actual_version = (RECOLL_SOURCE_ROOT / "RECOLL-VERSION.txt").read_text(
        encoding="utf-8"
    ).strip()
    if not expected_version or expected_version != actual_version:
        raise SystemExit(
            "ERROR: vendor/recoll version does not match recoll-source.json: "
            f"expected {expected_version!r}, found {actual_version!r}."
        )
    if (RECOLL_REPOSITORY_ROOT / ".git").exists() and expected_revision:
        result = subprocess.run(
            ["git", "-C", str(RECOLL_REPOSITORY_ROOT), "rev-parse", "HEAD"],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        actual_revision = result.stdout.strip()
        if result.returncode or actual_revision != expected_revision:
            raise SystemExit(
                "ERROR: vendor/recoll revision does not match recoll-source.json: "
                f"expected {expected_revision!r}, found {actual_revision!r}."
            )
    print(
        "Using vendored Recoll source: "
        f"version={actual_version}, revision={expected_revision or 'unrecorded'}"
    )
    return {"version": actual_version, "revision": expected_revision}


def locate_installed_recoll_package(runtime: pathlib.Path) -> pathlib.Path:
    matches = sorted(runtime.rglob("recoll/_recoll*"))
    for match in matches:
        if match.is_file():
            return match.parent
    raise SystemExit(
        "ERROR: Recoll build completed but the native Python extension was not "
        f"installed under {runtime}."
    )


def windows_recoll_runtime() -> pathlib.Path:
    value = os.environ.get("RECOLL_WINDOWS_RUNTIME")
    if not value:
        raise SystemExit(
            "ERROR: RECOLL_WINDOWS_RUNTIME is not set. Run "
            "tool\\build_standalone.ps1 to build Recoll from source first."
        )
    root = pathlib.Path(value).resolve()
    if not root.is_dir():
        raise SystemExit(f"ERROR: RECOLL_WINDOWS_RUNTIME does not exist: {root}")
    return root


def recoll_data_dir() -> pathlib.Path:
    if os.name == "nt":
        data = windows_recoll_runtime() / "Share"
    else:
        data = RECOLL_RUNTIME_DIR / "share" / "recoll"
    if not data.is_dir():
        raise SystemExit(f"ERROR: Recoll runtime data directory is missing: {data}")
    return data


def runtime_library_dirs() -> list[pathlib.Path]:
    if os.name == "nt":
        root = windows_recoll_runtime()
        return [root / "bin", root]
    candidates = [RECOLL_RUNTIME_DIR / "lib", RECOLL_RUNTIME_DIR / "lib64"]
    candidates.extend(RECOLL_RUNTIME_DIR.glob("lib/*-linux-gnu"))
    return [path for path in candidates if path.is_dir()]


def with_runtime_libraries(env: dict[str, str]) -> dict[str, str]:
    result = env.copy()
    paths = runtime_library_dirs()
    if os.name == "nt":
        prepend_path(result, "PATH", paths)
    elif sys.platform == "darwin":
        prepend_path(result, "DYLD_LIBRARY_PATH", paths)
    else:
        prepend_path(result, "LD_LIBRARY_PATH", paths)
    return result


def build_recoll_runtime(python: pathlib.Path) -> pathlib.Path:
    validate_recoll_source()
    if os.name == "nt":
        package_value = os.environ.get("RECOLL_WINDOWS_PACKAGE")
        if not package_value:
            raise SystemExit(
                "ERROR: RECOLL_WINDOWS_PACKAGE is not set. Run "
                "tool\\build_standalone.ps1 so it can build _recoll.pyd."
            )
        package_dir = pathlib.Path(package_value).resolve()
        if not package_dir.is_dir():
            raise SystemExit(f"ERROR: RECOLL_WINDOWS_PACKAGE does not exist: {package_dir}")
        return package_dir

    env = recoll_build_env(python)
    for command in ("meson", "ninja", "pkg-config"):
        require_command(command, env=env)
    pkg_config = require_command("pkg-config", env=env)
    for package in ("xapian-core", "libxml-2.0", "libxslt", "zlib"):
        if subprocess.run([pkg_config, "--exists", package], env=env).returncode:
            raise SystemExit(f"ERROR: required development package is missing: {package}")

    for path in (RECOLL_STAGE_SOURCE, RECOLL_BUILD_DIR, RECOLL_RUNTIME_DIR):
        shutil.rmtree(path, ignore_errors=True)
    RECOLL_STAGE_SOURCE.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(
        RECOLL_SOURCE_ROOT,
        RECOLL_STAGE_SOURCE,
        ignore=shutil.ignore_patterns(".git", "__pycache__", "build"),
    )
    RECOLL_RUNTIME_DIR.mkdir(parents=True)

    setup_args: list[str | os.PathLike[str]] = [
        "meson",
        "setup",
        RECOLL_BUILD_DIR,
        RECOLL_STAGE_SOURCE,
        f"--prefix={RECOLL_RUNTIME_DIR}",
        "--libdir=lib",
        "--buildtype=release",
        "-Dqtgui=false",
        "-Dindexer=false",
        "-Drecollq=false",
        "-Dpython-module=true",
        "-Dpython-chm=false",
        "-Dpython-aspell=false",
        "-Daspell=false",
        "-Dsemantic=false",
        "-Dlibmagic=false",
        "-Dx11mon=false",
        "-Dinotify=false",
        "-Dfsevents=false",
        "-Dsystemd=false",
    ]
    run(setup_args, env=env)
    jobs = max(1, min(os.cpu_count() or 1, 8))
    run(["meson", "compile", "-C", RECOLL_BUILD_DIR, "-j", str(jobs)], env=env)
    run(["meson", "install", "-C", RECOLL_BUILD_DIR], env=env)
    return locate_installed_recoll_package(RECOLL_RUNTIME_DIR)


def has_native_recoll_module(package_dir: pathlib.Path) -> bool:
    patterns = ("_recoll*.so", "_recoll*.pyd", "_recoll*.dylib")
    return any(
        path.is_file() and any(fnmatch.fnmatch(path.name, pattern) for pattern in patterns)
        for path in package_dir.iterdir()
    )


def validate_recoll_import(python: pathlib.Path, package_dir: pathlib.Path) -> None:
    env = with_runtime_libraries(os.environ.copy())
    env["PYTHONPATH"] = str(package_dir.parent)
    env["RECOLL_DATADIR"] = str(recoll_data_dir())
    probe = (
        "from pathlib import Path; "
        "from recoll import _recoll; "
        "assert callable(_recoll.connect); "
        "origin = Path(_recoll.__file__).resolve(); "
        f"expected = Path({str(package_dir)!r}).resolve(); "
        "assert origin.is_relative_to(expected), (origin, expected); "
        "print(origin)"
    )
    run([python, "-c", probe], env=env)


def macos_dynamic_dependencies(paths: list[pathlib.Path]) -> list[pathlib.Path]:
    if sys.platform != "darwin":
        return []
    pending = [path.resolve() for path in paths]
    visited: set[pathlib.Path] = set()
    bundled: set[pathlib.Path] = set()
    while pending:
        current = pending.pop()
        if current in visited or not current.is_file():
            continue
        visited.add(current)
        result = subprocess.run(
            ["otool", "-L", str(current)],
            text=True,
            stdout=subprocess.PIPE,
            check=True,
        )
        for line in result.stdout.splitlines()[1:]:
            dependency_text = line.strip().split(" (compatibility", 1)[0]
            if not dependency_text.startswith("/"):
                continue
            if dependency_text.startswith(("/usr/lib/", "/System/Library/")):
                continue
            dependency = pathlib.Path(dependency_text)
            if dependency.resolve() == current:
                continue
            if not dependency.is_file():
                raise SystemExit(
                    f"ERROR: unresolved native dependency: {dependency} (required by {current})"
                )
            resolved = dependency.resolve()
            bundled.add(resolved)
            pending.append(resolved)
    return sorted(bundled)


def linux_dynamic_dependencies(paths: list[pathlib.Path]) -> list[pathlib.Path]:
    if not sys.platform.startswith("linux"):
        return []
    system_names = {
        "libc.so.6",
        "libdl.so.2",
        "libgcc_s.so.1",
        "libm.so.6",
        "libpthread.so.0",
        "libresolv.so.2",
        "librt.so.1",
        "libutil.so.1",
    }
    pending = [path.resolve() for path in paths]
    visited: set[pathlib.Path] = set()
    bundled: set[pathlib.Path] = set()
    while pending:
        current = pending.pop()
        if current in visited or not current.is_file():
            continue
        visited.add(current)
        result = subprocess.run(
            ["ldd", str(current)], text=True, stdout=subprocess.PIPE, check=True
        )
        for line in result.stdout.splitlines():
            fields = line.strip().split()
            candidate = fields[2] if len(fields) >= 3 and fields[1] == "=>" else fields[0]
            if not candidate.startswith("/"):
                continue
            dependency = pathlib.Path(candidate).resolve()
            if dependency.name in system_names or dependency.name.startswith("ld-linux"):
                continue
            bundled.add(dependency)
            pending.append(dependency)
    return sorted(bundled)


def main() -> None:
    acquire_build_lock()
    ripgrep_binary = locate_ripgrep()
    python = venv_python()
    create_venv_if_needed(python)

    quiet_run([python, "-m", "pip", "install", "pyinstaller"])
    quiet_run([python, "-m", "pip", "install", "--no-build-isolation", "-e", "."])

    package_dir = build_recoll_runtime(python)
    if not has_native_recoll_module(package_dir):
        raise SystemExit(
            "ERROR: Recoll package is missing its native _recoll module under "
            f"{package_dir}."
        )
    validate_recoll_import(python, package_dir)
    print(f"Bundling Recoll package from: {package_dir}")

    native_modules = [
        path
        for path in package_dir.iterdir()
        if path.is_file() and path.name.startswith("_recoll")
    ]
    dynamic_dependencies = macos_dynamic_dependencies(native_modules)
    dynamic_dependencies.extend(linux_dynamic_dependencies(native_modules))

    pyinstaller_env = with_runtime_libraries(os.environ.copy())
    pyinstaller_env["PYTHONPATH"] = str(package_dir.parent)
    pyinstaller_env["RECOLL_DATADIR"] = str(recoll_data_dir())
    pyinstaller_env["PYINSTALLER_CONFIG_DIR"] = str(ROOT / ".pyinstaller")
    add_data = os.pathsep.join(
        [str(ROOT / "src" / "opentool_server_file" / "file_tool.json"), "opentool_server_file"]
    )
    recoll_data = os.pathsep.join(
        [str(recoll_data_dir()), "recoll_runtime/share/recoll"]
    )
    pack_mode = "--onedir" if sys.platform == "darwin" else "--onefile"
    notices = ROOT / "licenses" / "THIRD_PARTY_NOTICES.md"
    notices_data = os.pathsep.join([str(notices), "licenses"])
    args: list[str | os.PathLike[str]] = [
        python,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--specpath",
        PYINSTALLER_SPEC_DIR,
        pack_mode,
        "--name",
        "opentool-server-file",
        "--paths",
        ROOT / "src",
        "--paths",
        package_dir.parent,
        "--collect-submodules",
        "opentool_python",
        "--collect-all",
        "recoll",
        "--hidden-import",
        "recoll._recoll",
        "--add-data",
        add_data,
        "--add-data",
        recoll_data,
        "--add-data",
        notices_data,
    ]
    if ripgrep_binary:
        args.extend(
            [
                "--add-binary",
                os.pathsep.join([str(ripgrep_binary), "ripgrep_runtime"]),
            ]
        )
    for dependency in sorted(set(dynamic_dependencies)):
        args.extend(["--add-binary", os.pathsep.join([str(dependency), "."])])
    args.append(ROOT / "src" / "entrypoint.py")
    PYINSTALLER_SPEC_DIR.mkdir(parents=True, exist_ok=True)
    run(args, env=pyinstaller_env)

    executable = "opentool-server-file.exe" if os.name == "nt" else "opentool-server-file"
    shutil.copy2(notices, ROOT / "dist" / "THIRD_PARTY_NOTICES.md")
    if sys.platform == "darwin":
        tool_definition = json.loads(
            (ROOT / "src" / "opentool_server_file" / "file_tool.json").read_text(encoding="utf-8")
        )
        # Keep the deployed OTS name aligned with the OpenTool definition version.
        tool_name = "opentool-server-file"
        tool_version = tool_definition["info"]["version"]
        target_arch = platform.machine().lower()
        if target_arch == "aarch64":
            target_arch = "arm64"
        ots_name = f"local-{tool_name}-{tool_version}-macos-{target_arch}.ots"
        ots_path = ROOT / "dist" / ots_name
        create_macos_ots(
            executable=ROOT / "dist" / executable / executable,
            notices=notices,
            output=ots_path,
            name=tool_name,
            tag=tool_version,
            cpu_arch=target_arch,
        )
        print(f"Built standalone bundle: dist/{executable}/ (onedir)")
        print(f"Built OpenTool package: dist/{ots_name}")
    else:
        print(f"Built standalone executable: dist/{executable}")


if __name__ == "__main__":
    main()
