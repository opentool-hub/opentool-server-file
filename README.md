# opentool-server-file

[English](README.md) | [中文](README-zh_CN.md)

Single-process OpenTool server. `file` searches indexed documents through the in-process Recoll Python SDK (`recoll._recoll`); `glob` and `grep` scan current filesystem files with ripgrep.

## Development dependencies

This project uses the Recoll source in `vendor/recoll`. Installing the local
project also installs the OpenTool SDK from PyPI.

```bash
git submodule update --init -- vendor/recoll
pip install -e .
```

For source-mode development, build the bundled Recoll native module first. The
standalone build described below does this automatically.

The source-mode server defaults to the Recoll Python package under
`vendor/recoll/src/python/recoll`.
If you need to override it for debugging, pass:

- `--recollPythonPath /abs/path/to/opentool-server-file/vendor/recoll/src/python/recoll`

## Run

```bash
PYTHONPATH=src python -m opentool_server_file.server \
  --opentoolServerHost 0.0.0.0 \
  --opentoolServerPort 17030
```

Optional:

```bash
--recollConfdir /abs/path/to/recoll/conf
--recollExtraDb /abs/path/to/extra/index1 --recollExtraDb /abs/path/to/extra/index2
--recollPythonPath /abs/path/to/opentool-server-file/vendor/recoll/src/python/recoll
--recollStemlang english
--recollStemming true
--ripgrepPath /abs/path/to/rg
--ripgrepMaxConcurrent 4
```

`file` arguments:

- `query` (required): Recoll query language string.
- `limit` (optional, default `20`, max `200`).
- `offset` (optional, default `0`).
- `with_snippet` (optional, default `false`).

## OpenTool Endpoints

Default prefix is `/opentool`:

- `GET /opentool/version`
- `GET /opentool/load`
- `POST /opentool/call`
- `POST /opentool/streamCall`
- `POST /opentool/stop`

## Functions

| Function | Method | Parameters | Result |
| --- | --- | --- | --- |
| `pwd` | `call` | None | `{ cwd: string }` |
| `cd` | `call` | `path: string` required | `{ cwd: string }` |
| `ls` | `call` | `path?: string`, `show_hidden?: boolean`, `max_entries?: integer` | `{ cwd: string, path: string, entries: Array<{ name: string, path: string, is_dir: boolean }> }` |
| `tree` | `call` | `path?: string`, `show_hidden?: boolean`, `max_depth?: integer`, `max_entries?: integer` | `{ cwd: string, path: string, entries: Array<{ name: string, path: string, is_dir: boolean, depth: integer }> }` |
| `file_stat` | `call` | `path: string` required | `{ path: string, name: string, is_dir: boolean, time: string, bytes: integer, ext?: string }` |
| `search_scope` | `call` | None | `{ cwd: string, default_folder: string, recoll_confdir?: string, recoll_extra_dbs: string[], folder_arg_overrides_default: boolean }` |
| `glob` | `call` | Required `pattern`; optional `path`, `exclude`, `show_hidden`, `respect_ignore`, `limit`, `timeout_ms` | Paths with result count and completion metadata |
| `grep` | `call` | Required `pattern`; optional `path`, `glob`, `exclude`, `fixed_strings`, `case_sensitive`, `show_hidden`, `respect_ignore`, `limit`, `timeout_ms` | Matching lines with path, line number, and completion metadata |
| `file` | `streamCall` | `query: string` required, `limit?: integer`, `offset?: integer`, `folder?: string`, `with_snippet?: boolean` | Streams `FileItem` objects |

`file` only supports `streamCall`. Calling it through `call` returns `405`.

`glob` and `grep` default to the directory set by `pwd` / `cd` and search saved files. They respect ripgrep's hidden-file and ignore rules by default. Set `show_hidden=true` to include hidden paths or `respect_ignore=false` to search ignored paths. Results default to 200 and are capped at 5000; the default timeout is 10 seconds and the maximum is 60 seconds. Check `complete`, `truncated`, `stop_reason`, and `warnings` to determine whether a scan finished fully.

```json
{"method":"glob","params":{"pattern":"**/*.py","path":"src","exclude":["**/generated/**"]}}
```

