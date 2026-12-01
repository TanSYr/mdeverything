"""Local completion receipts for opt-in CLI batch resumption."""

import hashlib
import json
import os
from pathlib import Path

from filelock import FileLock

from . import __version__


def file_digest(path: Path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _input_stamp(path):
    stat = path.stat()
    return (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)


def checkpoint_for(
    output: Path, source: str, *, language: str, model: str, notes: bool, cookies: Path | None
):
    remote = source.startswith(("http://", "https://"))
    local = None
    stamp = None
    if remote:
        identity = ["url", source]
    else:
        local = Path(source).expanduser()
        if not local.is_file():
            raise FileNotFoundError(f"Input file does not exist: {local.name}")
        stamp = _input_stamp(local)
        identity = ["file", local.name, file_digest(local)]

    options = [
        __version__,
        identity,
        language,
        model,
        notes,
        os.environ.get("MDE_OLLAMA_MODEL", "qwen3:8b") if notes else None,
        os.environ.get("MDE_OLLAMA_URL", "http://127.0.0.1:11434") if notes else None,
        file_digest(cookies) if remote and cookies else None,
    ]
    key = hashlib.sha256(json.dumps(options).encode()).hexdigest()
    return Checkpoint(output, key, local, stamp)


class Checkpoint:
    def __init__(self, output: Path, key: str, local: Path | None, stamp):
        self.local = local
        self.stamp = stamp
        self.output = output
        state = output / ".mde-resume"
        state.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = state / (key + ".json")
        self.lock = FileLock(state / (key + ".lock"))

    def _check_input(self):
        if self.local and _input_stamp(self.local) != self.stamp:
            raise ValueError(
                "Input changed during conversion or while waiting. Rerun to process the current file."
            )

    def completed(self):
        self._check_input()
        try:
            record = json.loads(self.path.read_text(encoding="utf-8"))
            name = record["directory"]
            if not name or Path(name).name != name or name in (".", ".."):
                return None
            directory = self.output / name
            hashes = record["sha256"]
            required = {"document.md", "document.json"}
            if not isinstance(hashes, dict) or set(hashes) not in (required, required | {"document.srt"}):
                return None
            if directory.is_symlink():
                return None
            for filename, digest in hashes.items():
                path = directory / filename
                if path.is_symlink() or not path.is_file() or file_digest(path) != digest:
                    return None
            return directory
        except (KeyError, OSError, ValueError, TypeError):
            return None

    def complete(self, directory: Path, *, timed: bool):
        self._check_input()
        files = ["document.md", "document.json"]
        if timed:
            files.append("document.srt")
        receipt = {"directory": directory.name, "sha256": {f: file_digest(directory / f) for f in files}}
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(receipt, ensure_ascii=False), encoding="utf-8")
        temporary.replace(self.path)
