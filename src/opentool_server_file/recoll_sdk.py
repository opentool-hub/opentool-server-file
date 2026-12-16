from __future__ import annotations

import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
import os
from typing import Any, Iterator
from urllib.parse import unquote, urlparse


DEFAULT_RECOLL_PYTHON_PATH = (
    Path(__file__).resolve().parents[2]
    / "vendor"
    / "recoll"
    / "src"
    / "python"
    / "recoll"
)
BUNDLED_RECOLL_DATA_PATH = Path("recoll_runtime") / "share" / "recoll"


@dataclass
class RecollSearchRequest:
    query: str
    limit: int = 20
    offset: int = 0
    folder: str | None = None
    with_snippet: bool = False
    confdir: str | None = None
    extra_dbs: list[str] | None = None
    stemming: bool = False
    stemlang: str = "english"


class RecollSDKError(Exception):
    pass


class RecollSearcher:
    def __init__(self, recoll_python_path: str | None = None) -> None:
        if recoll_python_path:
            self._recoll_python_path = recoll_python_path
        elif getattr(sys, "frozen", False):
            self._recoll_python_path = None
        else:
            self._recoll_python_path = str(DEFAULT_RECOLL_PYTHON_PATH)

    def _load_recoll_module(self):
        _configure_bundled_recoll_runtime()
        if self._recoll_python_path:
            normalized = str(Path(self._recoll_python_path).expanduser().resolve())
            if normalized not in sys.path:
                sys.path.insert(0, normalized)

        try:
            from recoll import _recoll as recoll_sdk  # type: ignore
        except Exception as exc:  # pragma: no cover - depends on host env
            raise RecollSDKError(
                "Recoll Python SDK is unavailable. Ensure vendor/recoll is present, "
                "recoll._recoll is built, and the bundled Recoll module is importable."
            ) from exc
        return recoll_sdk

    def stream_search(self, req: RecollSearchRequest) -> Iterator[dict[str, Any]]:
        recoll_sdk = self._load_recoll_module()

        try:
            db = recoll_sdk.connect(
                confdir=req.confdir or "",
                extra_dbs=req.extra_dbs or [],
            )
            query = db.query()
            query.execute(
                req.query,
                stemming=1 if req.stemming else 0,
                stemlang=req.stemlang,
            )

            # Recoll Query API doesn't expose random offset fetch in one call.
            for _ in range(req.offset):
                skipped = query.fetchone()
                if skipped is None:
                    break

            folder_filter = _normalize_folder(req.folder)
            skipped_filtered = 0
            emitted = 0
            while emitted < req.limit:
                doc = query.fetchone()
                if doc is None:
                    break
                item = self._doc_to_item(doc)
                if not _in_folder(item.get("path"), folder_filter):
                    continue
                if skipped_filtered < req.offset:
                    skipped_filtered += 1
                    continue
                if req.with_snippet:
                    try:
                        item["snippet"] = _none_if_empty(query.makedocabstract(doc))
                    except Exception:
                        pass
                yield _compact_dict(item)
                emitted += 1
        except RecollSDKError:
            raise
        except Exception as exc:
            raise RecollSDKError(f"Recoll search failed: {exc}") from exc

    @staticmethod
    def _doc_to_item(doc: Any) -> dict[str, Any]:
        url = getattr(doc, "url", None)
        return {
            "path": RecollSearcher._path_from_url(url),
            "title": _none_if_empty(getattr(doc, "title", None)),
            "mime": _none_if_empty(getattr(doc, "mimetype", None)),
            "time": RecollSearcher._mtime_to_datetime(getattr(doc, "mtime", None)),
            "bytes": RecollSearcher._pick_size(doc),
            "relevancy_rating": _none_if_empty(getattr(doc, "relevancyrating", None)),
            "ipath": _none_if_empty(getattr(doc, "ipath", None)),
        }

    @staticmethod
    def _path_from_url(url: str | None) -> str | None:
        if not url:
            return None
        parsed = urlparse(url)
        if parsed.scheme != "file":
            return None
        return unquote(parsed.path)

    @staticmethod
    def _pick_size(doc: Any) -> int | None:
        for key in ("dbytes", "fbytes", "size"):
            value = getattr(doc, key, None)
            if value in (None, ""):
                continue
            try:
                return int(value)
            except (ValueError, TypeError):
                continue
        return None

    @staticmethod
    def _mtime_to_datetime(value: Any) -> str | None:
        if value in (None, ""):
            return None
        try:
            seconds = int(str(value).strip())
        except (ValueError, TypeError):
            return None
        if seconds <= 0:
            return None
        return datetime.fromtimestamp(seconds, tz=UTC).isoformat().replace("+00:00", "Z")


def _none_if_empty(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _configure_bundled_recoll_runtime() -> None:
    if not getattr(sys, "frozen", False):
        return
    bundle_root = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    data_path = bundle_root / BUNDLED_RECOLL_DATA_PATH
    if data_path.is_dir():
        os.environ.setdefault("RECOLL_DATADIR", str(data_path))


def _compact_dict(data: dict[str, Any]) -> dict[str, Any]:
    compact: dict[str, Any] = {}
    for key, value in data.items():
        if value is None:
            continue
        if isinstance(value, str) and value == "":
            continue
        compact[key] = value
    return compact


def _normalize_folder(folder: str | None) -> str | None:
    if not folder:
        return None
    text = folder.strip()
    if not text:
        return None
    expanded = os.path.expanduser(text)
    return os.path.normpath(os.path.abspath(expanded))


def _in_folder(path: str | None, folder: str | None) -> bool:
    if folder is None:
        return True
    if not path:
        return False
    normalized_path = os.path.normpath(os.path.abspath(path))
    if normalized_path == folder:
        return True
    return normalized_path.startswith(folder + os.sep)
