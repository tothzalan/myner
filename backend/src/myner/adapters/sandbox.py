"""The user's machine: a sandbox opened once per wake, where the agent runs shell commands and edits files.

DockerMachines           MYNER_ENV=local: hardened container per wake, no network (the real local twin)
SubprocessMachines       MYNER_ENV=memory: a temp dir and plain child processes, NOT isolated; tests only
CodeInterpreterMachines  MYNER_ENV=cloud: an AgentCore Code Interpreter session per wake (managed microVM)

The home directory is restored from a tar.gz the worker keeps in S3 and archived again at the end of
the wake (core/machine.py). `readonly/` in it holds fresh copies of bank data, memory and chats, which
the agent can read but not change, and which are never archived.
"""

from __future__ import annotations

import base64
import hashlib
import io
import os
import shlex
import subprocess
import sys
import tarfile
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

from myner.ports import CommandResult

MAX_OUTPUT = 20_000
RO = "readonly"

# Shell snippets shared by the container and Code Interpreter machines (GNU userland), run in the home dir.
FINGERPRINT_SH = f"find . -path ./{RO} -prune -o \\( -type f -o -type l \\) -printf '%p %s %T@\\n' | sort | sha256sum"
LOCK_RO_SH = f"chmod -R a-w,a+rX {RO}"


