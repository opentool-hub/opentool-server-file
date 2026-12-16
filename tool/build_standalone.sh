#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
ROOT=$(CDPATH= cd -- "$SCRIPT_DIR/.." && pwd)
MODE=build

usage() {
    cat <<'EOF'
Usage: ./tool/build_standalone.sh [--check|--deps-only]

  no option     Install missing build dependencies, then build the binary.
  --check       Check the repository and build dependencies without installing.
  --deps-only   Install/check dependencies without building the binary.

On Windows, run: powershell -ExecutionPolicy Bypass -File tool\build_standalone.ps1
EOF
}

case "${1:-}" in
    "") ;;
    --check) MODE=check ;;
    --deps-only) MODE=deps ;;
    -h|--help) usage; exit 0 ;;
    *) usage >&2; exit 2 ;;
esac

find_python() {
    for candidate in python3 python; do
        if command -v "$candidate" >/dev/null 2>&1 &&
            "$candidate" -c 'import sys; raise SystemExit(sys.version_info < (3, 10))' >/dev/null 2>&1 &&
            "$candidate" -c 'import venv' >/dev/null 2>&1; then
            command -v "$candidate"
            return 0
        fi
    done
    return 1
}

configure_macos_environment() {
    if [ "$(uname -s)" != Darwin ] || ! command -v brew >/dev/null 2>&1; then
        return
    fi
    for formula in libiconv libxml2 libxslt xapian zlib; do
        prefix=$(brew --prefix "$formula" 2>/dev/null || true)
        if [ -n "$prefix" ]; then
            PKG_CONFIG_PATH="$prefix/lib/pkgconfig${PKG_CONFIG_PATH:+:$PKG_CONFIG_PATH}"
            PATH="$prefix/bin:$PATH"
        fi
    done
    export PATH PKG_CONFIG_PATH
}

check_dependencies() {
    missing=0
    for command_name in git c++ meson ninja pkg-config; do
        if ! command -v "$command_name" >/dev/null 2>&1; then
            echo "Missing command: $command_name" >&2
            missing=1
        fi
    done
    if [ "$(uname -s)" = Darwin ] && ! command -v rg >/dev/null 2>&1; then
        echo "Missing command: rg (ripgrep)" >&2
        missing=1
    fi
    if command -v pkg-config >/dev/null 2>&1; then
        for package_name in xapian-core libxml-2.0 libxslt zlib; do
            if ! pkg-config --exists "$package_name"; then
                echo "Missing development package: $package_name" >&2
                missing=1
            fi
        done
    fi
    if ! find_python >/dev/null; then
        echo "Missing runtime: Python 3.10+ with venv" >&2
        missing=1
    fi
    return "$missing"
}

ensure_sources() {
    failed=0
    if [ ! -f "$ROOT/vendor/recoll/src/meson.build" ] ||
        [ ! -f "$ROOT/vendor/recoll/src/RECOLL-VERSION.txt" ] ||
        [ ! -f "$ROOT/vendor/recoll-source.json" ]; then
        echo "Missing vendored source: $ROOT/vendor/recoll" >&2
        echo "Clone the GitLab repository with its vendored Recoll source." >&2
        failed=1
    fi
    return "$failed"
}

run_as_root() {
    if [ "$(id -u)" -eq 0 ]; then
        "$@"
    elif command -v sudo >/dev/null 2>&1; then
        sudo "$@"
    else
        echo "ERROR: installing Linux packages requires root or sudo." >&2
        exit 1
    fi
}

install_macos_dependencies() {
    if ! command -v brew >/dev/null 2>&1; then
        echo "ERROR: Homebrew is required to install macOS build dependencies." >&2
        echo "Install it from https://brew.sh/ and rerun this script." >&2
        exit 1
    fi
    HOMEBREW_NO_AUTO_UPDATE=1 brew install \
        git xapian libxslt libxml2 libiconv pkgconf meson ninja python ripgrep
}

install_linux_dependencies() {
    if command -v apt-get >/dev/null 2>&1; then
        run_as_root apt-get update
        run_as_root apt-get install -y \
            git build-essential meson ninja-build pkg-config \
            libxapian-dev libxslt1-dev libxml2-dev zlib1g-dev \
            python3 python3-dev python3-venv
    elif command -v dnf >/dev/null 2>&1; then
        run_as_root dnf install -y \
            git gcc gcc-c++ meson ninja-build pkgconf-pkg-config \
            xapian-core-devel libxslt-devel libxml2-devel zlib-devel \
            python3 python3-devel
    elif command -v yum >/dev/null 2>&1; then
        run_as_root yum install -y \
            git gcc gcc-c++ meson ninja-build pkgconfig \
            xapian-core-devel libxslt-devel libxml2-devel zlib-devel \
            python3 python3-devel
    elif command -v pacman >/dev/null 2>&1; then
        run_as_root pacman -S --needed --noconfirm \
            git base-devel meson ninja pkgconf xapian-core \
            libxslt libxml2 zlib python
    else
        echo "ERROR: unsupported Linux package manager." >&2
        echo "Install a C++17 toolchain, Meson, Ninja, pkg-config, Xapian, libxslt," >&2
        echo "libxml2, zlib, and Python 3.10+ with venv, then rerun --check." >&2
        exit 1
    fi
}

configure_macos_environment

if check_dependencies; then
    echo "Build dependencies are already available."
elif [ "$MODE" = check ]; then
    exit 1
else
    case "$(uname -s)" in
        Darwin) install_macos_dependencies ;;
        Linux) install_linux_dependencies ;;
        MINGW*|MSYS*|CYGWIN*)
            echo "ERROR: use tool\\build_standalone.ps1 from PowerShell on Windows." >&2
            exit 1
            ;;
        *) echo "ERROR: unsupported operating system: $(uname -s)" >&2; exit 1 ;;
    esac
    check_dependencies || {
        echo "ERROR: dependencies are still incomplete after installation." >&2
        exit 1
    }
fi

ensure_sources || exit 1

if [ "$MODE" = check ] || [ "$MODE" = deps ]; then
    echo "Build environment is ready."
    exit 0
fi

PYTHON=$(find_python)
echo "Building with $PYTHON"
cd "$ROOT"
exec "$PYTHON" tool/build_binary.py
