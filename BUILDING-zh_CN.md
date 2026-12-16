# 从源码构建 standalone OTS

macOS、Linux 和 Windows 均从 Recoll 1.44.0 源码构建。最终生成的
PyInstaller 产物包含 Python、`_recoll`、Recoll 数据文件和所需原生
库；目标机器不需要安装构建工具或 Recoll。

产物必须在对应操作系统和 CPU 架构上构建，不能跨平台混用。

## 源码布局与来源

```text
vendor/
├── recoll/                 # Recoll 官方源码 checkout
├── recoll-tools/           # 依赖清单与源码归档
├── recoll-source.json      # 固定版本、提交、仓库和许可证
└── README.md
```

当前源码获取方式：

```bash
git clone --branch recoll-v1.44.0 --depth 1 \
  https://framagit.org/medoc92/recoll.git vendor/recoll
git -C vendor/recoll rev-parse HEAD
# ba0d17630ddb2017d97102b3c73d7f145c6b9d8e
```

升级源码时必须同步更新 `vendor/recoll-source.json`。推荐把 GitLab 镜像作为
submodule 固定提交；若直接提交源码文件，应先删除嵌套的
`vendor/recoll/.git`，并保留上游许可证和版权文件。

`vendor/recoll-tools` 随项目提交，其中保存固定版本的 Xapian 源码归档、
SHA-256 元数据、vcpkg overlay port，以及其余原生库使用的 vcpkg manifest 和
registry baseline。编译中间文件、安装目录和平台 SDK 仍放在被忽略的
`build/` 下。

## macOS / Linux

执行完整的依赖准备和构建：

```bash
./tool/build_standalone.sh
```

脚本会安装或检查 C++17 编译器、Meson、Ninja、pkg-config、Xapian、
libxml2、libxslt、zlib 和 Python。macOS 使用 Homebrew；Linux 支持 apt、
dnf、yum 和 pacman。

Recoll 按无 GUI 的查询 SDK 构建：关闭 Qt GUI、索引命令、systemd、Aspell、
semantic search 和 libmagic。Meson 从 `vendor/recoll/src` 构建 `librecoll` 和
与当前 Python ABI 匹配的 `_recoll`，安装到隔离的 `build/` 运行时目录。

其他模式：

```bash
./tool/build_standalone.sh --check       # 只读检查
./tool/build_standalone.sh --deps-only   # 仅准备依赖
```

依赖已经齐全时可以运行底层入口：

```bash
python3 tool/build_binary.py
```

## Windows x86_64

在 Windows 10/11 PowerShell 中执行：

```powershell
powershell -ExecutionPolicy Bypass -File tool\build_standalone.ps1
```

脚本会准备并固定以下构建输入：

- Python 3.12 x64，缺少时通过 winget 安装。
- 带 Desktop C++ workload 的 Visual Studio 2022 Build Tools。
- Qt 6.8.2 qmake，由 `aqtinstall` 下载到 `build/qt`。
- 固定到提交 `5b698638c97b4610044a254347d571f823e56557` 的 vcpkg，并读取
  `vendor/recoll-tools` 中的 manifest。
- 由 vcpkg 使用 `x64-windows-static-md` 从源码构建的 libxml2、libxslt、
  libiconv、zlib，以及随仓库保存的 Xapian 1.4.26 源码归档。
- 存储在 `vendor/recoll-tools/sources/xapian-core-1.4.26.tar.xz` 的 Xapian
  源码归档；vcpkg 调用本地 overlay port 前会校验 SHA-256。

Windows 构建流程：

1. 校验 vendored Xapian 归档，由 vcpkg 通过
   `vendor/recoll-tools/ports/xapian` 在 `build/` 下解压并构建。
2. 从 `autoconfig-win.h` 生成 `autoconfig.h`，关闭查询服务不需要的 Aspell
   和 libmagic。
3. 使用 Autotools/vcpkg port 构建静态 Xapian，使用上游 qmake/MSVC 工程
   构建 `librecoll`。
4. 使用 CMake/MSVC 构建 CPython `_recoll.pyd`。
5. 整理 Python 包和 Recoll `Share` 数据。
6. 使用 PyInstaller 生成 `dist/opentool-server-file.exe`。

整个流程不使用已安装的 Recoll，也不使用预编译 Recoll wheel。首次构建会因
编译原生依赖而耗时较长；后续构建会复用 vcpkg 和 Qt 缓存。

Windows 检查、依赖和自定义缓存目录：

```powershell
tool\build_standalone.ps1 -Check
tool\build_standalone.ps1 -DepsOnly
tool\build_standalone.ps1 `
  -VcpkgRoot D:\BuildCache\vcpkg `
  -QtRoot D:\BuildCache\qt
```

`-Check` 是只读操作，会报告缺少的前置条件；`-DepsOnly` 只安装或构建依赖，
不会编译 Recoll 和 OTS。

## 产物与验证

macOS 需要分发整个程序目录或生成的 `.ots` 包。Linux 和 Windows 使用单文件程序。

```text
macOS    dist/opentool-server-file/
macOS    dist/local-opentool-server-file-<version>-macos-<arch>.ots
Linux    dist/opentool-server-file
Windows  dist/opentool-server-file.exe
```

每次升级 Recoll 后，应在所有支持的 OS/CPU 组合上重新构建，并通过
`/opentool/streamCall` 对真实索引执行搜索冒烟测试。Recoll 索引属于用户数据，
不会嵌入程序。

## GitLab CI 示例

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

macOS 和 Windows 必须使用各自的原生 Runner。Windows Runner 建议缓存
`build/vcpkg` 和 `build/qt`，避免每个 job 重复编译依赖。