def _tgz(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, data in sorted(files.items()):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o444
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def _text(value: Any) -> str:
    if value is None:
        return ""
    return value.decode(errors="replace") if isinstance(value, bytes) else value


def clip(text: str, limit: int = MAX_OUTPUT) -> str:
    """Keep the head and the tail: errors usually show at the end."""
    if len(text) <= limit:
        return text
    half = limit // 2
    return f"{text[:half]}\n...[{len(text) - limit} characters cut]...\n{text[-half:]}"


# ---------- local: Docker ----------


class DockerMachine:
    def __init__(self, name: str) -> None:
        self.name = name

    def _exec(self, script: str, *, stdin: bytes = b"", timeout_s: int = 60, root: bool = False):
        cmd = ["docker", "exec", "-i", "-w", "/work"]
        if root:
            cmd += ["-u", "0"]
        cmd += [self.name, "timeout", "-k", "5", str(timeout_s), "sh", "-c", script]
        return subprocess.run(cmd, input=stdin, capture_output=True, timeout=timeout_s + 20)

    def restore(self, home: bytes | None, readonly: dict[str, bytes]) -> None:
        ro = {f"{RO}/{k}": v for k, v in readonly.items()}
        # Unpacked by root (with no capabilities): root-owned files the agent's user can't change or delete.
        # First, while /work is still world-writable: unpacking the home may reset its mode.
        self._check(self._exec(f"mkdir -p {RO} && tar -xzf - -C /work && {LOCK_RO_SH}", stdin=_tgz(ro), root=True))
        if home:
            self._check(self._exec("tar --no-overwrite-dir -xzf - -C /work", stdin=home, timeout_s=120))

    def run(self, command: str, *, timeout_s: int) -> CommandResult:
        start = time.monotonic()
        try:
            proc = self._exec(command, timeout_s=timeout_s)
            out, err, rc = _text(proc.stdout), _text(proc.stderr), proc.returncode
        except subprocess.TimeoutExpired as e:
            out, err, rc = _text(e.stdout), _text(e.stderr), 124
        if rc == 124:
            err += f"\nTimed out after {timeout_s}s"
        return CommandResult(rc, clip(out), clip(err), time.monotonic() - start)

    def read_file(self, path: str) -> bytes | None:
        proc = self._exec(f"test -f {shlex.quote(path)} && cat -- {shlex.quote(path)}")
        return proc.stdout if proc.returncode == 0 else None

    def write_file(self, path: str, data: bytes) -> None:
        q = shlex.quote(path)
        self._check(self._exec(f'mkdir -p "$(dirname -- {q})" && cat > {q}', stdin=data))

    def fingerprint(self) -> str:
        return _text(self._check(self._exec(FINGERPRINT_SH)).stdout).split()[0]

    def archive(self) -> bytes:
        return self._check(self._exec(f"tar -czf - --exclude=./{RO} -C /work .", timeout_s=120)).stdout

    def close(self) -> None:
        subprocess.run(["docker", "rm", "-f", self.name], capture_output=True)

    @staticmethod
    def _check(proc: subprocess.CompletedProcess) -> subprocess.CompletedProcess:
        if proc.returncode != 0:
            raise RuntimeError(f"machine command failed ({proc.returncode}): {_text(proc.stderr)[-500:]}")
        return proc


class DockerMachines:
    def __init__(self, image: str, *, disk_mb: int = 256) -> None:
        self.image = image
        self.disk_mb = disk_mb

    def open(self, user_id: str) -> DockerMachine:
        name = f"myner-m-{uuid.uuid4().hex[:12]}"
        cmd = [
            "docker", "run", "-d", "--rm", "--name", name,
            "--network", "none",
            "--read-only",
            "--tmpfs", "/tmp:size=64m",
            "--tmpfs", f"/work:rw,size={self.disk_mb * 2**20},mode=1777,uid=65534,gid=65534",
            "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges",
            "--pids-limit", "128",
            "--memory", "1g",
            "--cpus", "1",
            "--user", "65534:65534",
            "-w", "/work",
            "-e", "HOME=/work",
            "-e", "MPLCONFIGDIR=/tmp",
            "--label", f"myner.user={user_id}",
            self.image, "sleep", "3600",
        ]  # fmt: skip
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        if proc.returncode != 0:
            raise RuntimeError(f"could not start the machine: {proc.stderr.strip()[-500:]}")
        return DockerMachine(name)


# ---------- tests: plain subprocesses ----------


class SubprocessMachine:
    """Unisolated: only for MYNER_ENV=memory (tests). The env is stripped of credentials."""

    def __init__(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="myner-m-"))
        self.home = self.root / "home"
        self.home.mkdir()

    def _path(self, path: str) -> Path:
        p = (self.home / path).resolve()
        if not p.is_relative_to(self.home.resolve()):
            raise ValueError("path is outside the home directory")
        return p

    def restore(self, home: bytes | None, readonly: dict[str, bytes]) -> None:
        if home:
            with tarfile.open(fileobj=io.BytesIO(home), mode="r:gz") as tar:
                tar.extractall(self.home, filter="data")
        for name, data in readonly.items():
            p = self.home / RO / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
            p.chmod(0o444)
        for d in sorted((self.home / RO).rglob("*"), reverse=True):
            if d.is_dir():
                d.chmod(0o555)
        (self.home / RO).mkdir(exist_ok=True)
        (self.home / RO).chmod(0o555)

    def run(self, command: str, *, timeout_s: int) -> CommandResult:
        # The backend's venv first, so `python` is the one with pandas (uv sync --extra machine), as in the
        # cloud sandbox image. LC_ALL keeps sort and number formats the same as there.
        path = os.pathsep.join([str(Path(sys.executable).parent), os.environ.get("PATH", "")])
        env = {"PATH": path, "HOME": str(self.home), "PYTHONIOENCODING": "utf-8", "LC_ALL": "C.UTF-8"}
        start = time.monotonic()
        try:
            proc = subprocess.run(
                ["sh", "-c", command], cwd=self.home, env=env, capture_output=True, text=True, timeout=timeout_s
            )
            out, err, rc = proc.stdout, proc.stderr, proc.returncode
        except subprocess.TimeoutExpired as e:
            out, err, rc = _text(e.stdout), _text(e.stderr) + f"\nTimed out after {timeout_s}s", 124
        return CommandResult(rc, clip(out), clip(err), time.monotonic() - start)

    def read_file(self, path: str) -> bytes | None:
        p = self._path(path)
        return p.read_bytes() if p.is_file() else None

    def write_file(self, path: str, data: bytes) -> None:
        p = self._path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)

    def _files(self) -> list[Path]:
        ro = self.home / RO
        return sorted(p for p in self.home.rglob("*") if (p.is_file() or p.is_symlink()) and not p.is_relative_to(ro))

    def fingerprint(self) -> str:
        h = hashlib.sha256()
        for p in self._files():
            st = p.lstat()
            h.update(f"{p.relative_to(self.home)} {st.st_size} {st.st_mtime_ns}\n".encode())
        return h.hexdigest()

    def archive(self) -> bytes:
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tar:
            for p in self._files():
                tar.add(p, arcname=f"./{p.relative_to(self.home)}", recursive=False)
        return buf.getvalue()

    def close(self) -> None:
        for d in (self.home / RO).rglob("*"):
            d.chmod(0o755)
        if (self.home / RO).exists():
            (self.home / RO).chmod(0o755)
        subprocess.run(["rm", "-rf", str(self.root)], capture_output=True)


class SubprocessMachines:
    def open(self, user_id: str) -> SubprocessMachine:
        return SubprocessMachine()


# ---------- cloud: AgentCore Code Interpreter ----------


