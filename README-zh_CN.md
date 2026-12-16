# opentool-server-file

[English](README.md) | 中文

单进程 OpenTool 服务端。`file` 使用进程内 Recoll Python SDK（`recoll._recoll`）搜索索引文档；`glob`、`grep` 使用 ripgrep 扫描当前磁盘文件。

## 开发依赖

项目使用 `vendor/recoll` 中的 Recoll 源码。以下命令会安装本项目，并从 PyPI 安装 OpenTool SDK。

```bash
git submodule update --init -- vendor/recoll
pip install -e .
```

源码模式开发时，需要先构建仓库内置的 Recoll 原生模块。下文的
standalone 构建脚本会自动完成这一步。

源码模式默认使用 `vendor/recoll/src/python/recoll` 下的 Recoll Python 包。
如需调试时覆盖路径，可通过参数指定：

- `--recollPythonPath /abs/path/to/opentool-server-file/vendor/recoll/src/python/recoll`

## 运行

```bash
PYTHONPATH=src python -m opentool_server_file.server \
  --opentoolServerHost 0.0.0.0 \
  --opentoolServerPort 17030
```

可选参数：

```bash
--recollConfdir /abs/path/to/recoll/conf
--recollExtraDb /abs/path/to/extra/index1 --recollExtraDb /abs/path/to/extra/index2
--recollPythonPath /abs/path/to/opentool-server-file/vendor/recoll/src/python/recoll
--recollStemlang english
--recollStemming true
--ripgrepPath /abs/path/to/rg
--ripgrepMaxConcurrent 4
```

`file` 参数：

- `query`（必填）：Recoll 查询语句。
- `limit`（可选，默认 `20`，最大 `200`）。
- `offset`（可选，默认 `0`）。
- `with_snippet`（可选，默认 `false`）。

## OpenTool 接口

默认前缀为 `/opentool`：

- `GET /opentool/version`
- `GET /opentool/load`
- `POST /opentool/call`
- `POST /opentool/streamCall`
- `POST /opentool/stop`

## 函数

| 函数 | 调用方式 | 输入参数 | 输出 |
| --- | --- | --- | --- |
| `pwd` | `call` | 无 | `{ cwd: string }` |
| `cd` | `call` | `path: string` 必填 | `{ cwd: string }` |
| `ls` | `call` | `path?: string`，`show_hidden?: boolean`，`max_entries?: integer` | `{ cwd: string, path: string, entries: Array<{ name: string, path: string, is_dir: boolean }> }` |
| `tree` | `call` | `path?: string`，`show_hidden?: boolean`，`max_depth?: integer`，`max_entries?: integer` | `{ cwd: string, path: string, entries: Array<{ name: string, path: string, is_dir: boolean, depth: integer }> }` |
| `file_stat` | `call` | `path: string` 必填 | `{ path: string, name: string, is_dir: boolean, time: string, bytes: integer, ext?: string }` |
| `search_scope` | `call` | 无 | `{ cwd: string, default_folder: string, recoll_confdir?: string, recoll_extra_dbs: string[], folder_arg_overrides_default: boolean }` |
| `glob` | `call` | `pattern: string` 必填；`path?`，`exclude?`，`show_hidden?`，`respect_ignore?`，`limit?`，`timeout_ms?` | 文件路径、返回数量和完整性信息 |
| `grep` | `call` | `pattern: string` 必填；`path?`，`glob?`，`exclude?`，`fixed_strings?`，`case_sensitive?`，`show_hidden?`，`respect_ignore?`，`limit?`，`timeout_ms?` | 匹配行、文件路径、行号和完整性信息 |
| `file` | `streamCall` | `query: string` 必填，`limit?: integer`，`offset?: integer`，`folder?: string`，`with_snippet?: boolean` | 流式返回 `FileItem` 对象 |

`file` 只支持 `streamCall`。通过 `call` 调用会返回 `405`。

`glob` 和 `grep` 默认使用 `pwd` / `cd` 设置的目录，搜索已保存到磁盘的文件。它们默认遵循 ripgrep 的隐藏文件与忽略规则；`show_hidden=true` 包含隐藏路径，`respect_ignore=false` 扫描被忽略路径。结果默认最多 200 条、最多允许 5000 条；超时默认 10 秒、最多允许 60 秒。`complete=false` 表示扫描不完整，可查看 `truncated`、`stop_reason` 和 `warnings`。

