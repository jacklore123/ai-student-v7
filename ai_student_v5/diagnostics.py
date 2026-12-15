"""Dependency, storage and data-contract health checks."""

import importlib
import json
import os
import platform
import sys
from pathlib import Path


OPTIONAL_MODULES = ("numpy", "cv2", "PIL", "docx", "pypdf")


def dependency_status():
    result = {}
    for name in OPTIONAL_MODULES:
        try:
            module = importlib.import_module(name)
            result[name] = {
                "available": True,
                "version": getattr(module, "__version__", "unknown"),
            }
        except Exception as exc:
            result[name] = {
                "available": False,
                "error": "{}: {}".format(type(exc).__name__, exc),
            }
    return result


def default_runtime_dir():
    override = os.environ.get("AI_STUDENT_HOME")
    if override:
        return Path(override)
    return Path.home() / ".ai_student_v5"


def health_report(version="5.0.0"):
    runtime_dir = default_runtime_dir()
    return {
        "product": "AI Student",
        "version": version,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "runtime_dir": str(runtime_dir),
        "runtime_dir_writable": os.access(str(runtime_dir.parent), os.W_OK),
        "dependencies": dependency_status(),
        "architecture": {
            "domain": "versioned dataclasses",
            "storage": "local-first JSONL event store",
            "providers": "OpenAI-compatible adapter + provider catalog",
            "legacy_runtime": "AI Student v4 compatibility kernel",
        },
    }


def health_json(version="5.0.0"):
    return json.dumps(health_report(version), ensure_ascii=False, indent=2)
