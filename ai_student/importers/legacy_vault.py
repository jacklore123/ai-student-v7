"""Loss-aware, idempotent importer for the V5 data warehouse.

The V5 warehouse is a directory containing JSON/JSONL files such as
``learning_episodes.jsonl`` and ``skill_states.json``.  This importer never
changes those files.  It maps each episode into one V6 learning event and one
assessment, seeds the knowledge projection from ``skill_states.json`` when
available, and stores the full V5 metadata snapshot for later inspection.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from ai_student.storage.database import TyploreStore
from ai_student.student.knowledge import format_utc
from ai_student.trajectory.assessments import AssessmentRecord
from ai_student.trajectory.events import LearningEvent, utc_now


def legacy_knowledge_id(subject: str, name: str) -> str:
    """Stable V6 identifier derived from a V5 subject + skill name pair."""

    payload = (subject or "").strip() + "\x1f" + (name or "").strip()
    return "v5-" + hashlib.sha1(payload.encode("utf-8")).hexdigest()[:16]


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class LegacyVaultPaths:
    root: Path
    dataset_dir: Path

    @property
    def episodes(self) -> Path:
        return self.dataset_dir / "learning_episodes.jsonl"

    @property
    def skills(self) -> Path:
        return self.dataset_dir / "skill_states.json"

    @property
    def errors(self) -> Path:
        return self.dataset_dir / "errors.jsonl"

    @property
    def memory(self) -> Path:
        return self.dataset_dir / "memory_records.jsonl"

    @property
    def level_rating(self) -> Path:
        return self.dataset_dir / "level_rating.json"

    @property
    def state_json(self) -> Path:
        for candidate in (
            self.root / "state.json",
            self.root / "数据" / "state.json",
            self.root / "state" / "state.json",
        ):
            if candidate.is_file():
                return candidate
        return self.root / "state.json"

    @classmethod
    def resolve(cls, path: Path) -> "LegacyVaultPaths":
        root = Path(path).expanduser().resolve()
        if root.is_file():
            root = root.parent
        if (root / "learning_episodes.jsonl").is_file():
            dataset = root
        elif (root / "数据集").is_dir():
            dataset = root / "数据集"
        else:
            # Allow passing a state / data folder that only contains state.json.
            dataset = root
        return cls(root=root, dataset_dir=dataset)

    def available_files(self) -> Dict[str, Path]:
        found = {}
        for name in ("episodes", "skills", "errors", "memory", "level_rating"):
            path = getattr(self, name)
            if path.is_file():
                found[name] = path
        return found


def _coerce_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _coerce_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _clamp01(value: Any, default: float = 0.0) -> float:
    return max(0.0, min(1.0, _coerce_float(value, default)))


def _parse_legacy_timestamp(
    value: Any,
    fallback: str,
) -> Tuple[str, bool]:
    """Return a UTC timestamp and whether the fallback was used.

    V5 stores naive local timestamps with second precision.  A naive legacy
    value is interpreted in the machine's local timezone before conversion to
    UTC; this is recorded in the import report rather than silently treated as
    UTC.
    """

    if isinstance(value, str) and value.strip():
        text = value.strip()
        parse_text = text[:-1] + "+00:00" if text.endswith("Z") else text
        try:
            parsed = datetime.fromisoformat(parse_text)
            if parsed.tzinfo is None:
                parsed = parsed.astimezone()
            return format_utc(parsed), False
        except ValueError:
            return fallback, True
    return fallback, True


def _resolve_knowledge(episode: Dict[str, Any]) -> Tuple[str, str, str, str]:
    subject = str(episode.get("subject") or "unknown").strip() or "unknown"
    name = str(episode.get("skill") or episode.get("knowledge") or "").strip()
    if not name:
        name = "未命名知识点"
    chapter = str(episode.get("chapter") or "").strip()
    return legacy_knowledge_id(subject, name), subject, name, chapter


def _episode_outcome(episode: Dict[str, Any]) -> Optional[str]:
    correct = episode.get("correct")
    if correct is True:
        return "correct"
    if correct is False:
        return "retry_correct" if episode.get("retry_correct") else "incorrect"
    if episode.get("learning_action") == "xiuxi" or episode.get("question") == "(休息恢复)":
        return "rest"
    return None


def _episode_timestamp(episode: Dict[str, Any], fallback: str) -> Tuple[str, bool]:
    return _parse_legacy_timestamp(episode.get("timestamp"), fallback)


def _episode_id(episode: Dict[str, Any], raw_line: str) -> str:
    identifier = str(episode.get("episode_id") or "").strip()
    if identifier:
        return identifier
    return "line-" + _sha256_text(raw_line)[:24]


def _event_id_for_episode(episode_id: str) -> str:
    return "v5ep-" + episode_id


def _assessment_id_for_episode(episode_id: str) -> str:
    return "v5as-" + episode_id


@dataclass
class _FileImportResult:
    source_kind: str
    path: str
    sha256: str
    skipped_unchanged: bool = False
    report: Dict[str, Any] = field(default_factory=dict)


class V5VaultImporter:
    """Import a V5 warehouse into a TyploreStore without touching V5 files."""

    MODEL_VERSION = "v5-rule-engine"

    def __init__(self, store: TyploreStore, now: Optional[str] = None) -> None:
        self.store = store
        self.now = now or utc_now()
        self._warnings: List[str] = []

    def import_vault(
        self,
        vault_path: Path,
        student_id: str,
        display_name: Optional[str] = None,
        force: bool = False,
    ) -> Dict[str, Any]:
        paths = LegacyVaultPaths.resolve(vault_path)
        files = paths.available_files()
        if not files:
            raise ValueError(
                "未找到 V5 学习数据文件: " + str(paths.dataset_dir)
            )
        self._warnings = []
        if self.store.get_student(student_id) is None:
            inferred_name = self._infer_display_name(paths) or "V5 学生"
            self.store.create_student(
                student_id=student_id,
                display_name=display_name or inferred_name,
                metadata={
                    "importer": "V5VaultImporter/1",
                    "legacy_vault": str(paths.root),
                },
            )
        elif display_name:
            self.store.update_student_display_name(student_id, display_name)

        self.store.register_model_version(
            model_version=self.MODEL_VERSION,
            provider="typlore-local",
            model_name="AIStudentEngine",
            purpose="legacy-rule-simulation",
            metadata={"imported_from": "V5.0"},
            data_origin="simulated",
            timestamp=self.now,
        )

        hashes: Dict[str, str] = {}
        for name, path in files.items():
            hashes[name] = _sha256_file(path)

        episode_result = self._import_episodes(
            paths, student_id, files, hashes, force
        )
        skill_result = self._import_skills(
            paths, student_id, files, hashes, force, episode_result
        )

        snapshot_id = self._write_v5_snapshot(
            paths, student_id, files, hashes, episode_result, skill_result
        )

        report: Dict[str, Any] = {
            "ok": True,
            "student_id": student_id,
            "vault_root": str(paths.root),
            "dataset_dir": str(paths.dataset_dir),
            "source_hashes": hashes,
            "files": sorted(files),
            "episodes": episode_result.report,
            "skills": skill_result.report,
            "warnings": list(dict.fromkeys(self._warnings)),
            "snapshot_id": snapshot_id,
            "imported_at": self.now,
        }
        report["knowledge_states"] = len(
            self.store.get_knowledge_states(student_id)
        )
        return report

    # ----------------------------------------------------------- episodes --
    def _existing_event_ids(self, student_id: str) -> set:
        existing = set()
        for event in self.store.query_events(student_id):
            existing.add(event.event_id)
        return existing

    def _import_episodes(
        self,
        paths: LegacyVaultPaths,
        student_id: str,
        files: Dict[str, Path],
        hashes: Dict[str, str],
        force: bool,
    ) -> _FileImportResult:
        result = _FileImportResult(
            source_kind="v5.episodes",
            path=str(paths.episodes),
            sha256=hashes.get("episodes", ""),
        )
        if "episodes" not in files:
            result.report = {"present": False}
            return result
        if not force and self.store.find_import(
            student_id, "v5.episodes", result.sha256
        ) is not None:
            result.skipped_unchanged = True
            result.report = {"present": True, "skipped_unchanged": True}
            return result

        self._episode_rows: List[Dict[str, Any]] = []
        invalid = 0
        read = 0
        for line in paths.episodes.read_text(encoding="utf-8-sig").splitlines():
            if not line.strip():
                continue
            read += 1
            try:
                episode = json.loads(line)
            except json.JSONDecodeError:
                invalid += 1
                continue
            if not isinstance(episode, dict):
                invalid += 1
                continue
            self._episode_rows.append({"raw_line": line, "episode": episode})

        existing = self._existing_event_ids(student_id)
        imported_events = 0
        imported_assessments = 0
        already_imported = 0
        timestamp_fallbacks = 0
        episode_timestamps: Dict[str, str] = {}
        episode_day_timestamps: Dict[Tuple[str, int], str] = {}
        knowledge_points: Dict[str, Tuple[str, str, str]] = {}
        pending_events: List[LearningEvent] = []
        pending_assessments: List[AssessmentRecord] = []

        for item in self._episode_rows:
            episode = item["episode"]
            raw_line = item["raw_line"]
            episode_id = _episode_id(episode, raw_line)
            event_id = _event_id_for_episode(episode_id)
            if event_id in existing:
                already_imported += 1
                continue
            kp_id, subject, name, chapter = _resolve_knowledge(episode)
            knowledge_points[kp_id] = (subject, name, chapter)
            timestamp, fallback = _episode_timestamp(episode, self.now)
            if fallback:
                timestamp_fallbacks += 1
            day_index = max(0, _coerce_int(episode.get("day"), 0))
            outcome = _episode_outcome(episode)
            is_rest = outcome == "rest" or episode.get("learning_action") == "xiuxi"
            event_type = "rest" if is_rest else "practice"
            action = str(episode.get("learning_action") or "unknown")
            observation = {
                "correct": episode.get("correct"),
                "retry": episode.get("retry"),
                "retry_correct": episode.get("retry_correct"),
                "before_mastery": episode.get("before_mastery"),
                "after_mastery": episode.get("after_mastery"),
                "error_type": episode.get("error_type", ""),
                "misconception": episode.get("misconception", ""),
                "correction": episode.get("correction", ""),
                "attention": episode.get("attention"),
                "fatigue": episode.get("fatigue"),
                "motivation": episode.get("motivation"),
                "retention": episode.get("retention"),
                "day_semantics": "v5_sim_day",
                "legacy_timestamp": episode.get("timestamp"),
            }
            event = LearningEvent(
                event_id=event_id,
                student_id=student_id,
                timestamp=timestamp,
                day_index=day_index,
                session_id="legacy-v5",
                event_type=event_type,
                subject=subject,
                knowledge_id=kp_id,
                action=action,
                input={
                    "question": episode.get("question", ""),
                    "material": episode.get("learning_material", ""),
                    "legacy_skill_id": episode.get("skill"),
                    "legacy_day": episode.get("day"),
                },
                observation=observation,
                evidence_source="v5.learning_episodes.jsonl",
                data_origin="simulated",
                recorded_at=self.now,
            )
            pending_events.append(event)
            existing.add(event_id)
            episode_timestamps[kp_id] = max(
                timestamp, episode_timestamps.get(kp_id, timestamp)
            )
            key = (kp_id, day_index)
            episode_day_timestamps[key] = max(
                timestamp, episode_day_timestamps.get(key, timestamp)
            )
            if outcome in ("correct", "incorrect", "retry_correct", "rest"):
                score = {
                    "correct": 1.0,
                    "retry_correct": 0.5,
                    "incorrect": 0.0,
                    "rest": None,
                }[outcome]
                assessment = AssessmentRecord(
                    assessment_id=_assessment_id_for_episode(episode_id),
                    student_id=student_id,
                    knowledge_id=kp_id,
                    event_id=event_id,
                    timestamp=timestamp,
                    score=score,
                    max_score=None if score is None else 1.0,
                    outcome=outcome,
                    evidence={
                        "legacy": {
                            "episode_id": episode_id,
                            "skill": episode.get("skill"),
                            "day": episode.get("day"),
                            "before_mastery": episode.get("before_mastery"),
                            "after_mastery": episode.get("after_mastery"),
                            "error_type": episode.get("error_type", ""),
                            "misconception": episode.get("misconception", ""),
                            "correction": episode.get("correction", ""),
                            "retry": episode.get("retry"),
                            "retry_correct": episode.get("retry_correct"),
                            "source": "v5.learning_episodes.jsonl",
                        }
                    },
                    data_origin="simulated",
                    model_version=self.MODEL_VERSION,
                )
                pending_assessments.append(assessment)
            imported_events += 1

        with self.store.atomic():
            for kp_id, (subject, name, chapter) in knowledge_points.items():
                self.store.upsert_knowledge_point(
                    knowledge_id=kp_id,
                    subject=subject,
                    chapter=chapter,
                    name=name,
                    description="从 V5 学习闭环导入的知识点（模拟来源）",
                    data_origin="simulated",
                    metadata={
                        "legacy_source": "v5.learning_episodes.jsonl",
                        "source_subject": subject,
                    },
                    timestamp=self.now,
                )
            for event in pending_events:
                self.store.write_learning_event(event)
            for assessment in pending_assessments:
                self.store.record_assessment(
                    assessment,
                    update_knowledge=True,
                )
                imported_assessments += 1

        result.report = {
            "present": True,
            "read": read,
            "invalid_lines": invalid,
            "imported_events": imported_events,
            "imported_assessments": imported_assessments,
            "already_imported": already_imported,
            "timestamp_fallbacks": timestamp_fallbacks,
            "knowledge_points": len(knowledge_points),
        }
        if invalid:
            self._warnings.append(
                f"learning_episodes.jsonl 有 {invalid} 行无法解析，已跳过并保留原文件"
            )
        if timestamp_fallbacks:
            self._warnings.append(
                f"{timestamp_fallbacks} 条 episode 缺少可解析时间，使用导入时间作为事件时间"
            )
        self._episode_timestamps = episode_timestamps
        self._episode_day_timestamps = episode_day_timestamps
        self._episode_knowledge = knowledge_points
        if read or imported_events or imported_assessments or already_imported:
            self.store.record_import(
                student_id,
                "v5.episodes",
                str(paths.episodes),
                result.sha256,
                {
                    "counts": result.report,
                    "imported_at": self.now,
                    "data_origin": "simulated",
                },
                timestamp=self.now,
            )
        return result

    # ------------------------------------------------------------- skills --
    def _import_skills(
        self,
        paths: LegacyVaultPaths,
        student_id: str,
        files: Dict[str, Path],
        hashes: Dict[str, str],
        force: bool,
        episode_result: _FileImportResult,
    ) -> _FileImportResult:
        result = _FileImportResult(
            source_kind="v5.skills",
            path=str(paths.skills),
            sha256=hashes.get("skills", ""),
        )
        if "skills" not in files:
            result.report = {"present": False}
            return result
        if not force and self.store.find_import(
            student_id, "v5.skills", result.sha256
        ) is not None:
            result.skipped_unchanged = True
            result.report = {"present": True, "skipped_unchanged": True}
            return result
        try:
            raw = json.loads(paths.skills.read_text(encoding="utf-8-sig"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            self._warnings.append(
                "skill_states.json 无法解析，知识点掌握度仅使用 episode 评估投影"
            )
            result.report = {"present": True, "invalid": True}
            return result
        if isinstance(raw, dict):
            skill_values: Iterable[Dict[str, Any]] = [
                value for value in raw.values() if isinstance(value, dict)
            ]
        elif isinstance(raw, list):
            skill_values = [value for value in raw if isinstance(value, dict)]
        else:
            skill_values = []

        episode_timestamps = getattr(self, "_episode_timestamps", {})
        episode_day_timestamps = getattr(self, "_episode_day_timestamps", {})
        if not episode_timestamps:
            for event in self.store.query_events(student_id):
                if event.session_id != "legacy-v5" or not event.knowledge_id:
                    continue
                episode_timestamps[event.knowledge_id] = max(
                    event.timestamp,
                    episode_timestamps.get(event.knowledge_id, event.timestamp),
                )
                day_key = (event.knowledge_id, event.day_index)
                episode_day_timestamps[day_key] = max(
                    event.timestamp,
                    episode_day_timestamps.get(day_key, event.timestamp),
                )
        imported = 0
        with self.store.atomic():
            for skill in skill_values:
                subject = str(skill.get("subject") or "").strip()
                name = str(skill.get("skill_name") or skill.get("name") or "").strip()
                legacy_key = str(skill.get("skill_id") or "").strip()
                if not name and "::" in legacy_key:
                    subject = subject or legacy_key.split("::", 1)[0]
                    name = legacy_key.split("::", 1)[1]
                if not name:
                    continue
                subject = subject or "unknown"
                chapter = str(skill.get("chapter") or "").strip()
                kp_id = legacy_knowledge_id(subject, name)
                self.store.upsert_knowledge_point(
                    knowledge_id=kp_id,
                    subject=subject,
                    chapter=chapter,
                    name=name,
                    description="从 V5 skill_states.json 导入的知识点（模拟来源）",
                    data_origin="simulated",
                    metadata={"legacy_skill_id": legacy_key},
                    timestamp=self.now,
                )
                last_seen_day = skill.get("last_seen")
                last_practiced_at = None
                if last_seen_day is not None:
                    last_practiced_at = episode_day_timestamps.get(
                        (kp_id, _coerce_int(last_seen_day, -1))
                    )
                if last_practiced_at is None:
                    last_practiced_at = episode_timestamps.get(kp_id)
                self.store.seed_knowledge_state(
                    student_id=student_id,
                    knowledge_id=kp_id,
                    mastery=_clamp01(skill.get("mastery"), 0.0),
                    confidence=_clamp01(skill.get("confidence"), 0.5),
                    attempts=max(0, _coerce_int(skill.get("attempts"), 0)),
                    correct_count=max(0, _coerce_int(skill.get("correct_count"), 0)),
                    error_count=max(0, _coerce_int(skill.get("error_count"), 0)),
                    streak=max(0, _coerce_int(skill.get("streak"), 0)),
                    last_practiced_at=last_practiced_at,
                    forgetting_rate=_clamp01(skill.get("forgetting_rate"), 0.02),
                    data_origin="simulated",
                    timestamp=self.now,
                )
                imported += 1
        result.report = {
            "present": True,
            "imported_skills": imported,
            "source_skill_count": len(skill_values),
        }
        if imported:
            self.store.record_import(
                student_id,
                "v5.skills",
                str(paths.skills),
                result.sha256,
                {"counts": result.report, "imported_at": self.now},
                timestamp=self.now,
            )
        return result

    # ----------------------------------------------------------- snapshot --
    def _write_v5_snapshot(
        self,
        paths: LegacyVaultPaths,
        student_id: str,
        files: Dict[str, Path],
        hashes: Dict[str, str],
        episode_result: _FileImportResult,
        skill_result: _FileImportResult,
    ) -> str:
        errors: List[Any] = []
        rating: Dict[str, Any] = {}
        if "errors" in files:
            try:
                for line in paths.errors.read_text(encoding="utf-8-sig").splitlines():
                    if line.strip():
                        try:
                            row = json.loads(line)
                            if isinstance(row, dict):
                                errors.append(row)
                        except json.JSONDecodeError:
                            continue
            except UnicodeDecodeError:
                self._warnings.append("errors.jsonl 编码无法解析")
        if "level_rating" in files:
            try:
                loaded = json.loads(paths.level_rating.read_text(encoding="utf-8-sig"))
                if isinstance(loaded, dict):
                    rating = loaded
            except (json.JSONDecodeError, UnicodeDecodeError):
                self._warnings.append("level_rating.json 无法解析")

        latest_events = self.store.query_events(student_id)
        day_index = max((event.day_index for event in latest_events), default=0)
        state = {
            "adapter": "V5VaultImporter/1",
            "legacy_v5": {
                "vault_root": str(paths.root),
                "dataset_dir": str(paths.dataset_dir),
                "files": sorted(files),
                "source_hashes": hashes,
                "level_rating": rating,
                "errors": errors,
                "counts": {
                    "episodes": episode_result.report,
                    "skills": skill_result.report,
                    "errors": len(errors),
                },
                "warnings": list(dict.fromkeys(self._warnings)),
            },
            "data_origin": "simulated",
            "schema_version": "typlore.v6/1",
        }
        snapshot = self.store.write_state_snapshot(
            student_id=student_id,
            state=state,
            day_index=day_index,
            data_origin="simulated",
            source="v5_vault_import",
            source_schema_version="5.0",
            timestamp=self.now,
            make_current=True,
        )
        for name in ("errors", "level_rating"):
            if name in files:
                self.store.record_import(
                    student_id,
                    "v5." + name,
                    str(getattr(paths, name)),
                    hashes[name],
                    {"imported": True, "imported_at": self.now},
                    timestamp=self.now,
                )
        return snapshot.snapshot_id

    def _infer_display_name(self, paths: LegacyVaultPaths) -> Optional[str]:
        state_path = paths.state_json
        if state_path.is_file():
            try:
                data = json.loads(state_path.read_text(encoding="utf-8-sig"))
                if isinstance(data, dict) and data.get("name"):
                    return str(data["name"]).strip() or None
            except (json.JSONDecodeError, UnicodeDecodeError):
                return None
        return None
