# Recoll 构建输入

[English](README.md) | 中文

此目录保存构建 Recoll Windows 依赖时使用的可复现源码输入。它与
`vendor/recoll` 分开存放，因此升级 Recoll 时不会覆盖依赖元数据或源码归档。

## 目录内容

- `sources/`：固定版本的源码归档。仓库内保存的 Xapian 1.4.26 归档会在本地
  编译，无需每次构建时重新下载。
- `ports/`：vcpkg overlay ports，用于指导 vcpkg 编译 vendored 源码归档，
  其中包括 Xapian 的 MSVC 构建修复。
- `sources.json`：源码 URL、版本、SHA-256 和许可证元数据。
- `vcpkg.json`：由 vcpkg 从源码构建的原生库依赖。
- `vcpkg-configuration.json`：固定版本的 vcpkg registry baseline。

Xapian overlay port 基于同一固定 vcpkg baseline 中的内置 port。本地 port 将
网络下载替换为读取 `sources/`，同时保留 Windows configure 和运行时兼容性
补丁。

构建过程会在 `build/` 下解压源码并编译依赖；生成的目标文件、安装目录、
Qt、vcpkg 本体和平台 SDK 不应放入此目录。

升级源码归档时，应同时更新归档文件和 `sources.json`，然后在干净的 Windows
Runner 上分别执行 `-DepsOnly` 和完整构建流程。