```json
{"method":"glob","params":{"pattern":"**/*.py","path":"src","exclude":["**/generated/**"]}}
```

```json
{"method":"grep","params":{"pattern":"RecollSearcher","path":"src","glob":["**/*.py"],"fixed_strings":true}}
```

使用 `glob`、`grep` 搜索当前文件系统；使用 `file` 搜索 Recoll 已索引的 PDF、Office、邮件等文档内容。

`FileItem` 流式数据 schema：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `path` | `string` | 文件路径 |
| `title` | `string` | Recoll 返回的标题 |
| `mime` | `string` | MIME 类型 |
| `time` | `string` | UTC ISO-8601 时间，如 `2026-03-05T12:34:56Z` |
| `bytes` | `integer` | 文件大小 |
| `relevancy_rating` | `string` | Recoll 相关性评分 |
| `ipath` | `string` | Recoll 内部路径 |
| `snippet` | `string` | 摘要，仅 `with_snippet=true` 时返回 |

## 调用示例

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

## 二进制分发

完整的源码构建、仓库目录结构和 CI 示例参见
[BUILDING-zh_CN.md](BUILDING-zh_CN.md)。

PyInstaller 在 macOS 下生成目录包，在 Linux 和 Windows 下生成单文件程序。三个平台
都会从 `vendor/recoll` 编译 Recoll，并把 Python、OpenTool 服务、
`recoll._recoll`、Recoll 数据文件及所需原生动态库一起打进产物。
macOS 构建还会把构建架构对应的 `rg` 打入目录包，目标机器无需安装
Python、Recoll、Xapian、Homebrew、ripgrep 或 pip。Linux、Windows 目前使用
系统 `PATH` 中的 ripgrep。macOS 构建还会生成 ZIP 格式的 `.ots` 包，名称为
`local-<项目名>-<OpenTool版本>-macos-<架构>.ots`。包内包含根目录
`Opentoolfile.json` 清单和 `build/` 下的完整运行目录。

推荐使用平台初始化脚本。它会检查 `vendor/recoll` 子模块，
安装缺失的系统构建依赖，然后调用 `tool/build_binary.py` 安装 Python 依赖并构建服务。

```bash
# macOS / Linux
./tool/build_standalone.sh
```

macOS 使用 Homebrew（需预先安装 Homebrew）；Linux 支持 apt、dnf、yum 和
pacman。系统依赖只安装在构建机器上，目标机器不需要安装。

只检查环境或只安装依赖：

```bash
./tool/build_standalone.sh --check
./tool/build_standalone.sh --deps-only
```

Windows 脚本会自动准备
VS2022 Build Tools、Qt qmake、vcpkg 和 Python 3.12，然后从源码构建 Recoll、
`vendor/recoll-tools` 中保存的固定版本 Xapian 源码以及该目录声明的其余原生依赖。
在 PowerShell 中运行：

```powershell
powershell -ExecutionPolicy Bypass -File tool\build_standalone.ps1
```

首次构建需要下载和编译依赖，因此耗时会较长；不需要预先安装 Recoll，也不
依赖官方 wheel。若需指定构建缓存目录：

```powershell
powershell -ExecutionPolicy Bypass -File tool\build_standalone.ps1 `
  -VcpkgRoot D:\BuildCache\vcpkg -QtRoot D:\BuildCache\qt
```

Windows 同样支持 `-Check` 和 `-DepsOnly`；`-Check` 不会安装或下载任何内容。
源码构建助手会设置 `RECOLL_WINDOWS_PACKAGE` 和 `RECOLL_WINDOWS_RUNTIME`，
再调用 `tool/build_binary.py`。

macOS 构建使用 `Opentoolfile.macos`，Windows 构建使用 `Opentoolfile.windows`。

必须分别在 macOS、Linux、Windows 上构建对应平台的产物，不能跨操作系统
生成。构建产物仅适用于构建时的 CPU 架构。文件搜索仍需要
Recoll 索引数据，通常位于 `~/.recoll/xapiandb`，也可以通过
`--recollConfdir` 或 `--recollExtraDb` 指定已有索引。索引属于用户数据，
不会嵌入二进制。

## 许可证

本项目的服务端源码采用 [MIT 许可证](LICENSE)。[Recoll](vendor/recoll-source.json) 和 [Xapian](vendor/recoll-tools/sources.json) 采用 GPL-2.0-or-later。ripgrep 的许可信息见[第三方声明](licenses/THIRD_PARTY_NOTICES.md)。
