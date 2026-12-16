from __future__ import annotations

import os
import threading
from pathlib import Path
from datetime import UTC, datetime
from typing import Any

from opentool_python.json_loader import OpenToolJsonLoader
from opentool_python.opentool_server import (
    CliTool,
    EventType,
    FunctionNotSupportedException,
    InvalidArgumentsException,
    OpenTool,
)

from .recoll_sdk import RecollSDKError, RecollSearchRequest, RecollSearcher
from .ripgrep_sdk import RipgrepError, RipgrepSearcher


class FileTool(CliTool):
    def __init__(self) -> None:
        self.recoll_confdir: str | None = None
        self.recoll_extra_dbs: list[str] = []
        self.recoll_python_path: str | None = None
        self.recoll_stemming: bool = False
        self.recoll_stemlang: str = "english"
        self.ripgrep_path: str | None = None
        self.ripgrep_max_concurrent: int = 4
        self.current_directory: str = os.getcwd()
        self._state_lock = threading.RLock()
        self._searcher = RecollSearcher()
        self._ripgrep = RipgrepSearcher()

    def init_args(self, args: dict[str, Any] | None) -> dict[str, Any] | None:
        if not isinstance(args, dict):
            return args

        self.recoll_confdir = _none_if_empty(args.get("recollConfdir"))
        self.recoll_python_path = _none_if_empty(args.get("recollPythonPath"))
        self.recoll_stemming = _parse_bool(args.get("recollStemming"), default=False)
        self.recoll_stemlang = str(args.get("recollStemlang", "english"))
        self.ripgrep_path = _none_if_empty(args.get("ripgrepPath"))
        self.ripgrep_max_concurrent = _bounded_int(
            args.get("ripgrepMaxConcurrent"), default=4, min_value=1, max_value=16
        )

        extra_dbs = args.get("recollExtraDb")
        if isinstance(extra_dbs, list):
            self.recoll_extra_dbs = [str(path) for path in extra_dbs if str(path).strip()]
        else:
            self.recoll_extra_dbs = []

        self._searcher = RecollSearcher(recoll_python_path=self.recoll_python_path)
        self._ripgrep = RipgrepSearcher(
            executable=self.ripgrep_path,
            max_concurrent=self.ripgrep_max_concurrent,
        )
        return args

    def call(self, name: str, arguments: dict[str, Any] | None) -> dict[str, Any]:
        if name == "pwd":
            with self._state_lock:
                return {"cwd": self.current_directory}
        if name == "cd":
            if not isinstance(arguments, dict):
                return InvalidArgumentsException(arguments=arguments).to_json()
            target = _none_if_empty(arguments.get("path"))
            if not target:
                return InvalidArgumentsException(arguments=arguments).to_json()
            try:
                with self._state_lock:
                    resolved = self._resolve_path(target)
                    self.current_directory = resolved
            except ValueError as exc:
                return {"code": 400, "message": str(exc)}
            return {"cwd": resolved}
        if name == "ls":
            if arguments is None:
                arguments = {}
            if not isinstance(arguments, dict):
                return InvalidArgumentsException(arguments=arguments).to_json()
            target = _none_if_empty(arguments.get("path"))
            show_hidden = _parse_bool(arguments.get("show_hidden"), default=False)
            max_entries = _bounded_int(arguments.get("max_entries"), default=200, min_value=1, max_value=2000)
            try:
                with self._state_lock:
                    base = self.current_directory if not target else self._resolve_path(target)
            except ValueError as exc:
                return {"code": 400, "message": str(exc)}
            entries: list[dict[str, Any]] = []
            try:
                with os.scandir(base) as it:
                    for entry in it:
                        if not show_hidden and entry.name.startswith("."):
                            continue
                        entries.append(
                            {
                                "name": entry.name,
                                "path": entry.path,
                                "is_dir": entry.is_dir(follow_symlinks=False),
                            }
                        )
                        if len(entries) >= max_entries:
                            break
            except Exception as exc:
                return {"code": 500, "message": f"ls failed: {exc}"}
            entries.sort(key=lambda item: (not item["is_dir"], item["name"].lower()))
            return {"cwd": self.current_directory, "path": base, "entries": entries}
        if name == "tree":
            if arguments is None:
                arguments = {}
            if not isinstance(arguments, dict):
                return InvalidArgumentsException(arguments=arguments).to_json()
            target = _none_if_empty(arguments.get("path"))
            show_hidden = _parse_bool(arguments.get("show_hidden"), default=False)
            max_depth = _bounded_int(arguments.get("max_depth"), default=2, min_value=0, max_value=10)
            max_entries = _bounded_int(arguments.get("max_entries"), default=500, min_value=1, max_value=5000)
            try:
                with self._state_lock:
                    base = self.current_directory if not target else self._resolve_path(target)
            except ValueError as exc:
                return {"code": 400, "message": str(exc)}
            entries: list[dict[str, Any]] = []

            def walk(path: str, depth: int) -> None:
                if len(entries) >= max_entries or depth > max_depth:
                    return
                try:
                    with os.scandir(path) as it:
                        batch = []
                        for entry in it:
                            if not show_hidden and entry.name.startswith("."):
                                continue
                            batch.append(entry)
                        batch.sort(key=lambda item: (not item.is_dir(follow_symlinks=False), item.name.lower()))
                        for entry in batch:
                            if len(entries) >= max_entries:
                                return
                            is_dir = entry.is_dir(follow_symlinks=False)
                            entries.append(
                                {
                                    "name": entry.name,
                                    "path": entry.path,
                                    "is_dir": is_dir,
                                    "depth": depth,
                                }
                            )
                            if is_dir:
                                walk(entry.path, depth + 1)
                except PermissionError:
                    return
                except FileNotFoundError:
                    return

            walk(base, 0)
            return {"cwd": self.current_directory, "path": base, "entries": entries}
        if name == "file_stat":
            if not isinstance(arguments, dict):
                return InvalidArgumentsException(arguments=arguments).to_json()
            target = _none_if_empty(arguments.get("path"))
            if not target:
                return InvalidArgumentsException(arguments=arguments).to_json()
            expanded = os.path.expanduser(target)
            if os.path.isabs(expanded):
                path = os.path.abspath(os.path.normpath(expanded))
            else:
                path = os.path.abspath(os.path.normpath(os.path.join(self.current_directory, expanded)))
            if not os.path.exists(path):
                return {"code": 404, "message": f"path not found: {path}"}
            try:
                st = os.stat(path)
            except Exception as exc:
                return {"code": 500, "message": f"file_stat failed: {exc}"}
            result: dict[str, Any] = {
                "path": path,
                "name": os.path.basename(path),
                "is_dir": os.path.isdir(path),
                "time": datetime.fromtimestamp(int(st.st_mtime), tz=UTC).isoformat().replace("+00:00", "Z"),
                "bytes": int(st.st_size),
            }
            if not result["is_dir"]:
                _, ext = os.path.splitext(path)
                if ext:
                    result["ext"] = ext
            return result
        if name == "search_scope":
            with self._state_lock:
                current_directory = self.current_directory
            return {
                "cwd": current_directory,
                "default_folder": current_directory,
                "recoll_confdir": self.recoll_confdir,
                "recoll_extra_dbs": self.recoll_extra_dbs,
                "folder_arg_overrides_default": True,
            }

        if name == "glob":
            return self._glob(arguments)
        if name == "grep":
            return self._grep(arguments)

        if name == "file":
            return {
                "code": 405,
                "message": "file only supports streamCall. Please use /streamCall.",
            }
        return FunctionNotSupportedException(function_name=name).to_json()

    def stream_call(self, name, arguments, on_event) -> None:
        if name != "file":
            on_event(
                EventType.ERROR,
                FunctionNotSupportedException(function_name=name).to_json(),
            )
            return
        if not isinstance(arguments, dict):
            on_event(EventType.ERROR, InvalidArgumentsException(arguments=arguments).to_json())
            return

        query = str(arguments.get("query", "")).strip()
        if not query:
            on_event(EventType.ERROR, InvalidArgumentsException(arguments=arguments).to_json())
            return

        limit = _bounded_int(arguments.get("limit"), default=20, min_value=1, max_value=200)
        offset = _bounded_int(arguments.get("offset"), default=0, min_value=0, max_value=1_000_000)
        folder = _none_if_empty(arguments.get("folder"))
        with_snippet = _parse_bool(arguments.get("with_snippet"), default=False)

        with self._state_lock:
            current_directory = self.current_directory

        req = RecollSearchRequest(
            query=query,
            limit=limit,
            offset=offset,
            folder=folder or current_directory,
            with_snippet=with_snippet,
            confdir=self.recoll_confdir,
            extra_dbs=self.recoll_extra_dbs,
            stemming=self.recoll_stemming,
            stemlang=self.recoll_stemlang,
        )
        try:
            for item in self._searcher.stream_search(req):
                on_event(EventType.DATA, item)
        except RecollSDKError as exc:
            on_event(EventType.ERROR, {"code": 500, "message": str(exc)})

    def _glob(self, arguments: Any) -> dict[str, Any]:
        if not isinstance(arguments, dict):
            return InvalidArgumentsException(arguments=arguments).to_json()
        pattern = _required_string(arguments.get("pattern"))
        if pattern is None:
            return _argument_error("glob requires a non-empty string `pattern`.")
        exclude, error = _string_list(arguments.get("exclude"), "exclude")
        if error:
            return _argument_error(error)
        with self._state_lock:
            current_directory = self.current_directory
        try:
            root = _resolve_existing_path(_none_if_empty(arguments.get("path")), current_directory)
        except ValueError as exc:
            return {"code": 404, "error_type": "path_not_found", "message": str(exc)}
        if not os.path.isdir(root):
            return {"code": 400, "error_type": "invalid_path", "message": f"glob path is not a directory: {root}"}
        limit = _bounded_int(arguments.get("limit"), default=200, min_value=1, max_value=5000)
        timeout_ms = _bounded_int(arguments.get("timeout_ms"), default=10000, min_value=1, max_value=60000)
        try:
            result = self._ripgrep.glob(
                root=root,
                pattern=pattern,
                exclude=exclude,
                show_hidden=_parse_bool(arguments.get("show_hidden"), default=False),
                respect_ignore=_parse_bool(arguments.get("respect_ignore"), default=True),
                limit=limit,
                timeout_ms=timeout_ms,
            )
            return {"cwd": current_directory, "path": root, **result}
        except RipgrepError as exc:
            return {"code": exc.code, "error_type": exc.error_type, "message": str(exc)}

    def _grep(self, arguments: Any) -> dict[str, Any]:
        if not isinstance(arguments, dict):
            return InvalidArgumentsException(arguments=arguments).to_json()
        pattern = _required_string(arguments.get("pattern"))
        if pattern is None:
            return _argument_error("grep requires a non-empty string `pattern`.")
        globs, error = _string_list(arguments.get("glob"), "glob")
        if error:
            return _argument_error(error)
        exclude, error = _string_list(arguments.get("exclude"), "exclude")
        if error:
            return _argument_error(error)
        with self._state_lock:
            current_directory = self.current_directory
        try:
            target_path = _resolve_existing_path(_none_if_empty(arguments.get("path")), current_directory)
        except ValueError as exc:
            return {"code": 404, "error_type": "path_not_found", "message": str(exc)}

        if os.path.isdir(target_path):
            root = target_path
            target = "."
        else:
            if not os.path.isfile(target_path):
                return {"code": 400, "error_type": "invalid_path", "message": f"grep path is not a regular file or directory: {target_path}"}
            root = os.path.dirname(target_path)
            target = target_path
        limit = _bounded_int(arguments.get("limit"), default=200, min_value=1, max_value=5000)
        timeout_ms = _bounded_int(arguments.get("timeout_ms"), default=10000, min_value=1, max_value=60000)
        try:
            result = self._ripgrep.grep(
                root=root,
                target=target,
                pattern=pattern,
                globs=globs,
                exclude=exclude,
                fixed_strings=_parse_bool(arguments.get("fixed_strings"), default=False),
                case_sensitive=_parse_bool(arguments.get("case_sensitive"), default=True),
                show_hidden=_parse_bool(arguments.get("show_hidden"), default=False),
                respect_ignore=_parse_bool(arguments.get("respect_ignore"), default=True),
                limit=limit,
                timeout_ms=timeout_ms,
            )
            return {"cwd": current_directory, "path": target_path, **result}
        except RipgrepError as exc:
            return {"code": exc.code, "error_type": exc.error_type, "message": str(exc)}

    def dispose(self) -> None:
        self._ripgrep.close()

    def _resolve_path(self, path: str) -> str:
        expanded = os.path.expanduser(path)
        if os.path.isabs(expanded):
            candidate = expanded
        else:
            candidate = os.path.join(self.current_directory, expanded)
        normalized = os.path.abspath(os.path.normpath(candidate))
        if not os.path.exists(normalized):
            raise ValueError(f"path not found: {normalized}")
        if not os.path.isdir(normalized):
            raise ValueError(f"path is not a directory: {normalized}")
        return normalized

    def load(self) -> OpenTool | None:
        json_path = Path(__file__).parent / "file_tool.json"
        return OpenToolJsonLoader().load_from_file(str(json_path))


