"""Build a self-contained Typlore V7 source file."""

from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "ai学生V8_单文件.py"


def _relative_files() -> list[str]:
    files: list[str] = [
        "ai学生V8.py",
        "ai学生v7.py",
        "ai_student_legacy.py",
        "ai_student_v5.py",
    ]
    for folder in ("ai_student", "ai_student_v5"):
        for path in sorted((ROOT / folder).rglob("*.py")):
            if "__pycache__" not in path.parts:
                files.append(str(path.relative_to(ROOT)).replace("\\", "/"))
    return sorted(set(files))


def build() -> Path:
    sources: dict[str, str] = {}
    for name in _relative_files():
        sources[name] = (ROOT / name).read_text(encoding="utf-8")
    schema = (ROOT / "ai_student" / "storage" / "schema.sql").read_text(
        encoding="utf-8"
    )

    lines = [
        "#!/usr/bin/env python3",
        "# -*- coding: utf-8 -*-",
        '"""Typlore V7 self-contained single-file source.',
        "",
        "运行方式：",
        "    python ai学生v7_单文件.py --version",
        "    python ai学生v7_单文件.py --data status",
        '"""',
        "from __future__ import annotations",
        "",
        "_SOURCES = {",
    ]
    for name, content in sorted(sources.items()):
        lines.append("    " + repr(name) + ": " + _embed(content) + ",")
    lines.extend(
        [
            "}",
            "",
            "_SCHEMA = " + repr(schema),
            "",
            "import hashlib as _hashlib",
            "import os as _os",
            "import runpy as _runpy",
            "import sys as _sys",
            "from pathlib import Path as _Path",
            "",
            "",
            "def _is_project(path: _Path) -> bool:",
            "    return (",
            "        (path / 'ai学生V8.py').is_file()",
            "        and (path / 'ai_student_legacy.py').is_file()",
            "        and (path / 'ai_student').is_dir()",
            "    )",
            "",
            "",
            "def _digest() -> str:",
            "    digest = _hashlib.sha256()",
            "    for name in sorted(_SOURCES):",
            "        digest.update(name.encode('utf-8'))",
            "        digest.update(b'\\0')",
            "        digest.update(_SOURCES[name].encode('utf-8'))",
            "        digest.update(b'\\0')",
            "    digest.update(_SCHEMA.encode('utf-8'))",
            "    return digest.hexdigest()[:16]",
            "",
            "",
            "def _materialize(base: _Path, digest: str) -> _Path:",
            "    marker = base / '.bundle.sha256'",
            "    if marker.is_file() and marker.read_text(encoding='utf-8').strip() == digest:",
            "        return base",
            "    base.mkdir(parents=True, exist_ok=True)",
            "    for name, content in _SOURCES.items():",
            "        target = base / name",
            "        target.parent.mkdir(parents=True, exist_ok=True)",
            "        target.write_text(content, encoding='utf-8')",
            "    (base / 'ai_student' / 'storage' / 'schema.sql').write_text(",
            "        _SCHEMA, encoding='utf-8'",
            "    )",
            "    marker.write_text(digest, encoding='utf-8')",
            "    return base",
            "",
            "",
            "def _project_root() -> _Path:",
            "    here = _Path(__file__).resolve().parent",
            "    for candidate in (here, here / 'V6'):",
            "        if _is_project(candidate):",
            "            return candidate",
            "    return _materialize(here / 'TyploreV7_源码解包', _digest())",
            "",
            "",
            "def _run() -> None:",
            "    here = _Path(__file__).resolve().parent",
            "    _os.environ.setdefault('TYPLORE_DATA_DIR', str(here / 'TyploreV7_数据'))",
            "    root = _project_root()",
            "    _sys.path.insert(0, str(root))",
            "    _runpy.run_path(str(root / 'ai学生V8.py'), run_name='__main__')",
            "",
            "",
            "if __name__ == '__main__':",
            "    _run()",
            "",
        ]
    )
    OUTPUT.write_text("\n".join(lines), encoding="utf-8")
    return OUTPUT


def _embed(content: str) -> str:
    """Render a readable multi-line source string without losing backslashes."""

    content = content.replace("\r\n", "\n")
    if "'''" not in content and not content.endswith("\\"):
        return "r'''\n" + content + "\n'''"
    if '"""' not in content and not content.endswith("\\"):
        return 'r"""\n' + content + '\n"""'
    return repr(content)


if __name__ == "__main__":
    path = build()
    print(path)
    print(path.stat().st_size, "bytes")