```json
{"method":"grep","params":{"pattern":"RecollSearcher","path":"src","glob":["**/*.py"],"fixed_strings":true}}
```

Use `glob` and `grep` for current filesystem paths and text. Use `file` for content in Recoll-indexed documents such as PDF, Office files, and email.

`FileItem` stream data schema:

| Field | Type | Description |
| --- | --- | --- |
| `path` | `string` | File path |
| `title` | `string` | Title returned by Recoll |
| `mime` | `string` | MIME type |
| `time` | `string` | UTC ISO-8601 datetime, e.g. `2026-03-05T12:34:56Z` |
| `bytes` | `integer` | File size in bytes |
| `relevancy_rating` | `string` | Recoll relevancy rating |
| `ipath` | `string` | Recoll internal path |
| `snippet` | `string` | Snippet, returned when `with_snippet=true` |

## Example call

```bash
curl -X POST 'http://127.0.0.1:17030/opentool/streamCall' \
  -H 'Content-Type: application/json' \
  -d '{
    "jsonrpc": "2.0",
    "id": "1",
    "method": "file",
    "params": {
      "query": "OpenTool",
      "limit": 5,
      "offset": 0,
      "with_snippet": true
    }
  }'
```

## Build Binary

See [BUILDING.md](BUILDING.md) for the complete source-build workflow, repository
layout, and CI example.

PyInstaller creates a directory bundle on macOS and a single executable on
Linux and Windows. All platforms build Recoll from the source under `vendor/recoll`. The resulting
artifact bundles Python, the OpenTool server, `recoll._recoll`, Recoll data
files, and the required native libraries. macOS builds also bundle `rg` for
the build architecture, so the target machine does not need Python, Recoll,
Xapian, ripgrep, Homebrew, or pip. Linux and Windows currently use ripgrep from
the system `PATH`. macOS builds also emit a ZIP-based `.ots` package named
`local-<project>-<OpenTool version>-macos-<architecture>.ots`. It contains a
root `Opentoolfile.json` manifest and the full application bundle under `build/`.

Use the platform bootstrap script. It validates the `vendor/recoll` source
from the pinned submodule, installs missing system build dependencies,
and invokes `tool/build_binary.py` to install the Python dependencies and build the server.

```bash
# macOS / Linux
./tool/build_standalone.sh
```

macOS uses Homebrew (Homebrew itself must already be installed). Linux supports
apt, dnf, yum, and pacman. These packages are only installed on the build
machine; they are not required on the target machine.

To check the environment or install dependencies without building:

```bash
./tool/build_standalone.sh --check
./tool/build_standalone.sh --deps-only
```

The Windows script bootstraps VS2022 Build Tools, Qt qmake, vcpkg, and Python 3.12,
then builds Recoll, the pinned Xapian source archive stored under
`vendor/recoll-tools`, and all native dependencies declared there.
Run in PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File tool\build_standalone.ps1
```

The first build downloads source dependencies and can take a while. It does not
require an installed Recoll package or an official Recoll wheel. To use custom
cache locations:

```powershell
powershell -ExecutionPolicy Bypass -File tool\build_standalone.ps1 `
  -VcpkgRoot D:\BuildCache\vcpkg -QtRoot D:\BuildCache\qt
```

Windows also supports `-Check` and `-DepsOnly`. `-Check` never installs or
downloads anything. The source-build helper sets `RECOLL_WINDOWS_PACKAGE` and
`RECOLL_WINDOWS_RUNTIME` before invoking `tool/build_binary.py`.

Use `Opentoolfile.macos` for macOS builds and `Opentoolfile.windows` for Windows builds.

Build each platform's artifact on that platform; the build does not
cross-compile between macOS, Linux, and Windows. The executable is also limited
to the CPU architecture on which it was built. File search still requires
Recoll index data, normally under `~/.recoll/xapiandb`, or an existing index
selected with `--recollConfdir` or `--recollExtraDb`. Index data is user data
and is not embedded in the binary.

## License

The server source is available under the [MIT License](LICENSE). [Recoll](vendor/recoll-source.json) and [Xapian](vendor/recoll-tools/sources.json) are licensed under GPL-2.0-or-later. See the [third-party notices](licenses/THIRD_PARTY_NOTICES.md) for ripgrep.
