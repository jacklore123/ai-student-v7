"""Unified content-input boundary for V7.

Textbook/lesson material enters through one interface.  The parser returns a
normalized ``MaterialDocument``; text is extracted when a standard library
parser exists, and video/audio/image files keep their original path and are
marked as pending multimodal analysis rather than being silently treated as
empty text.
"""

from __future__ import annotations

import csv
import json
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


SUPPORTED_EXTENSIONS = {
    ".txt": "text",
    ".md": "text",
    ".json": "structured_text",
    ".jsonl": "structured_records",
    ".csv": "structured_records",
    ".docx": "word_text",
    ".pptx": "presentation_text",
    ".pdf": "pdf_text",
    ".mp4": "video",
    ".mov": "video",
    ".mkv": "video",
    ".mp3": "audio",
    ".wav": "audio",
    ".png": "image",
    ".jpg": "image",
    ".jpeg": "image",
}


@dataclass
class MaterialDocument:
    source_path: str
    kind: str
    text: str = ""
    pages: List[Dict[str, Any]] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)
    pending_modalities: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source_path": self.source_path,
            "kind": self.kind,
            "text_chars": len(self.text),
            "pages": self.pages,
            "metadata": self.metadata,
            "warnings": self.warnings,
            "pending_modalities": self.pending_modalities,
        }


def _docx_text(path: Path) -> str:
    try:
        import docx
    except Exception as exc:  # pragma: no cover - optional dependency
        raise RuntimeError("python-docx is required to read .docx") from exc
    document = docx.Document(str(path))
    parts = [paragraph.text for paragraph in document.paragraphs if paragraph.text.strip()]
    for table in document.tables:
        for row in table.rows:
            parts.append("\t".join(cell.text.strip() for cell in row.cells))
    return "\n".join(parts)


def _pptx_text(path: Path) -> str:
    try:
        from pptx import Presentation
    except Exception as exc:  # pragma: no cover - optional dependency
        raise RuntimeError("python-pptx is required to read .pptx") from exc
    presentation = Presentation(str(path))
    parts: List[str] = []
    for number, slide in enumerate(presentation.slides, start=1):
        lines = []
        for shape in slide.shapes:
            if hasattr(shape, "text") and shape.text.strip():
                lines.append(shape.text.strip())
        parts.append("【第%d页】\n%s" % (number, "\n".join(lines)))
    return "\n\n".join(parts)


def _pdf_text(path: Path) -> str:
    try:
        from pypdf import PdfReader
    except Exception as exc:  # pragma: no cover - optional dependency
        raise RuntimeError("pypdf is required to read .pdf") from exc
    reader = PdfReader(str(path))
    pages = [page.extract_text() or "" for page in reader.pages]
    return "\n\n".join(pages)


def _extract_text(path: Path, kind: str) -> str:
    if kind == "text":
        return path.read_text(encoding="utf-8-sig", errors="replace")
    if kind == "word_text":
        return _docx_text(path)
    if kind == "presentation_text":
        return _pptx_text(path)
    if kind == "pdf_text":
        return _pdf_text(path)
    if kind == "structured_text":
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return json.dumps(data, ensure_ascii=False, indent=1)
    if kind == "structured_records":
        rows: List[str] = []
        if path.suffix.lower() == ".jsonl":
            with path.open("r", encoding="utf-8-sig") as handle:
                for line in handle:
                    if line.strip():
                        rows.append(json.dumps(json.loads(line), ensure_ascii=False))
        else:
            with path.open("r", encoding="utf-8-sig", newline="") as handle:
                for row in csv.DictReader(handle):
                    rows.append(json.dumps(row, ensure_ascii=False))
        return "\n".join(rows)
    return ""


class ContentIngestor:
    """Read a file/folder and produce normalized material documents."""

    def inspect(self, path: Path) -> MaterialDocument:
        path = Path(path).expanduser().resolve()
        suffix = path.suffix.lower()
        kind = SUPPORTED_EXTENSIONS.get(suffix, "unsupported")
        metadata = {
            "name": path.name,
            "size": path.stat().st_size if path.exists() else None,
            "extension": suffix,
        }
        if kind == "unsupported":
            return MaterialDocument(
                source_path=str(path),
                kind=kind,
                metadata=metadata,
                warnings=["不支持的文件类型：" + suffix],
            )
        if kind in ("video", "audio", "image"):
            return MaterialDocument(
                source_path=str(path),
                kind=kind,
                metadata=metadata,
                pending_modalities=[kind],
                warnings=["多模态文件已登记，等待后续视觉/语音解析器"],
            )
        text = _extract_text(path, kind)
        if len(text.strip()) < 40:
            warnings = ["文本内容过少，可能是扫描件或图片型教材"]
            pending = ["image"] if kind == "pdf_text" else []
        else:
            warnings = []
            pending = []
        return MaterialDocument(
            source_path=str(path),
            kind=kind,
            text=text,
            metadata=metadata,
            warnings=warnings,
            pending_modalities=pending,
        )

    def inspect_many(self, paths: List[Path]) -> List[MaterialDocument]:
        documents: List[MaterialDocument] = []
        for path in paths:
            path = Path(path)
            if path.is_dir():
                for child in sorted(path.rglob("*")):
                    if child.is_file() and child.suffix.lower() in SUPPORTED_EXTENSIONS:
                        documents.append(self.inspect(child))
            elif path.is_file():
                documents.append(self.inspect(path))
        return documents
