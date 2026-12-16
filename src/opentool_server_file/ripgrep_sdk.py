from __future__ import annotations

import base64
import binascii
import json
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, BinaryIO, Iterator


MAX_OUTPUT_BYTES = 8 * 1024 * 1024
MAX_RECORD_BYTES = 1024 * 1024
MAX_DISPLAY_TEXT_BYTES = 16 * 1024
MAX_STDERR_BYTES = 64 * 1024


class RipgrepError(Exception):
    def __init__(self, message: str, *, code: int = 500, error_type: str = "ripgrep_failed") -> None:
        super().__init__(message)
        self.code = code
        self.error_type = error_type


class _RecordTooLarge(Exception):
    pass


class RipgrepSearcher:
    def __init__(self, executable: str | None = None, max_concurrent: int = 4) -> None:
        self._executable_setting = executable
        self._slots = threading.BoundedSemaphore(max(1, max_concurrent))
        self._active: set[subprocess.Popen[bytes]] = set()
        self._active_lock = threading.Lock()

    def glob(
        self,
        *,
        root: str,
        pattern: str,
        exclude: list[str],
        show_hidden: bool,
        respect_ignore: bool,
        limit: int,
        timeout_ms: int,
    ) -> dict[str, Any]:
        args = ["--no-config", "--files", "--null", "--color=never"]
        self._append_traversal_options(
            args,
            show_hidden=show_hidden,
            respect_ignore=respect_ignore,
        )
        args.extend(["--glob", pattern])
        for glob_pattern in exclude:
            args.extend(["--glob", f"!{glob_pattern}"])
        args.extend(["--", "."])

        paths: list[dict[str, str]] = []

        def append_path(record: bytes) -> bool:
            paths.append(_path_result(record, root))
            return True

        result = self._run(
            args,
            root=root,
            delimiter=b"\0",
            timeout_ms=timeout_ms,
            result_limit=limit,
            on_record=append_path,
        )
        return _public_result("files", paths, result, limit=limit)

    def grep(
        self,
        *,
        root: str,
        target: str,
        pattern: str,
        globs: list[str],
        exclude: list[str],
        fixed_strings: bool,
        case_sensitive: bool,
        show_hidden: bool,
        respect_ignore: bool,
        limit: int,
        timeout_ms: int,
    ) -> dict[str, Any]:
        args = ["--no-config", "--json", "--color=never"]
        if fixed_strings:
            args.append("--fixed-strings")
        args.append("--case-sensitive" if case_sensitive else "--ignore-case")
        self._append_traversal_options(
            args,
            show_hidden=show_hidden,
            respect_ignore=respect_ignore,
        )
        for glob_pattern in globs:
            args.extend(["--glob", glob_pattern])
        for glob_pattern in exclude:
            args.extend(["--glob", f"!{glob_pattern}"])
        args.extend(["-e", pattern, "--", target])

        matches: list[dict[str, Any]] = []

        def append_match(record: bytes) -> bool:
            try:
                event = json.loads(record)
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise RipgrepError(f"Could not parse ripgrep JSON output: {exc}") from exc
            if event.get("type") == "message":
                data = event.get("data", {})
                message = _json_text(data.get("message")) or "ripgrep reported a scan error"
                path = _json_path(data.get("path")) if data.get("path") else None
                if path:
                    message = f"{path}: {message}"
                matches.append({"_warning": message})
                return False
            if event.get("type") != "match":
                return False

            data = event.get("data", {})
            raw_path = _json_bytes(data.get("path"))
            raw_text = _json_bytes(data.get("lines"))
            raw_text = raw_text.rstrip(b"\r\n")
            text_truncated = len(raw_text) > MAX_DISPLAY_TEXT_BYTES
            shown_text = raw_text[:MAX_DISPLAY_TEXT_BYTES]
            item = _path_result(raw_path, root)
            item.update(
                {
                    "line_number": data.get("line_number"),
                    "text": shown_text.decode("utf-8", errors="replace"),
                    "text_truncated": text_truncated,
                }
            )
            try:
                raw_text.decode("utf-8")
            except UnicodeDecodeError:
                item["text_base64"] = base64.b64encode(raw_text).decode("ascii")
            matches.append(item)
            return True

        result = self._run(
            args,
            root=root,
            delimiter=b"\n",
            timeout_ms=timeout_ms,
            result_limit=limit,
            on_record=append_match,
        )
        warnings = result["warnings"]
        actual_matches = [item for item in matches if "_warning" not in item]
        warnings.extend(item["_warning"] for item in matches if "_warning" in item)
        return _public_result("matches", actual_matches, result, warnings=warnings, limit=limit)

    def close(self) -> None:
        with self._active_lock:
            active = list(self._active)
        for process in active:
            _terminate(process)

    @staticmethod
    def _append_traversal_options(
        args: list[str],
        *,
        show_hidden: bool,
        respect_ignore: bool,
    ) -> None:
        if show_hidden:
            args.append("--hidden")
        if not respect_ignore:
            args.append("--no-ignore")

    def _executable(self) -> str:
        if self._executable_setting:
            candidate = Path(self._executable_setting).expanduser()
            if not candidate.is_file():
                raise RipgrepError(
                    f"ripgrep executable was not found: {candidate}",
                    code=503,
                    error_type="ripgrep_unavailable",
                )
            return str(candidate.resolve())

        if getattr(sys, "frozen", False):
            bundle_root = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
            executable_name = "rg.exe" if os.name == "nt" else "rg"
            bundled = bundle_root / "ripgrep_runtime" / executable_name
            if bundled.is_file():
                return str(bundled)

        found = shutil.which("rg")
        if found:
            return found
        raise RipgrepError(
            "ripgrep is unavailable. Add `rg` to PATH or configure --ripgrepPath.",
            code=503,
            error_type="ripgrep_unavailable",
        )

    def _run(
        self,
        args: list[str],
        *,
        root: str,
        delimiter: bytes,
        timeout_ms: int,
        result_limit: int,
        on_record,
    ) -> dict[str, Any]:
        if not self._slots.acquire(timeout=timeout_ms / 1000):
            raise RipgrepError(
                "All ripgrep search slots are busy.",
                code=503,
                error_type="search_busy",
            )

        process: subprocess.Popen[bytes] | None = None
        stderr_capture = bytearray()
        timed_out = threading.Event()
        state: dict[str, Any] = {"truncated": False, "stop_reason": None, "output_bytes": 0}
        warnings: list[str] = []
        count = 0
        try:
            try:
                process = subprocess.Popen(
                    [self._executable(), *args],
                    cwd=root,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    shell=False,
                )
            except OSError as exc:
                raise RipgrepError(
                    f"Could not start ripgrep: {exc}",
                    code=503,
                    error_type="ripgrep_unavailable",
                ) from exc

            with self._active_lock:
                self._active.add(process)

            def drain_stderr() -> None:
                assert process is not None and process.stderr is not None
                while True:
                    chunk = process.stderr.read(4096)
                    if not chunk:
                        break
                    remaining = MAX_STDERR_BYTES - len(stderr_capture)
                    if remaining > 0:
                        stderr_capture.extend(chunk[:remaining])

            stderr_thread = threading.Thread(target=drain_stderr, daemon=True)
            stderr_thread.start()

            def watch_timeout() -> None:
                assert process is not None
                try:
                    process.wait(timeout=timeout_ms / 1000)
                except subprocess.TimeoutExpired:
                    timed_out.set()
                    _terminate(process)

            timeout_thread = threading.Thread(target=watch_timeout, daemon=True)
            timeout_thread.start()

            assert process.stdout is not None
            try:
                for record in _iter_delimited(process.stdout, delimiter):
                    state["output_bytes"] += len(record) + len(delimiter)
                    if len(record) > MAX_RECORD_BYTES or state["output_bytes"] > MAX_OUTPUT_BYTES:
                        state["truncated"] = True
                        state["stop_reason"] = "output_limit"
                        _terminate(process)
                        break
                    has_result = on_record(record)
                    if not has_result:
                        continue
                    count += 1
                    if count > result_limit:
                        state["truncated"] = True
                        state["stop_reason"] = "limit"
                        _terminate(process)
                        break
            except _RecordTooLarge:
                state["truncated"] = True
                state["stop_reason"] = "output_limit"
                _terminate(process)

            if timed_out.is_set() and state["stop_reason"] is None:
                state["truncated"] = True
                state["stop_reason"] = "timeout"
            process.wait()
            timeout_thread.join(timeout=0.1)
            stderr_thread.join(timeout=2)
            if stderr_capture:
                stderr_text = stderr_capture.decode("utf-8", errors="replace").strip()
                if stderr_text:
                    warnings.extend(line for line in stderr_text.splitlines() if line.strip())

            return_code = process.returncode
            if return_code not in (0, 1) and state["stop_reason"] is None:
                detail = "\n".join(warnings) or f"ripgrep exited with status {return_code}"
                lowered_detail = detail.lower()
                if (
                    "regex parse error" in lowered_detail
                    or "glob parse error" in lowered_detail
                    or "error parsing glob" in lowered_detail
                ):
                    raise RipgrepError(detail, code=400, error_type="invalid_pattern")
                if count == 0:
                    raise RipgrepError(detail)
                state["stop_reason"] = "scan_error"

            complete = state["stop_reason"] is None and not warnings
            return {
                "complete": complete,
                "truncated": state["truncated"],
                "stop_reason": state["stop_reason"] or ("scan_error" if warnings else None),
                "warnings": warnings,
                "seen": min(count, result_limit),
            }
        finally:
            if process is not None:
                with self._active_lock:
                    self._active.discard(process)
                if process.poll() is None:
                    _terminate(process)
                if process.stdout is not None:
                    process.stdout.close()
                if process.stderr is not None:
                    process.stderr.close()
            self._slots.release()


