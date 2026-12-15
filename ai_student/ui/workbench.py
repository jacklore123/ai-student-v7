"""Typlore V6 intelligence workbench integrated into the V5 desktop shell."""

from __future__ import annotations

import json
import os
import re
import threading
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any, Dict, Optional

from ai_student.analytics.engine import ERROR_META, LearningAnalytics
from ai_student.intelligence.mentor import (
    DiagnosisResult,
    MentorConfig,
    MentorService,
    MentorUnavailable,
)
from ai_student.services.learning_service import LearningService
from ai_student.storage.database import TyploreStore


BG = "#0E1117"
PANEL = "#161A22"
PANEL2 = "#12161D"
EDGE = "#252B36"
TXT = "#E8EAEE"
SUB = "#8B919D"
ACC = "#7A8CFF"
OK = "#7E9A88"
WARN = "#A89A72"
BAD = "#A98383"
VIOLET = "#8A93B8"
INPUT_BG = "#10141B"
LOG_BG = "#0D1117"
FONT = "Microsoft YaHei UI"


OUTCOME_LABELS = {
    "做对": "correct",
    "部分正确": "partial",
    "做错": "incorrect",
    "未作答 / 只看了讲解": "unanswered",
}

ERROR_LABELS = {"（不指定）": ""}
ERROR_LABELS.update({meta[0]: code for code, meta in ERROR_META.items()})


def _readonly_text(parent: tk.Misc, **kwargs) -> tk.Text:
    frame = tk.Frame(parent, bg=PANEL)
    text = tk.Text(
        frame,
        width=1,
        wrap="word",
        bg=LOG_BG,
        fg=TXT,
        insertbackground=TXT,
        selectbackground="#26364A",
        relief="flat",
        padx=12,
        pady=10,
        font=(FONT, 10),
        highlightthickness=0,
        **kwargs,
    )
    scroll = ttk.Scrollbar(
        frame,
        orient="vertical",
        command=text.yview,
        style="V6.Vertical.TScrollbar",
    )
    text.configure(yscrollcommand=scroll.set)
    scroll.pack(side="right", fill="y")
    text.pack(side="left", fill="both", expand=True)
    text.configure(state="disabled")
    frame.text = text  # type: ignore[attr-defined]
    return frame


def _set_text(text: tk.Text, value: str) -> None:
    text.configure(state="normal")
    text.delete("1.0", "end")
    text.insert("1.0", value)
    text.configure(state="disabled")
    text.see("1.0")


def _set_markdown(text: tk.Text, markdown: str) -> None:
    """Render a small, safe subset of Markdown into a read-only Text widget."""

    text.configure(state="normal")
    text.delete("1.0", "end")
    text.tag_configure(
        "h1", font=(FONT, 15, "bold"), foreground=TXT, spacing1=4, spacing3=6
    )
    text.tag_configure(
        "h2", font=(FONT, 11, "bold"), foreground=ACC, spacing1=10, spacing3=4
    )
    text.tag_configure("quote", foreground=SUB, lmargin1=8, lmargin2=8)
    text.tag_configure("bullet", lmargin1=8, lmargin2=24)
    text.tag_configure("rule", foreground=EDGE)
    for raw_line in markdown.splitlines():
        if raw_line.startswith("## "):
            text.insert("end", raw_line[3:] + "\n", "h2")
        elif raw_line.startswith("# "):
            text.insert("end", raw_line[2:] + "\n", "h1")
        elif raw_line.startswith("> "):
            text.insert("end", "▸ " + raw_line[2:] + "\n", "quote")
        elif raw_line.startswith("- "):
            text.insert("end", "• " + raw_line[2:] + "\n", "bullet")
        elif raw_line.strip() == "---":
            text.insert("end", "─" * 36 + "\n", "rule")
        else:
            text.insert("end", raw_line + "\n")
    text.configure(state="disabled")
    text.see("1.0")