def _bounded_int(value: Any, default: int, min_value: int, max_value: int) -> int:
    if value is None:
        return default
    try:
        int_value = int(value)
    except (TypeError, ValueError):
        return default
    return max(min_value, min(max_value, int_value))


def _parse_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"1", "true", "yes", "on"}:
            return True
        if lowered in {"0", "false", "no", "off"}:
            return False
    return default


def _none_if_empty(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _required_string(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    return value if value.strip() else None


def _string_list(value: Any, name: str) -> tuple[list[str], str | None]:
    if value is None:
        return [], None
    if not isinstance(value, list) or any(not isinstance(item, str) or not item.strip() for item in value):
        return [], f"`{name}` must be an array of non-empty strings."
    return value, None


def _argument_error(message: str) -> dict[str, Any]:
    return {"code": 400, "error_type": "invalid_arguments", "message": message}


def _resolve_existing_path(path: str | None, current_directory: str) -> str:
    expanded = os.path.expanduser(path or current_directory)
    if os.path.isabs(expanded):
        candidate = expanded
    else:
        candidate = os.path.join(current_directory, expanded)
    normalized = os.path.abspath(os.path.normpath(candidate))
    if not os.path.exists(normalized):
        raise ValueError(f"path not found: {normalized}")
    return normalized