class CodeInterpreterMachine:
    """One Code Interpreter session per wake. Paths are under `home/` in the session's working directory.

    Shapes follow botocore's bedrock-agentcore model (StartCodeInterpreterSession, InvokeCodeInterpreter with
    executeCommand / writeFiles / readFiles, StopCodeInterpreterSession). Not yet exercised against real AWS:
    check it once after the first `make deploy`.
    """

    def __init__(self, client: Any, identifier: str, session_id: str) -> None:
        self.client = client
        self.identifier = identifier
        self.sid = session_id

    def _invoke(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        resp = self.client.invoke_code_interpreter(
            codeInterpreterIdentifier=self.identifier, sessionId=self.sid, name=name, arguments=arguments
        )
        result: dict[str, Any] = {"content": [], "structured": {}, "is_error": False}
        for event in resp["stream"]:
            if "result" not in event:
                raise RuntimeError(f"code interpreter error: {event}")
            r = event["result"]
            result["content"] += r.get("content", [])
            result["structured"].update(r.get("structuredContent", {}))
            result["is_error"] = result["is_error"] or r.get("isError", False)
        return result

    def _sh(self, script: str, *, timeout_s: int = 60) -> CommandResult:
        start = time.monotonic()
        res = self._invoke(
            "executeCommand", {"command": f"cd home && timeout -k 5 {timeout_s} sh -c {shlex.quote(script)}"}
        )
        s = res["structured"]
        out = s.get("stdout") or "".join(c.get("text", "") for c in res["content"] if c.get("type") == "text")
        rc = int(s.get("exitCode", 1 if res["is_error"] else 0))
        err = s.get("stderr", "") + (f"\nTimed out after {timeout_s}s" if rc == 124 else "")
        # Commands run on a terminal there, so lines end in \r\n; match the Docker machine's \n.
        return CommandResult(rc, out.replace("\r\n", "\n"), err.replace("\r\n", "\n"), time.monotonic() - start)

    def _ok(self, script: str, *, timeout_s: int = 60) -> str:
        r = self._sh(script, timeout_s=timeout_s)
        if r.exit_code != 0:
            raise RuntimeError(f"machine command failed ({r.exit_code}): {r.stderr[-500:]}")
        return r.stdout

    def _write(self, files: dict[str, bytes]) -> None:
        self._invoke("writeFiles", {"content": [{"path": p, "blob": d} for p, d in files.items()]})

    def _read(self, path: str) -> bytes | None:
        res = self._invoke("readFiles", {"paths": [path]})
        if res["is_error"]:
            return None
        for c in res["content"]:
            resource = c.get("resource") or {}
            if resource.get("blob") is not None:
                blob = resource["blob"]
                return blob if isinstance(blob, bytes) else base64.b64decode(blob)
            if resource.get("text") is not None:
                return resource["text"].encode()
        return None

    def restore(self, home: bytes | None, readonly: dict[str, bytes]) -> None:
        self._invoke("executeCommand", {"command": "mkdir -p home"})
        self._write({f"home/{RO}/{k}": v for k, v in readonly.items()} | ({"home.tgz": home} if home else {}))
        unpack = "tar --no-overwrite-dir -xzf ../home.tgz -C . && rm ../home.tgz && " if home else ""
        self._ok(f"{unpack}mkdir -p {RO} && {LOCK_RO_SH}", timeout_s=120)

    def run(self, command: str, *, timeout_s: int) -> CommandResult:
        r = self._sh(command, timeout_s=timeout_s)
        return CommandResult(r.exit_code, clip(r.stdout), clip(r.stderr), r.duration_s)

    def read_file(self, path: str) -> bytes | None:
        return self._read(f"home/{path}")

    def write_file(self, path: str, data: bytes) -> None:
        self._write({f"home/{path}": data})

    def fingerprint(self) -> str:
        return self._ok(FINGERPRINT_SH).split()[0]

    def archive(self) -> bytes:
        self._ok(f"tar -czf ../home.out.tgz --exclude=./{RO} .", timeout_s=120)
        data = self._read("home.out.tgz")
        if data is None:
            raise RuntimeError("could not read the home archive back from the session")
        return data

    def close(self) -> None:
        self.client.stop_code_interpreter_session(codeInterpreterIdentifier=self.identifier, sessionId=self.sid)


class CodeInterpreterMachines:
    def __init__(self, session: Any, identifier: str, *, session_timeout_s: int = 900) -> None:
        self.client = session.client("bedrock-agentcore")
        self.identifier = identifier
        self.session_timeout_s = session_timeout_s

    def open(self, user_id: str) -> CodeInterpreterMachine:
        sid = self.client.start_code_interpreter_session(
            codeInterpreterIdentifier=self.identifier,
            name=f"myner-{user_id}"[:48],
            sessionTimeoutSeconds=self.session_timeout_s,
        )["sessionId"]
        return CodeInterpreterMachine(self.client, self.identifier, sid)
