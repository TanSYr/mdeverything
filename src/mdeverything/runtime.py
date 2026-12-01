"""Process entry points shared by source and self-contained desktop builds."""

import importlib.util
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path


def metal_cli():
    if sys.platform != "darwin" or platform.machine() != "arm64":
        return None
    # The desktop shell prepends its own runtime. Source installations can use
    # the same helper in their virtual environment, including GUI-launched services.
    return shutil.which("mde-whisper-cli") or shutil.which(
        "mde-whisper-cli", path=str(Path(sys.prefix) / "bin")
    )


def speech_available():
    return bool(metal_cli()) or importlib.util.find_spec("faster_whisper") is not None


def worker_command(mode: str, *args: str | Path) -> list[str]:
    modules = {"worker": "mdeverything.worker", "download-model": "mdeverything.speech_models"}
    if mode not in modules:
        raise ValueError(f"Unknown child process mode: {mode}")
    arguments = [str(argument) for argument in args]
    if getattr(sys, "frozen", False):
        return [sys.executable, f"--{mode}", *arguments]
    return [sys.executable, "-u", "-m", modules[mode], *arguments]


def child_process_options() -> dict:
    # Desktop stdin is the parent-lifetime pipe and has an outstanding read. Inheriting
    # it can deadlock Windows CRT startup (GetFileType waits for that synchronous IO).
    # Disposable workers receive input only through argv/files, never this pipe.
    options = {"stdin": subprocess.DEVNULL}
    if os.name == "nt":
        return {**options, "creationflags": subprocess.CREATE_NO_WINDOW}
    return {**options, "start_new_session": True}