def _iter_delimited(stream: BinaryIO, delimiter: bytes) -> Iterator[bytes]:
    buffer = bytearray()
    while True:
        chunk = stream.read(8192)
        if not chunk:
            if buffer:
                yield bytes(buffer)
            return
        buffer.extend(chunk)
        while True:
            index = buffer.find(delimiter)
            if index < 0:
                break
            if index > MAX_RECORD_BYTES:
                raise _RecordTooLarge
            record = bytes(buffer[:index])
            del buffer[: index + len(delimiter)]
            yield record
        if len(buffer) > MAX_RECORD_BYTES:
            raise _RecordTooLarge


def _terminate(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=0.5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def _path_result(raw_path: bytes, root: str) -> dict[str, str]:
    path = os.fsdecode(raw_path)
    if not os.path.isabs(path):
        path = os.path.abspath(os.path.join(root, path))
    result = {"path": path}
    try:
        os.fsencode(path).decode("utf-8")
    except UnicodeDecodeError:
        result["path_base64"] = base64.b64encode(os.fsencode(path)).decode("ascii")
    return result


def _json_bytes(value: Any) -> bytes:
    if not isinstance(value, dict):
        return b""
    if isinstance(value.get("text"), str):
        return value["text"].encode("utf-8")
    if isinstance(value.get("bytes"), str):
        try:
            return base64.b64decode(value["bytes"], validate=True)
        except (ValueError, binascii.Error):
            return b""
    return b""


def _json_text(value: Any) -> str | None:
    if value is None:
        return None
    return _json_bytes(value).decode("utf-8", errors="replace")


def _json_path(value: Any) -> str | None:
    raw_path = _json_bytes(value)
    return os.fsdecode(raw_path) if raw_path else None


def _public_result(
    field: str,
    items: list[dict[str, Any]],
    execution: dict[str, Any],
    *,
    warnings: list[str] | None = None,
    limit: int,
) -> dict[str, Any]:
    result_items = items[:limit]
    output_warnings = warnings if warnings is not None else list(execution["warnings"])
    complete = execution["complete"] and not output_warnings
    return {
        field: result_items,
        "returned": len(result_items),
        "complete": complete,
        "truncated": execution["truncated"],
        "stop_reason": execution["stop_reason"] or ("scan_error" if output_warnings else None),
        "warnings": output_warnings,
    }
