# Vendored 源码

[English](README.md) | 中文

- `recoll/` 保存所有平台构建使用的固定版本 Recoll 源码。
- `recoll-tools/` 保存固定版本的依赖清单和源码归档。
- `recoll-source.json` 记录 Recoll 上游的确切版本和提交。

可使用以下命令更新 Recoll 源码：

```bash
rm -rf vendor/recoll
git clone --branch recoll-v1.44.0 --depth 1 \
  https://framagit.org/medoc92/recoll.git vendor/recoll
```

如果直接把 Recoll 源码文件提交到本仓库，而不是使用 submodule，应先删除其中
嵌套的 `vendor/recoll/.git` 目录。同时必须保留所有上游许可证和版权文件。
