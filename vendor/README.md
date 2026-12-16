# Vendored sources

[English](README.md) | [中文](README-zh_CN.md)

- `recoll/` contains the pinned Recoll source used for every platform build.
- `recoll-tools/` contains pinned dependency manifests and source archives.
- `recoll-source.json` records the exact Recoll upstream version and revision.

Refresh it with:

```bash
rm -rf vendor/recoll
git clone --branch recoll-v1.44.0 --depth 1 \
  https://framagit.org/medoc92/recoll.git vendor/recoll
```

If Recoll is committed directly instead of stored as a submodule, remove its
nested `.git` directory before adding it to this repository. Preserve all
upstream license and copyright files.