class V6Workbench(tk.Toplevel):
    """A single-window cockpit for evidence, records, diagnosis and import."""

    STUDENT_ID = "student-local"

    def __init__(self, app: Any) -> None:
        super().__init__(app.root)
        self.app = app
        self.store: TyploreStore = app._v6_store
        self.bridge = app._v6_bridge
        self.title("🧠 Typlore V6 智能驾驶舱")
        self.geometry("1160x800")
        self.minsize(980, 680)
        self.configure(bg=BG)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._busy = False
        self._last_markdown = ""
        self._last_structured: Optional[Dict[str, Any]] = None
        self._last_report_meta: Dict[str, Any] = {}
        self._loaded_latest_report = False
        self._refresh_job = None
        self._overview_text_data: Dict[str, Any] = {}
        self._build()
        self.refresh()
        self._schedule_refresh()

    # ------------------------------------------------------------ layout --
    def _build(self) -> None:
        header = tk.Frame(self, bg=PANEL, highlightbackground=EDGE, highlightthickness=1)
        header.pack(fill="x")
        tk.Label(
            header,
            text="🧠 V6 智能驾驶舱",
            bg=PANEL,
            fg=TXT,
            font=(FONT, 15, "bold"),
        ).pack(side="left", padx=14, pady=10)
        tk.Label(
            header,
            text="证据驱动的学习诊断 · 模拟与真实严格分离",
            bg=PANEL,
            fg=SUB,
            font=(FONT, 9),
        ).pack(side="left", padx=(4, 10))
        tk.Button(
            header,
            text="刷新",
            command=self.refresh,
            bg=PANEL2,
            fg=TXT,
            relief="flat",
            font=(FONT, 9),
            cursor="hand2",
            padx=10,
        ).pack(side="right", padx=10, pady=8)
        self.status = tk.Label(header, text="", bg=PANEL, fg=SUB, font=(FONT, 9))
        self.status.pack(side="right", padx=4)

        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("V6.TNotebook", background=BG, borderwidth=0)
        style.configure(
            "V6.TNotebook.Tab",
            background=PANEL2,
            foreground=SUB,
            padding=(14, 7),
            font=(FONT, 10),
        )
        style.map(
            "V6.TNotebook.Tab",
            background=[("selected", PANEL)],
            foreground=[("selected", ACC)],
        )
        style.configure(
            "V6.Vertical.TScrollbar",
            troughcolor=LOG_BG,
            background=PANEL2,
            bordercolor=BG,
            darkcolor=PANEL,
            lightcolor=PANEL,
            arrowcolor=SUB,
            gripcount=0,
            arrowsize=12,
        )
        style.map(
            "V6.Vertical.TScrollbar",
            background=[("active", EDGE), ("pressed", ACC)],
        )

        self.notebook = ttk.Notebook(self, style="V6.TNotebook")
        self.notebook.pack(fill="both", expand=True, padx=10, pady=10)
        self._build_overview_tab()
        self._build_diagnosis_tab()
        self._build_record_tab()
        self._build_data_tab()

    def _new_tab(self, title: str) -> tk.Frame:
        frame = tk.Frame(self.notebook, bg=BG)
        self.notebook.add(frame, text=title)
        return frame

    def _build_overview_tab(self) -> None:
        tab = self._new_tab(" 📊 总览 ")
        cards = tk.Frame(tab, bg=BG)
        cards.pack(fill="x", pady=(0, 8))
        self.metric_labels: Dict[str, tk.Label] = {}
        definitions = [
            ("events", "学习事件"),
            ("mastery", "平均掌握度"),
            ("due", "到期复习"),
            ("weak", "薄弱点"),
            ("knowledge", "知识点"),
            ("accuracy", "作答正确率"),
        ]
        for index, (key, label) in enumerate(definitions):
            cards.columnconfigure(index, weight=1)
            card = tk.Frame(cards, bg=PANEL, highlightbackground=EDGE, highlightthickness=1)
            card.grid(row=0, column=index, sticky="nsew", padx=(0, 6))
            tk.Label(card, text=label, bg=PANEL, fg=SUB, font=(FONT, 8)).pack(
                anchor="w", padx=10, pady=(8, 0)
            )
            value = tk.Label(card, text="—", bg=PANEL, fg=TXT, font=(FONT, 16, "bold"))
            value.pack(anchor="w", padx=10, pady=(0, 8))
            self.metric_labels[key] = value

        body = tk.Frame(tab, bg=BG)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=3)
        body.columnconfigure(1, weight=2)
        body.rowconfigure(0, weight=1)

        left = tk.Frame(body, bg=BG)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 4))
        tk.Label(
            left, text="诊断摘要与行动建议", bg=BG, fg=ACC, font=(FONT, 10, "bold")
        ).pack(anchor="w", pady=(0, 4))
        self.overview_frame = _readonly_text(left, height=28)
        self.overview_frame.pack(fill="both", expand=True)

        right = tk.Frame(body, bg=BG)
        right.grid(row=0, column=1, sticky="nsew", padx=(4, 0))
        tk.Label(
            right, text="到期复习队列", bg=BG, fg=ACC, font=(FONT, 10, "bold")
        ).pack(anchor="w", pady=(0, 4))
        self.review_frame = _readonly_text(right, height=28)
        self.review_frame.pack(fill="both", expand=True)

    def _build_diagnosis_tab(self) -> None:
        tab = self._new_tab(" 🧠 诊断报告 ")
        bar = tk.Frame(tab, bg=BG)
        bar.pack(fill="x", pady=(0, 6))
        self.btn_offline = self._button(bar, "离线诊断（无需网络）", self.run_offline, ACC)
        self.btn_offline.pack(side="left", padx=(0, 6))
        self.btn_ai = self._button(bar, "AI 深度诊断", self.run_ai, "#C2C8FF")
        self.btn_ai.pack(side="left", padx=(0, 10))
        self.btn_export = self._button(bar, "导出报告", self.export_report, WARN)
        self.btn_export.pack(side="right")
        channel_bar = tk.Frame(tab, bg=BG)
        channel_bar.pack(fill="x", pady=(0, 2))
        tk.Label(channel_bar, text="AI 通道", bg=BG, fg=SUB, font=(FONT, 9)).pack(
            side="left", padx=(0, 6)
        )
        self.ai_choice_var = tk.StringVar(value="外部 API（读取 V5 密钥设置）")
        combo = ttk.Combobox(
            channel_bar,
            textvariable=self.ai_choice_var,
            state="readonly",
            width=28,
            values=("外部 API（读取 V5 密钥设置）", "本地 Ollama（读取 V5 模型设置）"),
            font=(FONT, 9),
        )
        combo.pack(side="left")
        combo.bind("<<ComboboxSelected>>", lambda _event: self._update_ai_hint())

        self.ai_hint = tk.Label(
            tab, text="", bg=BG, fg=SUB, font=(FONT, 8), anchor="w", justify="left"
        )
        self.ai_hint.pack(fill="x", pady=(0, 4))
        self.diag_status = tk.Label(
            tab, text="", bg=BG, fg=WARN, font=(FONT, 9), anchor="w"
        )
        self.diag_status.pack(fill="x", pady=(0, 4))
        self.diagnosis_frame = _readonly_text(tab, height=30)
        self.diagnosis_frame.pack(fill="both", expand=True)
        self._update_ai_hint()

    def _build_record_tab(self) -> None:
        tab = self._new_tab(" 📝 学习记录 ")
        body = tk.Frame(tab, bg=BG)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=2)
        body.columnconfigure(1, weight=3)
        body.rowconfigure(0, weight=1)
        body.columnconfigure(0, minsize=430)
        body.columnconfigure(1, minsize=360)

        form = tk.Frame(body, bg=PANEL, highlightbackground=EDGE, highlightthickness=1)
        form.grid(row=0, column=0, sticky="nsew", padx=(0, 5))
        form.columnconfigure(1, weight=1)
        tk.Label(
            form, text="记录一次真实学习", bg=PANEL, fg=ACC, font=(FONT, 12, "bold")
        ).grid(row=0, column=0, columnspan=2, sticky="w", padx=12, pady=(10, 2))
        tk.Label(
            form,
            text="来源固定标记为「用户自述 self_reported」，不会改写 V5 模拟数据。",
            bg=PANEL,
            fg=SUB,
            font=(FONT, 8),
            wraplength=330,
            justify="left",
        ).grid(row=1, column=0, columnspan=2, sticky="w", padx=12, pady=(0, 8))
        row = 2

        def add_entry(label: str, widget: tk.Widget) -> None:
            nonlocal row
            tk.Label(form, text=label, bg=PANEL, fg=SUB, font=(FONT, 9)).grid(
                row=row, column=0, sticky="w", padx=12, pady=4
            )
            widget.grid(row=row, column=1, sticky="ew", padx=(0, 12), pady=4)
            row += 1

        self.rec_subject = ttk.Combobox(
            form,
            values=("物理", "数学", "语文", "英语", "化学", "生物", "历史", "地理", "政治"),
            font=(FONT, 9),
        )
        self.rec_subject.set("物理")
        add_entry("学科", self.rec_subject)
        self.rec_topic = tk.Entry(
            form, bg=INPUT_BG, fg=TXT, insertbackground=TXT, relief="flat", font=(FONT, 9)
        )
        add_entry("知识点", self.rec_topic)
        self.rec_action = tk.Entry(
            form, bg=INPUT_BG, fg=TXT, insertbackground=TXT, relief="flat", font=(FONT, 9)
        )
        self.rec_action.insert(0, "练习")
        add_entry("学习动作", self.rec_action)
        self.rec_outcome = ttk.Combobox(
            form, values=tuple(OUTCOME_LABELS), state="readonly", font=(FONT, 9)
        )
        self.rec_outcome.set("做对")
        add_entry("结果", self.rec_outcome)
        self.rec_minutes = tk.Entry(
            form, bg=INPUT_BG, fg=TXT, insertbackground=TXT, relief="flat", font=(FONT, 9)
        )
        add_entry("用时（分钟，可空）", self.rec_minutes)
        self.rec_error = ttk.Combobox(
            form, values=tuple(ERROR_LABELS), state="readonly", font=(FONT, 9)
        )
        self.rec_error.set("（不指定）")
        add_entry("错误类型（可空）", self.rec_error)
        self.rec_notes = tk.Entry(
            form, bg=INPUT_BG, fg=TXT, insertbackground=TXT, relief="flat", font=(FONT, 9)
        )
        add_entry("备注（可空）", self.rec_notes)
        self.rec_feedback = tk.Label(
            form, text="", bg=PANEL, fg=OK, font=(FONT, 8), wraplength=330, justify="left"
        )
        self.rec_feedback.grid(row=row, column=0, columnspan=2, sticky="w", padx=12, pady=(4, 0))
        row += 1
        self.btn_record = self._button(form, "保存真实学习记录", self.submit_record, ACC)
        self.btn_record.grid(row=row, column=0, columnspan=2, sticky="ew", padx=12, pady=(10, 12))

        right = tk.Frame(body, bg=BG)
        right.grid(row=0, column=1, sticky="nsew", padx=(5, 0))
        tk.Label(
            right, text="最近学习事件", bg=BG, fg=ACC, font=(FONT, 10, "bold")
        ).pack(anchor="w", pady=(0, 4))
        self.records_frame = _readonly_text(right, height=28)
        self.records_frame.pack(fill="both", expand=True)

    def _build_data_tab(self) -> None:
        tab = self._new_tab(" 🗄 数据与导入 ")
        bar = tk.Frame(tab, bg=BG)
        bar.pack(fill="x", pady=(0, 6))
        self._button(bar, "同步 V5 并生成快照", self.sync_now, ACC).pack(
            side="left", padx=(0, 6)
        )
        self._button(bar, "导入 V5 数据仓库", self.import_vault, WARN).pack(
            side="left", padx=(0, 6)
        )
        self._button(bar, "刷新", self.refresh, VIOLET).pack(side="left", padx=(0, 6))
        tk.Button(
            bar,
            text="打开 V6 数据库目录",
            command=self.open_db_folder,
            bg=PANEL2,
            fg=SUB,
            relief="flat",
            font=(FONT, 9),
            cursor="hand2",
            padx=8,
        ).pack(side="right")
        self.data_frame = _readonly_text(tab, height=30)
        self.data_frame.pack(fill="both", expand=True)

    def _button(self, parent: tk.Misc, text: str, command, color: str) -> tk.Button:
        return tk.Button(
            parent,
            text=text,
            command=command,
            bg=PANEL2,
            fg=color,
            activebackground="#26364A",
            activeforeground=color,
            relief="flat",
            font=(FONT, 9, "bold"),
            cursor="hand2",
            padx=10,
            pady=5,
        )

    # ----------------------------------------------------------- actions --
    def _student_record(self):
        return self.store.get_student(self.STUDENT_ID)

    def refresh(self) -> None:
        if not self.winfo_exists():
            return
        student = self._student_record()
        if student is None:
            self.status.configure(text="等待 V5 学生同步…")
            _set_text(
                self.overview_frame.text,
                "尚未发现本地 V5 学生。请先让主界面完成启动，V6 会自动读取 V5 数据仓库。",
            )
            return
        try:
            snapshot = LearningAnalytics(self.store).snapshot(self.STUDENT_ID)
        except Exception as exc:
            self.status.configure(text="读取失败：" + str(exc)[:60], fg=BAD)
            return
        metrics = snapshot["metrics"]
        self.metric_labels["events"].configure(text=str(metrics["events"]))
        self.metric_labels["mastery"].configure(
            text="%.0f%%" % (float(metrics["average_mastery"]) * 100)
        )
        self.metric_labels["due"].configure(
            text=str(metrics["due_reviews"]),
            fg=WARN if metrics["due_reviews"] else OK,
        )
        self.metric_labels["weak"].configure(
            text=str(metrics["weak_points"]),
            fg=BAD if metrics["weak_points"] else OK,
        )
        self.metric_labels["knowledge"].configure(text=str(metrics["knowledge_points"]))
        self.metric_labels["accuracy"].configure(
            text="%.0f%%" % (float(metrics["accuracy"]) * 100)
        )

        self._overview_text_data = snapshot
        lines = [
            "学生：" + student.display_name + "（" + student.student_id + "）",
            "数据边界：" + snapshot["data_quality"]["note"],
            "",
            "【下一步建议】",
        ]
        for index, item in enumerate(snapshot["recommendations"], start=1):
            lines.append("%d. %s：%s" % (index, item["action"], item["target"]))
            lines.append("   " + item["reason"])
        lines.extend(["", "【薄弱知识点】"])
        if snapshot["weak_points"]:
            for item in snapshot["weak_points"][:6]:
                lines.append(
                    "· %s  掌握 %.0f%% · 作答 %d 次 · 来源 %s"
                    % (
                        item["name"],
                        item["mastery_pct"],
                        item["attempts"],
                        item["data_origin"],
                    )
                )
        else:
            lines.append("· 暂无")
        lines.extend(["", "【高频错因】"])
        if snapshot["error_patterns"]:
            for item in snapshot["error_patterns"][:5]:
                lines.append(
                    "· %s ×%d → %s" % (item["label"], item["count"], item["correction"])
                )
        else:
            lines.append("· 暂无")
        lines.extend(["", "【已有优势】"])
        strong = [item for item in snapshot["strengths"] if item["mastery"] >= 0.5]
        if strong:
            for item in strong[:4]:
                lines.append("· %s  掌握 %.0f%%" % (item["name"], item["mastery_pct"]))
        else:
            lines.append("· 尚未形成高掌握度优势")
        lines.extend(["", "【最近事件】"])
        for event in snapshot["recent_events"][-6:]:
            lines.append(
                "· %s [%s] %s / %s"
                % (
                    event["timestamp"][:16].replace("T", " "),
                    event["data_origin"],
                    event["subject"],
                    event["action"],
                )
            )
        _set_text(self.overview_frame.text, "\n".join(lines))

        review_lines = [
            "共 %d 项到期复习%s"
            % (
                int(metrics["due_reviews"]),
                "" if not snapshot["due_reviews"] else "，按掌握度从低到高：",
            ),
            "",
        ]
        if snapshot["due_reviews"]:
            for index, item in enumerate(snapshot["due_reviews"], start=1):
                review_lines.append("%d. %s" % (index, item["name"]))
                review_lines.append(
                    "   掌握 %.0f%% · 超期 %d 天 · 来源 %s"
                    % (item["mastery_pct"], item["overdue_days"], item["data_origin"])
                )
        else:
            review_lines.append("暂无到期复习。")
        review_lines.extend(
            [
                "",
                "说明：复习间隔为可解释启发式（1/2/4/7/15/30/60 天），"
                "不是经过验证的学习效果模型。",
            ]
        )
        _set_text(self.review_frame.text, "\n".join(review_lines))

        record_lines = []
        for event in reversed(snapshot["recent_events"]):
            record_lines.append(
                "%s | %s | %s | 来源 %s"
                % (
                    event["timestamp"][:19].replace("T", " "),
                    event["subject"],
                    event["action"],
                    event["data_origin"],
                )
            )
        _set_text(self.records_frame.text, "\n".join(record_lines) or "尚无学习事件。")
        self._update_ai_hint()
        self._refresh_data_text(snapshot)
        self._load_latest_report_once()
        sync_mark = "已同步" if self.app._v6_ready else "首次同步中"
        self.status.configure(
            text="%s · %s" % (sync_mark, student.display_name),
            fg=OK if self.app._v6_ready else WARN,
        )

    def _refresh_data_text(self, snapshot: Dict[str, Any]) -> None:
        summary = self.store.summary()
        lines = [
            "数据库：" + str(self.store.db_path),
            "V5 数据仓库：" + str(self.app.vault.root),
            "Schema：" + str(summary["schema"]["schema_version"])
            + "（表 %d 张）" % summary["schema"]["total_tables"],
            "学生：" + snapshot["student"]["display_name"] + "（" + self.STUDENT_ID + "）",
            "",
            "【数量】",
        ]
        for table in (
            "learning_events",
            "assessments",
            "knowledge_states",
            "state_snapshots",
            "analysis_reports",
            "import_ledger",
        ):
            lines.append("· %s：%d" % (table, summary.get(table, 0)))
        lines.extend(["", "【事件来源】"])
        for origin, count in snapshot["origin_counts"].items():
            lines.append(
                "· %s（%s）：%d" % (snapshot["origin_labels"][origin], origin, count)
            )
        lines.extend(["", "【导入账本】"])
        imports = self.store.list_imports(self.STUDENT_ID, limit=8)
        if imports:
            for item in imports:
                counts = item["report"].get("counts", item["report"])
                lines.append(
                    "· %s ← %s  %s"
                    % (
                        item["source_kind"],
                        Path(item["source_path"]).name,
                        str(counts)[:180],
                    )
                )
        else:
            lines.append("· 暂无导入记录")
        lines.extend(
            [
                "",
                "说明：V5 数据仓库原文件不会被修改；旧 episodes 一律以 simulated 导入，"
                "skill_states 只写入派生投影。",
            ]
        )
        _set_text(self.data_frame.text, "\n".join(lines))

    def _load_latest_report_once(self) -> None:
        if self._loaded_latest_report:
            return
        self._loaded_latest_report = True
        try:
            reports = self.store.list_analysis_reports(self.STUDENT_ID, limit=1)
        except Exception:
            reports = []
        if reports:
            item = reports[0]
            self._last_markdown = item["markdown"]
            self._last_structured = item["structured"]
            self._last_report_meta = item
            _set_markdown(self.diagnosis_frame.text, item["markdown"])
            self.diag_status.configure(
                text="已载入上次报告：%s · %s" % (item["kind"], item["created_at"]),
                fg=SUB,
            )
        else:
            _set_text(
                self.diagnosis_frame.text,
                "还没有诊断报告。\n\n"
                "· 点击「离线诊断」：无需网络，基于规则生成报告并写入 V6 数据库。\n"
                "· 点击「AI 深度诊断」：仅把脱敏后的证据快照发送到 V5 中配置的模型；"
                "需要先在 V5「API密钥 / 模型设置」中配置模型。\n"
                "· 所有报告都标记为 inferred，不能自动升级为真实测评证据。",
            )

    def _update_ai_hint(self) -> None:
        if not hasattr(self, "ai_hint"):
            return
        choice = self.ai_choice_var.get()
        if "本地" in choice:
            try:
                base = self.app.local.base_var.get().strip()
                model = self.app.local.model_var.get().strip()
            except Exception:
                base, model = "", ""
            label = "本地 Ollama"
        else:
            try:
                base = self.app.remote.url_var.get().strip()
                model = self.app.remote.m_var.get().strip()
            except Exception:
                base, model = "", ""
            label = "外部 API"
        if base and model:
            self.ai_hint.configure(
                text="%s：%s / %s（密钥不进入提示词与 V6 数据库）" % (label, base, model)
            )
        else:
            self.ai_hint.configure(text=label + "：尚未在 V5 中配置地址或模型")

    def _mentor_config(self) -> MentorConfig:
        choice = self.ai_choice_var.get()
        if "本地" in choice:
            base = self.app.local.base_var.get().strip() or "http://127.0.0.1:11434"
            model = self.app.local.model_var.get().strip()
            if not model:
                raise MentorUnavailable("本地 Ollama 模型名未配置")
            return MentorConfig(
                provider="ollama",
                base_url=base,
                model=model,
                timeout_seconds=180,
                source="v5-ui.local",
            )
        base = self.app.remote.url_var.get().strip()
        model = self.app.remote.m_var.get().strip()
        key = self.app.remote.key_var.get().strip()
        if not base or not model:
            raise MentorUnavailable("外部 API 地址或模型名未配置（V5 设置）")
        return MentorConfig(
            provider="remote",
            base_url=base,
            model=model,
            api_key=key,
            timeout_seconds=180,
            source="v5-ui.remote",
        )

    def run_offline(self) -> None:
        if self._busy:
            return
        if self._student_record() is None:
            messagebox.showinfo("V6", "尚未同步本地学生。", parent=self)
            return
        try:
            self.diag_status.configure(text="正在生成离线诊断…", fg=WARN)
            result = MentorService(self.store).offline_diagnose(self.STUDENT_ID)
        except Exception as exc:
            messagebox.showerror("离线诊断失败", str(exc), parent=self)
            return
        self._show_result(result)
        self.refresh()

    def run_ai(self) -> None:
        if self._busy:
            return
        if self._student_record() is None:
            messagebox.showinfo("V6", "尚未同步本地学生。", parent=self)
            return
        try:
            config = self._mentor_config()
            config.validate()
        except Exception as exc:
            if messagebox.askyesno(
                "AI 未配置或配置不完整",
                str(exc) + "\n\n是否改用离线规则诊断？",
                parent=self,
            ):
                self.run_offline()
            return
        self._busy = True
        self.btn_ai.configure(state="disabled", text="AI 分析中…")
        self.diag_status.configure(
            text="正在调用 %s / %s（仅发送证据快照）…" % (config.provider, config.model),
            fg=WARN,
        )

        def work() -> None:
            result = None
            error = None
            try:
                result = MentorService(self.store).diagnose(self.STUDENT_ID, config)
            except Exception as exc:
                error = exc
            self.app.push_ui(lambda: self._ai_done(result, error))

        threading.Thread(target=work, daemon=True).start()

    def _ai_done(
        self, result: Optional[DiagnosisResult], error: Optional[BaseException]
    ) -> None:
        self._busy = False
        try:
            self.btn_ai.configure(state="normal", text="AI 深度诊断")
        except Exception:
            pass
        if error is not None:
            self.diag_status.configure(text="AI 诊断失败：" + str(error)[:120], fg=BAD)
            if messagebox.askyesno(
                "AI 诊断失败",
                str(error)[:600] + "\n\n是否改用离线规则诊断？",
                parent=self,
            ):
                self.run_offline()
            return
        if result is not None:
            self._show_result(result)
            self.refresh()

    def _show_result(self, result: DiagnosisResult) -> None:
        self._last_markdown = result.markdown
        self._last_structured = result.report.to_structured()
        self._last_report_meta = {
            "report_id": result.report_id,
            "kind": result.report.kind,
            "model_version": result.report.model_version,
            "data_origin": result.report.data_origin,
            "evidence_hash": result.evidence_hash,
            "created_at": result.report.generated_at,
        }
        _set_markdown(self.diagnosis_frame.text, result.markdown)
        self.diag_status.configure(
            text="诊断完成并写入 V6：%s · 报告 %s"
            % (result.report.kind, result.report_id or "未持久化"),
            fg=OK,
        )
        if hasattr(self.app, "toast"):
            self.app.toast("🧠 V6 诊断完成", "已保存报告并区分数据来源；可导出 Markdown。", OK, 4)

    def export_report(self) -> None:
        if not self._last_markdown:
            if messagebox.askyesno(
                "暂无报告", "还没有诊断报告，先生成一次离线诊断？", parent=self
            ):
                self.run_offline()
            return
        student = self._student_record()
        name = re.sub(r'[\\/:*?"<>|]+', "_", student.display_name if student else "student")
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        default_dir = Path(self.store.db_path).parent / "reports"
        default_dir.mkdir(parents=True, exist_ok=True)
        path = filedialog.asksaveasfilename(
            parent=self,
            title="导出 V6 诊断报告",
            initialdir=str(default_dir),
            initialfile="%s_V6诊断_%s.md" % (name, stamp),
            defaultextension=".md",
            filetypes=[("Markdown", "*.md"), ("全部文件", "*.*")],
        )
        if not path:
            return
        target = Path(path)
        target.write_text(self._last_markdown, encoding="utf-8")
        companion = target.with_suffix(".json")
        companion.write_text(
            json.dumps(
                {
                    "meta": self._last_report_meta,
                    "structured": self._last_structured,
                    "markdown": self._last_markdown,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        self.diag_status.configure(text="已导出：" + str(target), fg=OK)
        if hasattr(self.app, "toast"):
            self.app.toast("📄 报告已导出", str(target), OK, 5)

    def submit_record(self) -> None:
        subject = self.rec_subject.get().strip()
        topic = self.rec_topic.get().strip()
        if not subject or not topic:
            self.rec_feedback.configure(text="请填写学科与知识点。", fg=BAD)
            return
        minutes_text = self.rec_minutes.get().strip()
        minutes: Optional[float] = None
        if minutes_text:
            try:
                minutes = float(minutes_text)
            except ValueError:
                self.rec_feedback.configure(text="用时必须是数字。", fg=BAD)
                return
        try:
            self.btn_record.configure(state="disabled")
            result = LearningService(self.store).record_manual_session(
                student_id=self.STUDENT_ID,
                subject=subject,
                topic=topic,
                outcome=OUTCOME_LABELS[self.rec_outcome.get()],
                action=self.rec_action.get().strip() or "练习",
                data_origin="self_reported",
                minutes=minutes,
                notes=self.rec_notes.get().strip(),
                error_type=ERROR_LABELS.get(self.rec_error.get(), ""),
            )
        except Exception as exc:
            messagebox.showerror("记录保存失败", str(exc), parent=self)
            return
        finally:
            try:
                self.btn_record.configure(state="normal")
            except Exception:
                pass
        state = result.get("knowledge_state") or {}
        self.rec_feedback.configure(
            text="已记录为 self_reported；当前掌握度 %.0f%%"
            % (float(state.get("mastery", 0.0)) * 100),
            fg=OK,
        )
        self.rec_topic.delete(0, "end")
        self.rec_notes.delete(0, "end")
        self.refresh()

    def sync_now(self) -> None:
        try:
            stats = self.bridge.sync_engine(self.app.engine, take_snapshot=True)
        except Exception as exc:
            messagebox.showerror("V6 同步失败", str(exc), parent=self)
            return
        self.status.configure(
            text="已同步：事件 +%d / 评估 +%d / 技能 %d"
            % (
                stats.get("new_events", 0),
                stats.get("new_assessments", 0),
                stats.get("updated_skills", 0),
            ),
            fg=OK,
        )
        self.refresh()

    def import_vault(self) -> None:
        if hasattr(self.app, "import_v5_vault"):
            self.app.import_v5_vault()
            self.after(1500, self.refresh)

    def open_db_folder(self) -> None:
        try:
            os.startfile(str(Path(self.store.db_path).parent))
        except Exception as exc:
            messagebox.showerror("打开失败", str(exc), parent=self)

    # ------------------------------------------------------------ timing --
    def _schedule_refresh(self) -> None:
        try:
            self._refresh_job = self.after(4000, self._auto_refresh)
        except Exception:
            self._refresh_job = None

    def _auto_refresh(self) -> None:
        try:
            if self.winfo_exists() and self.winfo_viewable() and not self._busy:
                self.refresh()
        except Exception:
            pass
        self._schedule_refresh()

    def _on_close(self) -> None:
        try:
            self.withdraw()
        except Exception:
            pass
