"""Command line for the Typlore V6 data, analytics and AI mentor layers."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

from ai_student.importers.legacy_vault import V5VaultImporter
from ai_student.importers.content_input import ContentIngestor
from ai_student.importers.multimodal import MultimodalDatasetImporter
from ai_student.intelligence.mentor import (
    MentorConfig,
    MentorService,
    MentorUnavailable,
)
from ai_student.services.learning_service import LearningService
from ai_student.services.trajectory import TrajectoryService
from ai_student.storage.database import TyploreStore, default_database_path
from ai_student.student.v5_adapter import V5StateAdapter
from ai_student.trajectory.events import utc_now
from ai_student.experiments.uniform_acceleration import (
    UniformAccelerationExperiment,
)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m ai_student",
        description="Typlore V6 证据底座、学习分析与 AI 导师（不启动 V5 图形界面）",
    )
    parser.add_argument(
        "--db",
        metavar="PATH",
        help="数据库路径；默认是项目下的 数据/v6/typlore.db",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("init", help="创建或检查数据库")
    subparsers.add_parser("status", help="显示各表数量和 schema 状态")
    subparsers.add_parser("students", help="列出学生")

    import_parser = subparsers.add_parser("import-v5", help="导入 V5 state.json")
    import_parser.add_argument("path", metavar="STATE_JSON")
    import_parser.add_argument("--student-id", required=True)
    import_parser.add_argument("--name", help="显示名；默认读取旧 name 字段")

    vault_parser = subparsers.add_parser(
        "import-vault", help="导入 V5 数据仓库（episodes/skills/rating）"
    )
    vault_parser.add_argument("path", metavar="VAULT_DIR")
    vault_parser.add_argument("--student-id", default="student-local")
    vault_parser.add_argument("--name")
    vault_parser.add_argument(
        "--force", action="store_true", help="忽略导入账本，强制重新导入"
    )

    dataset_parser = subparsers.add_parser(
        "import-dataset", help="导入多模态仿真学生数据集 JSONL/CSV"
    )
    dataset_parser.add_argument("path", metavar="DATASET_FILE")
    dataset_parser.add_argument("--name-prefix", default="仿真学生")

    content_parser = subparsers.add_parser(
        "inspect-content", help="解析教材/课件/视频等统一内容输入"
    )
    content_parser.add_argument("path", metavar="FILE_OR_DIR")

    events_parser = subparsers.add_parser("events", help="查询学生的学习事件")
    events_parser.add_argument("--student-id", default="student-local")
    events_parser.add_argument("--start")
    events_parser.add_argument("--end")
    events_parser.add_argument("--event-type")
    events_parser.add_argument("--limit", type=int)

    knowledge_parser = subparsers.add_parser(
        "knowledge", help="查询知识点状态与到期复习"
    )
    knowledge_parser.add_argument("--student-id", default="student-local")
    knowledge_parser.add_argument("--subject")
    knowledge_parser.add_argument("--due-only", action="store_true")

    record_parser = subparsers.add_parser("record", help="记录一次自述学习")
    record_parser.add_argument("--student-id", default="student-local")
    record_parser.add_argument("--subject", required=True)
    record_parser.add_argument("--topic", required=True)
    record_parser.add_argument(
        "--outcome",
        choices=("correct", "partial", "incorrect", "unanswered"),
        default="correct",
    )
    record_parser.add_argument("--action", default="练习")
    record_parser.add_argument("--minutes", type=float)
    record_parser.add_argument("--notes", default="")
    record_parser.add_argument("--error-type", default="")
    record_parser.add_argument(
        "--origin",
        choices=("self_reported", "real"),
        default="self_reported",
    )

    report_parser = subparsers.add_parser(
        "report", help="生成离线诊断；加 --ai 尝试模型诊断"
    )
    report_parser.add_argument("--student-id", default="student-local")
    report_parser.add_argument("--at", help="诊断基准时间（ISO-8601，带时区）")
    report_parser.add_argument("--ai", action="store_true", help="调用已配置的模型")
    report_parser.add_argument("--ai-config", help="V5 配置 JSON 或专用 AI 配置 JSON")
    report_parser.add_argument("--api-url")
    report_parser.add_argument("--api-key-env", default="TYPLORE_AI_API_KEY")
    report_parser.add_argument("--model")
    report_parser.add_argument("--provider", default="remote")
    report_parser.add_argument("--out", help="把 Markdown 报告写入文件")
    report_parser.add_argument("--json", action="store_true", help="输出 JSON")
    report_parser.add_argument("--no-persist", action="store_true")

    reports_parser = subparsers.add_parser("reports", help="列出已保存诊断报告")
    reports_parser.add_argument("--student-id", default="student-local")
    reports_parser.add_argument("--limit", type=int, default=10)

    trajectory_parser = subparsers.add_parser(
        "trajectory", help="查询学生长期学习轨迹或状态对比"
    )
    trajectory_parser.add_argument("--student-id", default="student-local")
    trajectory_parser.add_argument("--at", help="某时刻状态")
    trajectory_parser.add_argument("--knowledge-id")
    trajectory_parser.add_argument(
        "--compare", nargs=2, metavar=("FIRST_AT", "SECOND_AT")
    )

    experiment_parser = subparsers.add_parser(
        "experiment", help="运行匀变速直线运动三学生模拟实验"
    )
    experiment_parser.add_argument("--seed", type=int, default=7)
    return parser


def _emit_json(value: Any) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2))


def _config_from_file(path: str) -> MentorConfig:
    raw = json.loads(Path(path).expanduser().read_text(encoding="utf-8-sig"))
    if not isinstance(raw, dict):
        raise ValueError("AI config must be a JSON object")
    # Accept a V5 config file or a compact V6 AI config.
    if "remote" in raw or "local" in raw:
        remote = raw.get("remote") or {}
        local = raw.get("local") or {}
        if remote.get("url") and remote.get("model"):
            return MentorConfig(
                provider="remote",
                base_url=str(remote.get("url") or ""),
                model=str(remote.get("model") or ""),
                api_key=str(remote.get("key") or ""),
                source="v5-config.remote",
            )
        if local.get("base") and local.get("model"):
            return MentorConfig(
                provider="ollama",
                base_url=str(local.get("base") or ""),
                model=str(local.get("model") or ""),
                source="v5-config.local",
            )
    return MentorConfig(
        provider=str(raw.get("provider") or "remote"),
        base_url=str(raw.get("base_url") or raw.get("url") or ""),
        model=str(raw.get("model") or ""),
        api_key=str(raw.get("api_key") or raw.get("key") or ""),
        timeout_seconds=int(raw.get("timeout_seconds") or 120),
        temperature=float(raw.get("temperature") or 0.2),
        source="v6-ai-config",
    )


def _resolve_ai_config(args: argparse.Namespace) -> MentorConfig:
    if args.ai_config:
        return _config_from_file(args.ai_config)
    if args.api_url or args.model:
        return MentorConfig(
            provider=args.provider,
            base_url=args.api_url or "",
            model=args.model or "",
            api_key=os.environ.get(args.api_key_env, ""),
            source="cli",
        )
    env_base = os.environ.get("TYPLORE_AI_BASE_URL", "")
    env_model = os.environ.get("TYPLORE_AI_MODEL", "")
    env_key = os.environ.get("TYPLORE_AI_API_KEY", "")
    if env_base and env_model:
        return MentorConfig(
            provider=os.environ.get("TYPLORE_AI_PROVIDER", "remote"),
            base_url=env_base,
            model=env_model,
            api_key=env_key,
            source="env",
        )
    raise MentorUnavailable(
        "未配置 AI：请设置 TYPLORE_AI_BASE_URL/TYPLORE_AI_MODEL/"
        "TYPLORE_AI_API_KEY，或传入 --ai-config / --api-url / --model"
    )


def _write_report_output(args: argparse.Namespace, result) -> None:
    if args.out:
        out_path = Path(args.out).expanduser()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(result.markdown, encoding="utf-8")
    if args.json:
        _emit_json(
            {
                "report_id": result.report_id,
                "kind": result.report.kind,
                "data_origin": result.report.data_origin,
                "model_version": result.report.model_version,
                "confidence": result.report.confidence,
                "evidence_hash": result.evidence_hash,
                "persisted": result.persisted,
                "markdown": result.markdown,
                "structured": result.report.to_structured(),
            }
        )
    else:
        print(result.markdown)
        if result.persisted:
            print("\n报告编号：" + result.report_id)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _build_parser().parse_args(argv)
    db_path = Path(args.db) if args.db else default_database_path()
    with TyploreStore(db_path) as store:
        if args.command == "init":
            _emit_json(store.validate_schema())
            print("数据库：" + str(store.db_path))
            return 0
        if args.command == "status":
            _emit_json(store.summary())
            return 0
        if args.command == "students":
            _emit_json(
                [
                    {
                        "student_id": student.student_id,
                        "display_name": student.display_name,
                        "status": student.status,
                        "created_at": student.created_at,
                        "updated_at": student.updated_at,
                    }
                    for student in store.list_students()
                ]
            )
            return 0
        if args.command == "import-v5":
            adapter = V5StateAdapter()
            adapted = adapter.read(Path(args.path))
            report = adapter.import_into(
                store,
                adapted,
                student_id=args.student_id,
                display_name=args.name,
            )
            _emit_json(report.to_dict())
            return 0
        if args.command == "import-vault":
            report = V5VaultImporter(store).import_vault(
                Path(args.path),
                student_id=args.student_id,
                display_name=args.name,
                force=args.force,
            )
            _emit_json(report)
            return 0
        if args.command == "import-dataset":
            report = MultimodalDatasetImporter(store).import_dataset(
                Path(args.path),
                display_name_prefix=args.name_prefix,
            )
            _emit_json(report)
            return 0
        if args.command == "inspect-content":
            documents = ContentIngestor().inspect_many([Path(args.path)])
            _emit_json([document.to_dict() for document in documents])
            return 0
        if args.command == "events":
            events = store.query_events(
                student_id=args.student_id,
                start=args.start,
                end=args.end,
                event_type=args.event_type,
                limit=args.limit,
            )
            _emit_json([event.to_dict() for event in events])
            return 0
        if args.command == "knowledge":
            states = store.get_knowledge_states(args.student_id, subject=args.subject)
            rows = []
            for state in states:
                if args.due_only and not state.is_due(utc_now()):
                    continue
                rows.append(state.to_dict())
            _emit_json(rows)
            return 0
        if args.command == "record":
            result = LearningService(store).record_manual_session(
                student_id=args.student_id,
                subject=args.subject,
                topic=args.topic,
                outcome=args.outcome,
                action=args.action,
                data_origin=args.origin,
                minutes=args.minutes,
                notes=args.notes,
                error_type=args.error_type,
            )
            _emit_json(result)
            return 0
        if args.command == "report":
            service = MentorService(store)
            if args.ai:
                try:
                    config = _resolve_ai_config(args)
                    result = service.diagnose(
                        args.student_id,
                        config,
                        at=args.at,
                        persist=not args.no_persist,
                    )
                except MentorUnavailable as exc:
                    print("AI 诊断不可用，已回退到离线规则诊断：" + str(exc))
                    result = service.offline_diagnose(
                        args.student_id,
                        at=args.at,
                        persist=not args.no_persist,
                    )
            else:
                result = service.offline_diagnose(
                    args.student_id,
                    at=args.at,
                    persist=not args.no_persist,
                )
            _write_report_output(args, result)
            return 0
        if args.command == "reports":
            _emit_json(
                [
                    {
                        "report_id": item["report_id"],
                        "kind": item["kind"],
                        "model_version": item["model_version"],
                        "data_origin": item["data_origin"],
                        "title": item["title"],
                        "created_at": item["created_at"],
                        "evidence_hash": item["evidence_hash"],
                    }
                    for item in store.list_analysis_reports(
                        args.student_id, limit=args.limit
                    )
                ]
            )
            return 0
        if args.command == "trajectory":
            service = TrajectoryService(store)
            if args.compare:
                _emit_json(
                    service.compare(
                        args.student_id, args.compare[0], args.compare[1]
                    )
                )
                return 0
            if args.knowledge_id:
                _emit_json(
                    service.knowledge_progression(
                        args.student_id, args.knowledge_id
                    )
                )
                return 0
            if args.at:
                _emit_json(service.state_at(args.student_id, args.at))
                return 0
            _emit_json(service.timeline(args.student_id))
            return 0
        if args.command == "experiment":
            _emit_json(
                UniformAccelerationExperiment(store, seed=args.seed).run()
            )
            return 0
    return 2
