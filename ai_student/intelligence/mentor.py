"""Optional evidence-grounded AI mentor with strict provenance and fallback.

The model only receives a bounded analytics snapshot.  It never receives the
stored API key or arbitrary local files.  Its JSON answer is validated into a
typed report and stored with the evidence hash so a later reviewer can tell
which data the inference was based on.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from ai_student.analytics.engine import LearningAnalytics, stable_hash
from ai_student.analytics.report import (
    OFFLINE_MODEL_VERSION,
    build_offline_report,
    render_report_markdown,
)
from ai_student.intelligence.contracts import DiagnosticReport, parse_json_object
from ai_student.storage.database import TyploreStore
from ai_student.trajectory.events import normalize_timestamp, utc_now


class MentorUnavailable(RuntimeError):
    """Raised when the optional external model cannot produce a diagnosis."""


@dataclass
class MentorConfig:
    provider: str = "remote"
    base_url: str = ""
    model: str = ""
    api_key: str = ""
    timeout_seconds: int = 120
    temperature: float = 0.2
    source: str = "manual"

    def validate(self) -> "MentorConfig":
        self.provider = (self.provider or "remote").strip()
        self.base_url = (self.base_url or "").strip().rstrip("/")
        self.model = (self.model or "").strip()
        if not self.base_url:
            raise MentorUnavailable("AI 模型未配置：缺少接口地址")
        if not self.model:
            raise MentorUnavailable("AI 模型未配置：缺少模型名")
        if not 1 <= int(self.timeout_seconds) <= 600:
            raise ValueError("timeout_seconds must be between 1 and 600")
        if not 0.0 <= float(self.temperature) <= 2.0:
            raise ValueError("temperature must be between 0 and 2")
        return self

    @property
    def model_version(self) -> str:
        base = self.provider or "remote"
        return base + ":" + self.model

    def redacted(self) -> Dict[str, Any]:
        return {
            "provider": self.provider,
            "base_url": self.base_url,
            "model": self.model,
            "api_key": "***" if self.api_key else "",
            "timeout_seconds": self.timeout_seconds,
            "temperature": self.temperature,
            "source": self.source,
        }


@dataclass(frozen=True)
class DiagnosisResult:
    report_id: str
    report: DiagnosticReport
    markdown: str
    snapshot: Dict[str, Any]
    evidence_hash: str
    persisted: bool = True


_SYSTEM_PROMPT = """你是 Typlore V6 的学情诊断助手。你只能依据用户提供的证据快照进行推断。

强制规则：
1. 证据中的 real / self_reported / simulated / inferred 必须严格区分；模拟数据只能用于流程演练，不能写成真实学生水平。
2. 不编造证据中没有的分数、排名、课程、家庭信息或诊断。
3. 建议必须可执行、短小、可验证；优先复习到期和薄弱知识点。
4. 不把相关当因果，不做高利害判断。
5. 只输出一个 JSON 对象，不要 Markdown 代码块，不要额外解释。

