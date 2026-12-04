"""Code sandboxes for the run_code tool.

DockerSandbox            MYNER_ENV=local: hardened throwaway container, no network (the real local sandbox)
SubprocessSandbox        MYNER_ENV=memory: plain child process, NOT isolated; tests and quick hacking only
CodeInterpreterSandbox   MYNER_ENV=cloud: AgentCore Code Interpreter (managed microVM)

Each gets the user's agent.db at DB_PATH and returns files written to OUT_DIR.
"""

from __future__ import annotations

import base64
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

from myner.ports import SandboxResult

MAX_OUTPUT = 20_000
MAX_FILE = 2_000_000


def _prelude(db_path: str, out_dir: str) -> str:
    return f"DB_PATH = {db_path!r}\nOUT_DIR = {out_dir!r}\n"


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else ""


def _collect(out: Path) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    if out.is_dir():
        for p in sorted(out.rglob("*")):
            if p.is_file() and p.stat().st_size <= MAX_FILE:
                files[str(p.relative_to(out))] = p.read_bytes()
    return files


def _clip(text: str) -> str:
    return text if len(text) <= MAX_OUTPUT else text[:MAX_OUTPUT] + f"\n...[truncated {len(text) - MAX_OUTPUT}]"


class DockerSandbox:
    def __init__(self, image: str) -> None:
        self.image = image

    def run(self, user_id: str, code: str, db_path: Path, *, timeout_s: int) -> SandboxResult:
        before = _digest(db_path)
        work = Path(tempfile.mkdtemp(prefix="myner-sbx-"))
        try:
            (work / "out").mkdir()
            if db_path.exists():
                shutil.copyfile(db_path, work / "agent.db")
            os.chmod(work, 0o777)
            os.chmod(work / "out", 0o777)
            if (work / "agent.db").exists():
                os.chmod(work / "agent.db", 0o666)
            name = f"myner-sbx-{uuid.uuid4().hex[:12]}"
            cmd = [
                "docker",
                "run",
                "--rm",
                "-i",
                "--name",
                name,
                "--network",
                "none",
                "--read-only",
                "--tmpfs",
                "/tmp:size=64m",
                "--cap-drop",
                "ALL",
                "--security-opt",
                "no-new-privileges",
                "--pids-limit",
                "128",
                "--memory",
                "512m",
                "--cpus",
                "1",
                "--user",
                "65534:65534",
                "-v",
                f"{work}:/data",
                "-w",
                "/data",
                "-e",
                "MPLCONFIGDIR=/tmp",
                "-e",
                "HOME=/tmp",
                self.image,
                "python",
                "-",
            ]
            src = _prelude("/data/agent.db", "/data/out") + code
            start = time.monotonic()
            try:
                proc = subprocess.run(cmd, input=src, capture_output=True, text=True, timeout=timeout_s + 15)
                stdout, stderr, rc = proc.stdout, proc.stderr, proc.returncode
            except subprocess.TimeoutExpired as e:
                subprocess.run(["docker", "kill", name], capture_output=True)
                stdout, stderr, rc = _text(e.stdout), _text(e.stderr) + f"\nTimed out after {timeout_s}s", 124
            duration = time.monotonic() - start
            changed = (work / "agent.db").exists() and _digest(work / "agent.db") != before
            if changed:
                shutil.copyfile(work / "agent.db", db_path)
            return SandboxResult(_clip(stdout), _clip(stderr), rc, duration, changed, _collect(work / "out"))
        finally:
            shutil.rmtree(work, ignore_errors=True)


class SubprocessSandbox:
    """Unisolated: only for MYNER_ENV=memory (tests). The env is stripped of credentials."""

    def run(self, user_id: str, code: str, db_path: Path, *, timeout_s: int) -> SandboxResult:
        before = _digest(db_path)
        work = Path(tempfile.mkdtemp(prefix="myner-sbx-"))
        try:
            (work / "out").mkdir()
            db = work / "agent.db"
            if db_path.exists():
                shutil.copyfile(db_path, db)
            src = _prelude(str(db), str(work / "out")) + code
            env = {"PATH": os.environ.get("PATH", ""), "HOME": str(work), "PYTHONIOENCODING": "utf-8"}
            start = time.monotonic()
            try:
                proc = subprocess.run(
                    [sys.executable, "-I", "-"],
                    input=src,
                    capture_output=True,
                    text=True,
                    timeout=timeout_s,
                    cwd=work,
                    env=env,
                )
                stdout, stderr, rc = proc.stdout, proc.stderr, proc.returncode
            except subprocess.TimeoutExpired as e:
                stdout, stderr, rc = _text(e.stdout), _text(e.stderr) + f"\nTimed out after {timeout_s}s", 124
            duration = time.monotonic() - start
            changed = db.exists() and _digest(db) != before
            if changed:
                shutil.copyfile(db, db_path)
            return SandboxResult(_clip(stdout), _clip(stderr), rc, duration, changed, _collect(work / "out"))
        finally:
            shutil.rmtree(work, ignore_errors=True)


