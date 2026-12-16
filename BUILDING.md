# Building standalone OTS from source

All supported platforms build Recoll 1.44.0 from source. The final PyInstaller
bundle includes Python, `_recoll`, Recoll data, and required native
libraries; the target machine does not need a build toolchain or Recoll install.

Artifacts must be built on the target operating system and CPU architecture.

## Source layout and provenance

```text
vendor/
├── recoll/                 # official Recoll source checkout
├── recoll-tools/           # dependency manifests and source archives
├── recoll-source.json      # pinned version, revision, repository and license
└── README.md
```

The current source is:

```bash
git clone --branch recoll-v1.44.0 --depth 1 \
  https://framagit.org/medoc92/recoll.git vendor/recoll
git -C vendor/recoll rev-parse HEAD
# ba0d17630ddb2017d97102b3c73d7f145c6b9d8e
```

Keep `vendor/recoll-source.json` in sync whenever the source changes. Prefer a
GitLab mirror stored as a submodule. If the files are committed directly, remove
the nested `vendor/recoll/.git` directory first and preserve upstream licenses.

`vendor/recoll-tools` is committed with the project. It contains the pinned
Xapian source archive and SHA-256 metadata, a vcpkg overlay port, and the vcpkg
manifest and registry baseline for the remaining native libraries. Generated
build trees and platform SDKs remain under ignored `build/` directories.

## macOS and Linux

Run the complete dependency bootstrap and build:

```bash
./tool/build_standalone.sh
```

The script installs/checks a C++17 compiler, Meson, Ninja, pkg-config, Xapian,
libxml2, libxslt, zlib, and Python. macOS uses Homebrew. Linux supports apt,
dnf, yum, and pacman.

Recoll is configured as a headless query SDK: Qt GUI, indexer executable,
systemd integration, Aspell, semantic search, and libmagic are disabled. Meson
builds `librecoll` and the ABI-matched `_recoll` extension from
`vendor/recoll/src`, then installs them into an isolated `build/` runtime.

Useful modes:

```bash
./tool/build_standalone.sh --check       # read-only validation
./tool/build_standalone.sh --deps-only   # install/check dependencies only
```

When dependencies are already installed, the lower-level entry is:

```bash
python3 tool/build_binary.py
```

## Windows x86_64

Run from PowerShell on Windows 10/11:

```powershell
powershell -ExecutionPolicy Bypass -File tool\build_standalone.ps1
```

The script prepares and pins the following build inputs:

- Python 3.12 x64, installed through winget when absent.
- Visual Studio 2022 Build Tools with the Desktop C++ workload.
- Qt 6.8.2 qmake, downloaded by `aqtinstall` into `build/qt`.
- vcpkg at commit `5b698638c97b4610044a254347d571f823e56557`, using the
  manifest stored in `vendor/recoll-tools`.
- libxml2, libxslt, libiconv, zlib, and the vendored Xapian 1.4.26 archive,
  compiled from source by vcpkg with the `x64-windows-static-md` triplet.
- The Xapian source archive stored at
  `vendor/recoll-tools/sources/xapian-core-1.4.26.tar.xz`, verified by SHA-256
  before vcpkg invokes the local overlay port.

The Windows build then:

1. Verifies the vendored Xapian archive; vcpkg extracts and builds it through
   `vendor/recoll-tools/ports/xapian` under `build/`.
2. Generates `autoconfig.h` from `autoconfig-win.h`, disabling optional Aspell
   and libmagic integrations not needed by this query-only server.
3. Builds static Xapian with its Autotools/vcpkg port and `librecoll` with the
   upstream qmake/MSVC project.
4. Builds the CPython `_recoll.pyd` extension with CMake/MSVC.
5. Stages the Python package and Recoll `Share` data.
6. Runs PyInstaller to create `dist/opentool-server-file.exe`.

No installed Recoll package or prebuilt Recoll wheel is used. The first build
is slow because native dependencies are compiled; subsequent builds reuse the
vcpkg and Qt caches.

Windows modes and custom cache locations:

```powershell
tool\build_standalone.ps1 -Check
tool\build_standalone.ps1 -DepsOnly
tool\build_standalone.ps1 `
  -VcpkgRoot D:\BuildCache\vcpkg `
  -QtRoot D:\BuildCache\qt
```

`-Check` is read-only and reports every missing prerequisite. `-DepsOnly`
installs/builds prerequisites but does not compile Recoll or OTS.

## Outputs and verification

On macOS, distribute the entire application directory or the generated `.ots` archive. Linux and Windows use a single executable.

```text
macOS    dist/opentool-server-file/
macOS    dist/local-opentool-server-file-<version>-macos-<arch>.ots
Linux    dist/opentool-server-file
Windows  dist/opentool-server-file.exe
```

After every Recoll upgrade, build on every supported OS/CPU combination and run
a real indexed-search smoke test through `/opentool/streamCall`. Recoll index
data is user data and is not embedded in the executable.

## GitLab CI example

```yaml
build-linux-x86_64:
  image: ubuntu:24.04
  variables:
    GIT_SUBMODULE_STRATEGY: recursive
  script:
    - ./tool/build_standalone.sh
  artifacts:
    paths: [dist/opentool-server-file]
    expire_in: 14 days
```

Use native macOS and Windows runners for those platforms. Persist `build/vcpkg`
and `build/qt` as Windows runner caches to avoid rebuilding dependencies for
every job.