JSON 字段：
{
  "summary": "2-4句中文结论",
  "strengths": ["最多4条"],
  "risks": ["最多5条"],
  "next_actions": [{"title": "行动", "reason": "理由", "target": "知识点"}],
  "socratic_questions": ["最多5个中文问题"],
  "parent_advice": ["最多3条给教师/家长的建议"],
  "limitations": ["最多4条数据边界"],
  "confidence": 0.0到1.0之间
}
"""


def _extract_content(data: Dict[str, Any]) -> str:
    choices = data.get("choices") or []
    if choices:
        return str(((choices[0].get("message") or {}).get("content")) or "").strip()
    message = data.get("message") or {}
    return str(message.get("content") or "").strip()


def _http_error_message(error: Exception, api_key: str) -> str:
    if isinstance(error, urllib.error.HTTPError):
        body = ""
        try:
            body = error.read().decode("utf-8", "replace")
        except Exception:
            pass
        text = "HTTP %s %s" % (error.code, body[:500] if body else error.reason)
    else:
        text = str(error)
    if api_key:
        text = text.replace(api_key, "***")
    return text


def default_transport(config: MentorConfig, messages: List[Dict[str, str]]) -> str:
    """Call an OpenAI-compatible or Ollama chat endpoint with stdlib only."""

    headers = {"Content-Type": "application/json"}
    base = config.base_url.rstrip("/")
    ollama_native = (
        config.provider == "ollama"
        and "/v1" not in base
        and not base.endswith("/api/chat")
    )
    if ollama_native:
        url = base + "/api/chat"
        payload = {
            "model": config.model,
            "messages": messages,
            "stream": False,
            "options": {"temperature": config.temperature},
        }
    else:
        url = base if base.endswith("/chat/completions") else base + "/chat/completions"
        payload = {
            "model": config.model,
            "messages": messages,
            "temperature": config.temperature,
            "stream": False,
        }
        if config.api_key:
            headers["Authorization"] = "Bearer " + config.api_key
    request = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=config.timeout_seconds) as response:
            data = json.loads(response.read().decode("utf-8", "replace"))
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError) as exc:
        raise MentorUnavailable(
            "AI 模型调用失败：" + _http_error_message(exc, config.api_key)
        ) from exc
    if not isinstance(data, dict):
        raise MentorUnavailable("AI 模型返回了非 JSON 响应")
    content = _extract_content(data)
    if not content:
        raise MentorUnavailable("AI 模型未返回内容")
    return content


class MentorService:
    def __init__(
        self,
        store: TyploreStore,
        transport: Optional[Callable[[MentorConfig, List[Dict[str, str]]], str]] = None,
        now_factory: Callable[[], str] = utc_now,
    ) -> None:
        self.store = store
        self.transport = transport or default_transport
        self.now_factory = now_factory

    def snapshot(self, student_id: str, at: Optional[str] = None) -> Dict[str, Any]:
        return LearningAnalytics(self.store, now_factory=self.now_factory).snapshot(
            student_id, at=at
        )

    def build_messages(self, snapshot: Dict[str, Any]) -> List[Dict[str, str]]:
        # Keep the payload bounded; the snapshot is already capped by analytics.
        evidence = json.dumps(snapshot, ensure_ascii=False, sort_keys=True, indent=1)
        if len(evidence) > 24000:
            evidence = evidence[:24000] + "\n…（证据过长已截断）"
        user = (
            "以下证据快照由 Typlore V6 数据库生成，请按系统规则返回 JSON。\n\n"
            "```json\n" + evidence + "\n```"
        )
        return [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": user},
        ]

    def offline_diagnose(
        self,
        student_id: str,
        at: Optional[str] = None,
        persist: bool = True,
    ) -> DiagnosisResult:
        snapshot = self.snapshot(student_id, at=at)
        report = build_offline_report(snapshot)
        evidence_hash = stable_hash(snapshot)
        markdown = render_report_markdown(
            report, snapshot, "离线规则引擎（无需网络）"
        )
        self.store.register_model_version(
            model_version=OFFLINE_MODEL_VERSION,
            provider="typlore-local",
            model_name="OfflineRules",
            purpose="offline-diagnosis",
            metadata={"report_kind": report.kind},
            data_origin="inferred",
            timestamp=report.generated_at,
        )
        report_id = ""
        if persist:
            report_id = self.store.record_analysis_report(
                student_id=student_id,
                kind=report.kind,
                title=report.title,
                summary=report.summary,
                structured=report.to_structured(),
                markdown=markdown,
                evidence_hash=evidence_hash,
                data_origin=report.data_origin,
                model_version=report.model_version,
                timestamp=report.generated_at,
            )
        return DiagnosisResult(
            report_id=report_id,
            report=report,
            markdown=markdown,
            snapshot=snapshot,
            evidence_hash=evidence_hash,
            persisted=persist,
        )

    def diagnose(
        self,
        student_id: str,
        config: MentorConfig,
        at: Optional[str] = None,
        persist: bool = True,
    ) -> DiagnosisResult:
        config.validate()
        snapshot = self.snapshot(student_id, at=at)
        messages = self.build_messages(snapshot)
        raw = self.transport(config, messages)
        try:
            parsed = parse_json_object(raw)
            report = DiagnosticReport.from_dict(
                {
                    **parsed,
                    "kind": "ai_diagnosis",
                    "title": "Typlore V6 AI 学情诊断 · "
                    + snapshot["student"]["display_name"],
                    "data_origin": "inferred",
                    "model_version": config.model_version,
                    "confidence": min(0.90, max(0.0, float(parsed.get("confidence", 0.55)))),
                    "generated_at": self.now_factory(),
                }
            )
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            raise MentorUnavailable(
                "AI 模型返回内容无法解析为合格诊断 JSON：" + str(exc)[:200]
            ) from exc
        if not report.summary:
            raise MentorUnavailable("AI 模型未给出诊断摘要")
        report.limitations = list(report.limitations) + [
            snapshot["data_quality"]["note"],
            "AI 诊断由模型基于证据快照推断，置信度是模型自评，不是统计保证。",
        ]
        report.validate()
        evidence_hash = stable_hash(snapshot)
        markdown = render_report_markdown(
            report,
            snapshot,
            "AI 模型 %s（%s）" % (config.model, config.provider),
        )
        self.store.register_model_version(
            model_version=config.model_version,
            provider=config.provider,
            model_name=config.model,
            purpose="evidence-grounded-diagnosis",
            metadata={"temperature": config.temperature, "source": config.source},
            data_origin="inferred",
            timestamp=self.now_factory(),
        )
        report_id = ""
        if persist:
            report_id = self.store.record_analysis_report(
                student_id=student_id,
                kind=report.kind,
                title=report.title,
                summary=report.summary,
                structured=report.to_structured(),
                markdown=markdown,
                evidence_hash=evidence_hash,
                data_origin="inferred",
                model_version=config.model_version,
                timestamp=report.generated_at,
            )
        return DiagnosisResult(
            report_id=report_id,
            report=report,
            markdown=markdown,
            snapshot=snapshot,
            evidence_hash=evidence_hash,
            persisted=persist,
        )
