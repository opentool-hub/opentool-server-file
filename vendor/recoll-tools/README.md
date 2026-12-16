# Recoll build inputs

[English](README.md) | [中文](README-zh_CN.md)

This directory stores the reproducible source inputs used to build Recoll's
Windows dependencies. It is intentionally separate from `vendor/recoll`, so a
Recoll upgrade does not overwrite dependency metadata or source archives.

## Contents

- `sources/`: pinned source archives. The checked-in Xapian 1.4.26 archive is
  compiled locally instead of downloaded during each build.
- `ports/`: vcpkg overlay ports that teach vcpkg how to compile the vendored
  archives, including the MSVC build fixes for Xapian.
- `sources.json`: source URL, version, SHA-256 and license metadata.
- `vcpkg.json`: native library dependencies built from source by vcpkg.
- `vcpkg-configuration.json`: pinned vcpkg registry baseline.

The Xapian overlay port is based on the builtin port at the same pinned vcpkg
baseline. The local port replaces its network fetch with `sources/` while
retaining the Windows configure and runtime-compatibility patches.

The build extracts archives and compiles dependencies under `build/`; generated
objects, installed packages, Qt, vcpkg itself, and platform SDKs do not belong
in this directory.

When upgrading a source archive, update both the archive and `sources.json`,
then run the Windows `-DepsOnly` and full build workflows on a clean runner.