def _text(value: Any) -> str:
    if value is None:
        return ""
    return value.decode(errors="replace") if isinstance(value, bytes) else value


class CodeInterpreterSandbox:
    """AgentCore Code Interpreter: one session per run_code call (simple; ~1 s start).

    Shapes follow botocore's bedrock-agentcore model (StartCodeInterpreterSession, InvokeCodeInterpreter
    with writeFiles / executeCode / readFiles / listFiles, StopCodeInterpreterSession). Not yet exercised
    against real AWS: check it once after the first `make deploy`.
    """

    def __init__(self, session: Any, identifier: str) -> None:
        self.client = session.client("bedrock-agentcore")
        self.identifier = identifier

    def _invoke(self, session_id: str, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        resp = self.client.invoke_code_interpreter(
            codeInterpreterIdentifier=self.identifier, sessionId=session_id, name=name, arguments=arguments
        )
        result: dict[str, Any] = {"content": [], "structured": {}, "is_error": False}
        for event in resp["stream"]:
            if "result" in event:
                r = event["result"]
                result["content"] += r.get("content", [])
                result["structured"].update(r.get("structuredContent", {}))
                result["is_error"] = result["is_error"] or r.get("isError", False)
            else:
                raise RuntimeError(f"code interpreter error: {event}")
        return result

    def run(self, user_id: str, code: str, db_path: Path, *, timeout_s: int) -> SandboxResult:
        before = _digest(db_path)
        sid = self.client.start_code_interpreter_session(
            codeInterpreterIdentifier=self.identifier,
            name=f"myner-{user_id}"[:48],
            sessionTimeoutSeconds=max(timeout_s + 60, 120),
        )["sessionId"]
        start = time.monotonic()
        try:
            if db_path.exists():
                self._invoke(sid, "writeFiles", {"content": [{"path": "agent.db", "blob": db_path.read_bytes()}]})
            res = self._invoke(
                sid,
                "executeCode",
                {
                    "language": "python",
                    "code": _prelude("agent.db", "out") + "import os\nos.makedirs(OUT_DIR, exist_ok=True)\n" + code,
                },
            )
            s = res["structured"]
            stdout = s.get("stdout") or "".join(c.get("text", "") for c in res["content"] if c.get("type") == "text")
            stderr = s.get("stderr", "")
            rc = int(s.get("exitCode", 1 if res["is_error"] else 0))
            changed = False
            db_blob = self._read(sid, "agent.db")
            if db_blob is not None and hashlib.sha256(db_blob).hexdigest() != before:
                db_path.write_bytes(db_blob)
                changed = True
            files: dict[str, bytes] = {}
            listing = self._invoke(sid, "listFiles", {"directoryPath": "out"})
            for c in listing["content"]:
                name = c.get("name") or (c.get("uri") or "").rsplit("/", 1)[-1]
                if name and (c.get("size") or 0) <= MAX_FILE:
                    blob = self._read(sid, f"out/{name}")
                    if blob is not None:
                        files[name] = blob
            return SandboxResult(_clip(stdout), _clip(stderr), rc, time.monotonic() - start, changed, files)
        finally:
            self.client.stop_code_interpreter_session(codeInterpreterIdentifier=self.identifier, sessionId=sid)

    def _read(self, sid: str, path: str) -> bytes | None:
        res = self._invoke(sid, "readFiles", {"paths": [path]})
        for c in res["content"]:
            resource = c.get("resource") or {}
            if resource.get("blob") is not None:
                blob = resource["blob"]
                return blob if isinstance(blob, bytes) else base64.b64decode(blob)
            if resource.get("text") is not None:
                return resource["text"].encode()
            if c.get("data") is not None:
                return c["data"] if isinstance(c["data"], bytes) else base64.b64decode(c["data"])
        return None
