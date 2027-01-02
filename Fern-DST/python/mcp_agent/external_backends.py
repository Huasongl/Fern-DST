"""Event-driven external agent backends (Claude Code, Codex CLI, Antigravity CLI, DSH CLI/HTTP)."""
from __future__ import annotations

import atexit
import json
import os
from pathlib import Path
import queue
import shlex
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request

from executor.board_contract import AssignmentIdentityError, team_plan_json_schema
from mcp_agent.agent_memory import DEFAULT_MEMORY_ROOT, sanitize_slug, sanitize_world_id
from mcp_agent.companion_planner import (
    COMPACT_RULES,
    CompanionPlanningError,
    companion_profile,
    slim_planning_context,
    validate_team_plan,
)

BACKENDS = ("deepseek", "claude", "codex", "agy", "dsh", "dsh-http")
DEFAULT_TIMEOUT_SECONDS = 120


def extract_json_object(text: str) -> dict:
    """Extract the first valid JSON object from raw or markdown-fenced model output."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("External agent returned empty output")
    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except ValueError:
        pass
    decoder = json.JSONDecoder()
    candidates: list[dict] = []
    for idx, ch in enumerate(cleaned):
        if ch == "{":
            try:
                parsed, _ = decoder.raw_decode(cleaned[idx:])
                if isinstance(parsed, dict):
                    if "assignments" in parsed:
                        return parsed
                    candidates.append(parsed)
            except ValueError:
                continue
    if candidates:
        return candidates[0]
    raise ValueError(f"Could not parse JSON object from external agent output: {cleaned[:200]}")


def _resolve_command(default_bin: str, override: str | None = None) -> list[str]:
    if override:
        parts = shlex.split(override, posix=(os.name != "nt"))
        if os.name == "nt":
            parts = [p[1:-1] if len(p) >= 2 and p[0] == p[-1] and p[0] in {'"', "'"} else p for p in parts]
        if not parts:
            raise ValueError("Empty --backend-cmd")
        resolved = shutil.which(parts[0])
        if resolved:
            parts[0] = resolved
    else:
        resolved = shutil.which(default_bin)
        parts = [resolved or default_bin]
    if os.name == "nt" and parts[0].lower().endswith(".ps1"):
        for ext in (".cmd", ".exe", ".bat"):
            sibling = Path(parts[0]).with_suffix(ext)
            if sibling.is_file():
                parts[0] = str(sibling)
                break
        else:
            parts = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", *parts]
    return parts


def _run_cancellable(
    cmd: list[str],
    *,
    input_text: str | None = None,
    cancel=None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    cwd: str | None = None,
) -> tuple[int, str, str]:
    """Run a CLI command and terminate it promptly if a newer game intent cancels planning."""
    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE if input_text is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=cwd,
        )
    except FileNotFoundError as exc:
        raise RuntimeError(
            f"External backend command not found: {cmd[0]!r}. "
            "Check PATH or pass --backend-cmd <executable> (for DSH HTTP use --backend dsh-http --dsh-url <url>)."
        ) from exc
    import threading as _threading
    if input_text is not None and proc.stdin is not None:
        def _feed():
            try:
                proc.stdin.write(input_text)
            except OSError:
                pass
            finally:
                try:
                    proc.stdin.close()
                except OSError:
                    pass
        _threading.Thread(target=_feed, daemon=True).start()
    stdout_chunks: list[str] = []
    stderr_chunks: list[str] = []

    def _drain(stream, bucket: list[str]):
        if stream is None:
            return
        try:
            data = stream.read()
            if data:
                bucket.append(data)
        except OSError:
            pass
        finally:
            try:
                stream.close()
            except OSError:
                pass

    t_out = _threading.Thread(target=_drain, args=(proc.stdout, stdout_chunks), daemon=True)
    t_err = _threading.Thread(target=_drain, args=(proc.stderr, stderr_chunks), daemon=True)
    t_out.start()
    t_err.start()
    deadline = time.monotonic() + timeout
    try:
        while True:
            if cancel is not None and cancel.is_set():
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                raise RuntimeError("Planning superseded by newer player intent")
            code = proc.poll()
            if code is not None:
                t_out.join(timeout=2)
                t_err.join(timeout=2)
                return code, "".join(stdout_chunks), "".join(stderr_chunks)
            if time.monotonic() >= deadline:
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                t_out.join(timeout=1)
                t_err.join(timeout=1)
                partial = ("".join(stderr_chunks) or "".join(stdout_chunks))[:240]
                suffix = f" ({partial})" if partial else ""
                raise RuntimeError(f"External agent CLI timed out after {timeout:.0f}s{suffix}")
            time.sleep(0.1)
    except Exception:
        if proc.poll() is None:
            proc.kill()
        raise


class SessionStore:
    """Persist external CLI session IDs per world_id and backend so saves resume cleanly."""

    def __init__(self, *, root: Path | None = None):
        self.root = Path(root) if root is not None else DEFAULT_MEMORY_ROOT

    def _path(self, world_id: str | None, backend: str, role: str) -> Path | None:
        wid = sanitize_world_id(world_id)
        if not wid:
            return None
        return self.root / "worlds" / wid / f"external_{sanitize_slug(backend)}_{sanitize_slug(role)}.json"

    def get(self, world_id: str | None, backend: str, role: str) -> str | None:
        path = self._path(world_id, backend, role)
        if not path or not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            sid = data.get("session_id")
            return sid if isinstance(sid, str) and sid.strip() else None
        except (OSError, ValueError):
            return None

    def save(self, world_id: str | None, backend: str, role: str, session_id: str | None) -> None:
        if not session_id:
            return
        path = self._path(world_id, backend, role)
        if not path:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps({"session_id": session_id, "backend": backend, "role": role}, indent=2), encoding="utf-8")
        tmp.replace(path)


class _PersistentAgySession:
    """Long-lived `agy --input-format stream-json --output-format stream-json` worker process."""

    def __init__(
        self,
        cmd: list[str],
        *,
        schema_path: Path | None = None,
        schema_key: str = "",
        world_key: str | None = None,
    ):
        self.cmd = list(cmd)
        self.schema_path = schema_path
        self.schema_key = schema_key
        self.world_key = world_key
        self.proc = subprocess.Popen(
            self.cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        self.events: queue.Queue[str | None] = queue.Queue()
        self.stderr_tail: list[str] = []
        self._closed = False
        threading.Thread(target=self._read_stdout, daemon=True).start()
        threading.Thread(target=self._drain_stderr, daemon=True).start()

    def _read_stdout(self) -> None:
        stream = self.proc.stdout
        if stream is None:
            self.events.put(None)
            return
        try:
            for line in stream:
                self.events.put(line)
        except OSError:
            pass
        finally:
            try:
                stream.close()
            except OSError:
                pass
            self.events.put(None)

    def _drain_stderr(self) -> None:
        stream = self.proc.stderr
        if stream is None:
            return
        try:
            for line in stream:
                self.stderr_tail.append(line)
                if len(self.stderr_tail) > 40:
                    del self.stderr_tail[:-40]
        except OSError:
            pass
        finally:
            try:
                stream.close()
            except OSError:
                pass

    def is_alive(self) -> bool:
        return not self._closed and self.proc.poll() is None

    def send_turn(self, prompt: str, *, session_id: str | None, cancel, timeout: float) -> tuple[str, str | None]:
        if not self.is_alive() or self.proc.stdin is None:
            raise RuntimeError("Persistent agy process is not running")
        payload = json.dumps({"event": "user", "message": {"content": prompt}}, ensure_ascii=False) + "\n"
        try:
            self.proc.stdin.write(payload)
            self.proc.stdin.flush()
        except OSError as exc:
            self.close()
            raise RuntimeError(f"Failed writing to persistent agy stdin: {exc}") from exc

        deadline = time.monotonic() + timeout
        new_sid = session_id
        deltas: list[str] = []
        while True:
            if cancel is not None and cancel.is_set():
                self.close()
                raise RuntimeError("Planning superseded by newer player intent")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self.close()
                tail = "".join(self.stderr_tail)[-240:].strip()
                suffix = f" ({tail})" if tail else ""
                raise RuntimeError(f"External agent CLI timed out after {timeout:.0f}s{suffix}")
            try:
                line = self.events.get(timeout=min(0.1, remaining))
            except queue.Empty:
                continue
            if line is None:
                code = self.proc.poll()
                tail = "".join(self.stderr_tail)[-300:].strip()
                self.close()
                raise RuntimeError(f"agy stream-json process exited (code={code}): {tail or 'EOF'}")
            raw_line = line.strip()
            if not raw_line:
                continue
            try:
                obj = json.loads(raw_line)
            except ValueError:
                continue
            if not isinstance(obj, dict):
                continue
            ev = obj.get("event") or obj.get("type")
            if isinstance(obj.get("conversation_id"), str):
                new_sid = obj["conversation_id"]
            if ev == "init":
                init_body = obj.get("init") if isinstance(obj.get("init"), dict) else obj
                if isinstance(init_body.get("conversation_id"), str):
                    new_sid = init_body["conversation_id"]
                continue
            if ev == "step_update":
                su = obj.get("step_update") if isinstance(obj.get("step_update"), dict) else obj
                delta = su.get("text_delta")
                if isinstance(delta, str) and delta:
                    deltas.append(delta)
                continue
            if ev == "error" or (obj.get("error") and ev != "result"):
                err = obj.get("message") or obj.get("error") or raw_line[:240]
                raise RuntimeError(f"agy stream-json error: {err}")
            if ev == "result":
                res = obj.get("result") if isinstance(obj.get("result"), dict) else obj
                if isinstance(res.get("conversation_id"), str):
                    new_sid = res["conversation_id"]
                elif isinstance(res.get("session_id"), str):
                    new_sid = res["session_id"]
                status = str(res.get("status") or "").upper()
                if res.get("error") or status in {"FAILED", "ERROR", "CANCELED", "CANCELLED"}:
                    detail = res.get("message") or res.get("error") or raw_line[:240]
                    err_code = status or res.get("error")
                    raise RuntimeError(f"agy CLI error ({err_code}): {detail}")
                if isinstance(res.get("structured_output"), dict):
                    return json.dumps(res["structured_output"], ensure_ascii=False), new_sid
                for key in ("response", "result", "text", "output", "content", "message"):
                    val = res.get(key)
                    if isinstance(val, str) and val.strip():
                        return val, new_sid
                if deltas:
                    return "".join(deltas), new_sid
                return raw_line, new_sid

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            if self.proc.stdin is not None:
                self.proc.stdin.close()
        except OSError:
            pass
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        if self.schema_path is not None:
            try:
                self.schema_path.unlink(missing_ok=True)
            except OSError:
                pass


class ExternalAgentBackend:
    """Adapter that routes game planning events to Claude Code, Codex CLI, Antigravity CLI, or DSH."""

    def __init__(
        self,
        backend: str,
        *,
        role: str = "companion",
        command: str | None = None,
        model: str | None = None,
        effort: str | None = None,
        dsh_url: str | None = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        memory_root: Path | None = None,
    ):
        if backend not in {"claude", "codex", "agy", "dsh", "dsh-http"}:
            raise ValueError(f"Unsupported external backend: {backend}")
        self.backend = backend
        self.role = role
        self.command = command
        self.model = model
        self.effort = effort.strip() if isinstance(effort, str) and effort.strip() else None
        self.dsh_url = dsh_url or os.getenv("DSH_CALLBACK_URL")
        self.timeout = timeout
        self.sessions = SessionStore(root=memory_root)
        self.error_handler = None
        self._agy_worker: _PersistentAgySession | None = None
        self._agy_stream_supported = True
        self._agy_lock = threading.Lock()
        atexit.register(self.close)
        if backend == "dsh-http" and not self.dsh_url:
            raise ValueError("dsh-http backend requires --dsh-url or DSH_CALLBACK_URL")

    def close(self) -> None:
        with self._agy_lock:
            if self._agy_worker is not None:
                self._agy_worker.close()
                self._agy_worker = None

    def set_error_handler(self, handler):
        self.error_handler = handler

    def set_query_handler(self, _handler):
        pass

    def _build_companion_prompt(self, context: dict, session_id: str | None) -> str:
        req_ids = context.get("request_ids") or list((context.get("members") or {}).keys())
        sample_id = req_ids[0] if req_ids else "buddy1"
        header = (
            "You are the Don't Starve Together companion coordinator.\n"
            "You may use read-only/memory tools if genuinely needed, but avoid modifying project source code or delaying urgent game responses unnecessarily.\n"
            "Your final response MUST be ONLY a single valid JSON object with top-level key \"assignments\" keyed by every buddy_id in request_ids.\n"
            f"Example (work): {{\"assignments\": {{\"{sample_id}\": {{\"reply\": \"...\", \"tasks\": [...]}}}}}} (1-6 tasks per actor)\n"
            f"Example (reply only): {{\"assignments\": {{\"{sample_id}\": {{\"reply\": \"...\", \"outcome\": \"reply\"}}}}}}\n"
            + COMPACT_RULES
            + "\n"
            + ("" if session_id else companion_profile(compact=True) + "\n")
        )
        return header + "\nCurrent game planning event JSON:\n" + json.dumps(
            slim_planning_context(context, include_supported_recipes=True),
            ensure_ascii=False, separators=(",", ":"),
        )

    def _write_temp_file(self, prefix: str, suffix: str, content: str) -> Path:
        tmp_dir = self.sessions.root / "tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        # Workers in this process can start within the same Windows clock tick.
        # Reserve the path exclusively and close it before the CLI opens it.
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=tmp_dir, prefix=f"{prefix}_{os.getpid()}_",
            suffix=suffix, delete=False,
        ) as stream:
            path = Path(stream.name)
            try:
                stream.write(content)
                stream.flush()
            except BaseException:
                stream.close()
                path.unlink(missing_ok=True)
                raise
        return path

    def _invoke_claude(self, prompt: str, session_id: str | None, cancel, *, schema: dict | None = None) -> tuple[str, str | None]:
        cmd = _resolve_command("claude", self.command)
        cmd.extend(["-p", "--output-format", "json"])
        if schema is not None:
            cmd.extend(["--json-schema", json.dumps(schema, ensure_ascii=False, separators=(",", ":"))])
        if session_id:
            cmd.extend(["--resume", session_id])
        if self.model:
            cmd.extend(["--model", self.model])
        if self.effort:
            cmd.extend(["--effort", self.effort])
        code, stdout, stderr = _run_cancellable(cmd, input_text=prompt, cancel=cancel, timeout=self.timeout)
        if code != 0:
            raise RuntimeError(f"claude CLI failed (exit {code}): {(stderr or stdout)[:300]}")
        try:
            envelope = json.loads(stdout.strip())
            if isinstance(envelope, dict):
                new_sid = envelope.get("session_id") or session_id
                if isinstance(envelope.get("structured_output"), dict):
                    return json.dumps(envelope["structured_output"], ensure_ascii=False), new_sid
                if "result" in envelope:
                    return str(envelope["result"]), new_sid
        except ValueError:
            pass
        return stdout, session_id

    def _invoke_codex(self, prompt: str, session_id: str | None, cancel, *, schema: dict | None = None) -> tuple[str, str | None]:
        cmd = _resolve_command("codex", self.command)
        tmp_schema_path: Path | None = None
        try:
            if session_id:
                cmd.extend(["exec", "resume", "--json"])
                if self.model:
                    cmd.extend(["-m", self.model])
                if self.effort:
                    cmd.extend(["-c", f'model_reasoning_effort="{self.effort}"'])
                cmd.extend([session_id, "-"])
            else:
                cmd.extend(["exec", "--json"])
                if schema is not None:
                    tmp_schema_path = self._write_temp_file("codex_schema", ".json", json.dumps(schema, ensure_ascii=False))
                    cmd.extend(["--output-schema", str(tmp_schema_path)])
                if self.model:
                    cmd.extend(["-m", self.model])
                if self.effort:
                    cmd.extend(["-c", f'model_reasoning_effort="{self.effort}"'])
                cmd.append("-")
            code, stdout, stderr = _run_cancellable(cmd, input_text=prompt, cancel=cancel, timeout=self.timeout)
        finally:
            if tmp_schema_path is not None:
                try:
                    tmp_schema_path.unlink(missing_ok=True)
                except OSError:
                    pass
        if code != 0:
            raise RuntimeError(f"codex CLI failed (exit {code}): {(stderr or stdout)[:300]}")
        new_sid = session_id
        last_text = ""
        for line in stdout.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if not isinstance(event, dict):
                continue
            if isinstance(event.get("thread_id"), str):
                new_sid = event["thread_id"]
            elif isinstance(event.get("session_id"), str):
                new_sid = event["session_id"]
            item = event.get("item") if isinstance(event.get("item"), dict) else {}
            if item.get("type") == "agent_message" and isinstance(item.get("text"), str):
                last_text = item["text"]
            elif isinstance(event.get("message"), str):
                last_text = event["message"]
        return last_text or stdout, new_sid

    def _ensure_agy_worker(
        self,
        *,
        world_id: str | None,
        session_id: str | None,
        schema: dict | None,
    ) -> _PersistentAgySession:
        schema_text = json.dumps(schema, ensure_ascii=False, sort_keys=True) if schema is not None else ""
        with self._agy_lock:
            worker = self._agy_worker
            if (
                worker is not None
                and worker.is_alive()
                and worker.world_key == world_id
                and worker.schema_key == schema_text
            ):
                return worker
            if worker is not None:
                worker.close()
                self._agy_worker = None
            cmd = _resolve_command("agy", self.command)
            cmd.extend(["--input-format", "stream-json", "--output-format", "stream-json", "--disable-slash-commands"])
            if session_id:
                cmd.extend(["--conversation", session_id])
            if self.model:
                cmd.extend(["--model", self.model])
            if self.effort:
                cmd.extend(["--effort", self.effort])
            tmp_schema_path: Path | None = None
            if schema is not None:
                tmp_schema_path = self._write_temp_file("agy_schema", ".json", schema_text)
                cmd.extend(["--json-schema", str(tmp_schema_path)])
            try:
                worker = _PersistentAgySession(
                    cmd,
                    schema_path=tmp_schema_path,
                    schema_key=schema_text,
                    world_key=world_id,
                )
            except FileNotFoundError as exc:
                if tmp_schema_path is not None:
                    tmp_schema_path.unlink(missing_ok=True)
                raise RuntimeError(
                    f"External backend command not found: {cmd[0]!r}. "
                    "Check PATH or pass --backend-cmd <executable>."
                ) from exc
            self._agy_worker = worker
            return worker

    def _invoke_agy(
        self,
        prompt: str,
        session_id: str | None,
        cancel,
        *,
        world_id: str | None = None,
        schema: dict | None = None,
    ) -> tuple[str, str | None]:
        if self._agy_stream_supported:
            try:
                worker = self._ensure_agy_worker(world_id=world_id, session_id=session_id, schema=schema)
                return worker.send_turn(prompt, session_id=session_id, cancel=cancel, timeout=self.timeout)
            except RuntimeError as exc:
                msg = str(exc).lower()
                if "input-format" in msg or "unknown flag" in msg or "unrecognized" in msg or "stream input" in msg:
                    self._agy_stream_supported = False
                    self.close()
                else:
                    raise
        return self._invoke_agy_oneshot(prompt, session_id, cancel, schema=schema)

    def _invoke_agy_oneshot(self, prompt: str, session_id: str | None, cancel, *, schema: dict | None = None) -> tuple[str, str | None]:
        cmd = _resolve_command("agy", self.command)
        cmd.extend(["--output-format", "json"])
        if session_id:
            cmd.extend(["--conversation", session_id])
        if self.model:
            cmd.extend(["--model", self.model])
        if self.effort:
            cmd.extend(["--effort", self.effort])
        is_batch = os.name == "nt" and cmd[0].lower().endswith((".cmd", ".bat"))
        tmp_prompt_path: Path | None = None
        tmp_schema_path: Path | None = None
        try:
            if schema is not None:
                tmp_schema_path = self._write_temp_file("agy_schema", ".json", json.dumps(schema, ensure_ascii=False))
                cmd.extend(["--json-schema", str(tmp_schema_path)])
            if is_batch or len(prompt) > 24000:
                tmp_prompt_path = self._write_temp_file("agy_prompt", ".txt", prompt)
                cmd.extend([
                    "-p",
                    f"Read the complete DST planning prompt and game state JSON from {tmp_prompt_path} "
                    "and return ONLY the single valid JSON object matching the required JSON schema.",
                ])
            else:
                cmd.extend(["-p", prompt])
            code, stdout, stderr = _run_cancellable(cmd, input_text=None, cancel=cancel, timeout=self.timeout)
        finally:
            for tmp_path in (tmp_prompt_path, tmp_schema_path):
                if tmp_path is not None:
                    try:
                        tmp_path.unlink(missing_ok=True)
                    except OSError:
                        pass
        if code != 0:
            raise RuntimeError(f"agy CLI failed (exit {code}): {(stderr or stdout)[:300]}")
        stripped = stdout.strip()
        try:
            envelope = json.loads(stripped)
            if isinstance(envelope, dict):
                new_sid = envelope.get("conversation_id") or envelope.get("session_id") or session_id
                status = str(envelope.get("status") or "").upper()
                if envelope.get("error") or status in {"FAILED", "ERROR", "CANCELED", "CANCELLED"}:
                    detail = envelope.get("message") or envelope.get("error") or stripped[:200]
                    err_code = status or envelope.get("error")
                    raise RuntimeError(f"agy CLI error ({err_code}): {detail}")
                if isinstance(envelope.get("structured_output"), dict):
                    return json.dumps(envelope["structured_output"], ensure_ascii=False), new_sid
                for key in ("response", "result", "text", "output", "content", "message"):
                    val = envelope.get(key)
                    if isinstance(val, str) and val.strip():
                        return val, new_sid
                return stdout, new_sid
        except ValueError:
            pass
        # Fallback for NDJSON / stream-json output when overridden via --backend-cmd
        new_sid = session_id
        last_text = ""
        for line in stripped.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if not isinstance(event, dict):
                continue
            if isinstance(event.get("conversation_id"), str):
                new_sid = event["conversation_id"]
            elif isinstance(event.get("session_id"), str):
                new_sid = event["session_id"]
            for key in ("response", "result", "text", "message"):
                val = event.get(key)
                if isinstance(val, str) and val.strip():
                    last_text = val
                    break
        return last_text or stdout, new_sid

    def _invoke_dsh_cli(self, prompt: str, session_id: str | None, cancel) -> tuple[str, str | None]:
        default_bin = "dsh-tui" if shutil.which("dsh-tui") else "dsh"
        cmd = _resolve_command(default_bin, self.command)
        cmd.extend(["run", "--output-format", "json"])
        if session_id:
            cmd.extend(["--session-id", session_id])
        if self.model:
            if "/" in self.model:
                provider, model_id = self.model.split("/", 1)
                cmd.extend(["--provider", provider, "--model", model_id])
            else:
                cmd.extend(["--model", self.model])
        code, stdout, stderr = _run_cancellable(cmd, input_text=prompt, cancel=cancel, timeout=self.timeout)
        if code != 0:
            raise RuntimeError(f"dsh CLI failed (exit {code}): {(stderr or stdout)[:300]}")
        try:
            envelope = json.loads(stdout.strip())
            if isinstance(envelope, dict):
                new_sid = (
                    envelope.get("session_id")
                    or envelope.get("sessionId")
                    or (envelope.get("session") or {}).get("id")
                    or session_id
                )
                for key in ("result", "text", "output", "finalText", "final_text", "content", "message"):
                    val = envelope.get(key)
                    if isinstance(val, str) and val.strip():
                        return val, new_sid
                messages = envelope.get("messages")
                if isinstance(messages, list):
                    for msg in reversed(messages):
                        if isinstance(msg, dict) and isinstance(msg.get("text") or msg.get("content"), str):
                            return str(msg.get("text") or msg.get("content")), new_sid
                return stdout, new_sid
        except ValueError:
            pass
        return stdout, session_id

    def _invoke_dsh_http(self, prompt: str, context: dict, world_id: str | None, session_id: str | None, cancel) -> tuple[str, str | None]:
        if cancel is not None and cancel.is_set():
            raise RuntimeError("Planning superseded by newer player intent")
        payload = {
            "world_id": world_id,
            "session_id": session_id,
            "role": self.role,
            "prompt": prompt,
            "context": context,
        }
        req = urllib.request.Request(
            self.dsh_url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw_text = resp.read().decode("utf-8", errors="replace")
        except (urllib.error.URLError, urllib.error.HTTPError) as exc:
            raise RuntimeError(f"DSH HTTP callback failed: {exc}") from exc
        if cancel is not None and cancel.is_set():
            raise RuntimeError("Planning superseded by newer player intent")
        try:
            envelope = json.loads(raw_text)
            if isinstance(envelope, dict):
                new_sid = envelope.get("session_id") or session_id
                if "plan" in envelope and isinstance(envelope["plan"], dict):
                    return json.dumps(envelope["plan"], ensure_ascii=False), new_sid
                if "result" in envelope:
                    res = envelope["result"]
                    return (json.dumps(res, ensure_ascii=False) if isinstance(res, dict) else str(res)), new_sid
                return raw_text, new_sid
        except ValueError:
            pass
        return raw_text, session_id

    def invoke(
        self,
        prompt: str,
        context: dict,
        *,
        world_id: str | None = None,
        cancel=None,
        schema: dict | None = None,
    ) -> tuple[dict, str]:
        session_id = self.sessions.get(world_id, self.backend, self.role)
        if self.backend == "claude":
            text, new_sid = self._invoke_claude(prompt, session_id, cancel, schema=schema)
        elif self.backend == "codex":
            text, new_sid = self._invoke_codex(prompt, session_id, cancel, schema=schema)
        elif self.backend == "agy":
            text, new_sid = self._invoke_agy(prompt, session_id, cancel, world_id=world_id, schema=schema)
        elif self.backend == "dsh":
            text, new_sid = self._invoke_dsh_cli(prompt, session_id, cancel)
        else:
            text, new_sid = self._invoke_dsh_http(prompt, context, world_id, session_id, cancel)
        if new_sid:
            self.sessions.save(world_id, self.backend, self.role, new_sid)
        parsed = extract_json_object(text)
        return parsed, json.dumps(parsed, ensure_ascii=False)

    def plan_companion(self, context: dict, _history, cancel, *, world_id: str | None = None) -> dict:
        session_id = self.sessions.get(world_id, self.backend, self.role)
        prompt = self._build_companion_prompt(context, session_id)
        schema = team_plan_json_schema(context.get("request_ids"))
        catalogs = {i: dict(a["observation"].get("recipes") or {}) for i, a in context["members"].items()}
        try:
            last_err: Exception | None = None
            for attempt in range(2):
                call_prompt = prompt if attempt == 0 else (
                    (prompt + "\n" if isinstance(last_err, AssignmentIdentityError) else "")
                    + f"Your previous JSON plan failed semantic validation: {last_err}\n"
                    "Return ONLY the corrected JSON object matching the schema. "
                    "Use type:'inventory' with prefab + count (1..100) + optional recipe_id for crafting/gathering."
                )
                raw, raw_json = self.invoke(call_prompt, context, world_id=world_id, cancel=cancel, schema=schema)
                try:
                    validated = validate_team_plan(raw, context, catalogs)
                    return {**validated, "_catalogs": catalogs, "_assistant_message": raw_json}
                except ValueError as exc:
                    if isinstance(exc, AssignmentIdentityError) and self.backend == "agy":
                        self.close()  # Reload this worker's schema, retaining its conversation.
                    last_err = exc
                    if attempt == 1:
                        raise
            raise last_err or ValueError("External backend planning failed")
        except Exception as exc:
            if self.error_handler:
                self.error_handler("external_backend", str(exc)[:500])
            raise CompanionPlanningError(type(exc).__name__, str(exc)[:500]) from None
