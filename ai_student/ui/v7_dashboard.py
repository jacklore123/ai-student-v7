"""Typlore V7 dashboard.

The dashboard is a modern shell over the same evidence-backed services.
The mature V5 learning engine remains available in a classic workbench
window; V7 does not silently delete or replace it.
"""

from __future__ import annotations

import json
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any, Dict, List, Optional

import ai_student_legacy as legacy
from ai_student.experiments.uniform_acceleration import (
    UniformAccelerationExperiment,
)
from ai_student.importers.content_input import ContentIngestor
from ai_student.importers.multimodal import MultimodalDatasetImporter
from ai_student.intelligence.mentor import (
    MentorConfig,
    MentorService,
    MentorUnavailable,
)
from ai_student.services.trajectory import TrajectoryService
from ai_student.storage.database import TyploreStore


BG = "#080B12"
SIDE = "#0D121C"
CARD = "#111826"
CARD2 = "#151E30"
EDGE = "#253044"
TXT = "#EDF1F7"
SUB = "#8F9AB0"
ACC = "#7C93FF"
ACC2 = "#43D6B9"
WARN = "#E2B567"
BAD = "#E5868A"
FONT = "Microsoft YaHei UI"


class V7Dashboard:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.store = TyploreStore()
        self.content = ContentIngestor()
        self.multimodal = MultimodalDatasetImporter(self.store)
        self.trajectory = TrajectoryService(self.store)
        self.student_id = "student-local"
        self._classic_window = None
        self._build()
        self.refresh()

    def _build(self) -> None:
        self.root.title("Typlore · AI 学生 V7")
        self.root.geometry("1440x900")
        self.root.minsize(1180, 760)
        self.root.configure(bg=BG)
        self.root.protocol("WM_DELETE_WINDOW", self.close)

        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("V7.Treeview", background=CARD, fieldbackground=CARD,
                        foreground=TXT, borderwidth=0, rowheight=26)
        style.configure("V7.Treeview.Heading", background=CARD2, foreground=TXT,
                        relief="flat", font=(FONT, 9, "bold"))

        shell = tk.Frame(self.root, bg=BG)
        shell.pack(fill="both", expand=True)

        sidebar = tk.Frame(shell, bg=SIDE, width=210)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)
        tk.Label(
            sidebar,
            text="TYPLORE",
            bg=SIDE,
            fg=ACC,
            font=(FONT, 17, "bold"),
        ).pack(anchor="w", padx=22, pady=(24, 2))
        tk.Label(
            sidebar,
            text="AI 学生 · 成长操作系统",
            bg=SIDE,
            fg=SUB,
            font=(FONT, 9),
        ).pack(anchor="w", padx=22, pady=(0, 24))

        self.nav_buttons: Dict[str, tk.Button] = {}
        for key, label in (
            ("overview", "总览"),
            ("content", "统一内容输入"),
            ("experiment", "仿真实验"),
            ("api", "模型接口"),
            ("trajectory", "成长轨迹"),
        ):
            btn = tk.Button(
                sidebar,
                text=label,
                command=lambda k=key: self.show(k),
                bg=SIDE,
                fg=TXT,
                activebackground=ACC,
                activeforeground="#07111D",
                relief="flat",
                anchor="w",
                padx=22,
                pady=13,
                font=(FONT, 10),
                cursor="hand2",
                bd=0,
            )
            btn.pack(fill="x")
            self.nav_buttons[key] = btn
        tk.Button(
            sidebar,
            text="打开经典 V5 工作台",
            command=self.open_classic,
            bg="#1B2638",
            fg=TXT,
            activebackground=ACC,
            activeforeground="#07111D",
            relief="flat",
            padx=18,
            pady=12,
            font=(FONT, 9, "bold"),
            cursor="hand2",
            bd=0,
        ).pack(side="bottom", fill="x", padx=10, pady=14)

        body = tk.Frame(shell, bg=BG)
        body.pack(side="left", fill="both", expand=True)
        self.header = tk.Frame(body, bg=BG)
        self.header.pack(fill="x", padx=26, pady=(22, 12))
        tk.Label(
            self.header,
            text="从一个空白学生开始，长出可追踪的学习生命",
            bg=BG,
            fg=TXT,
            font=(FONT, 19, "bold"),
        ).pack(anchor="w")
        self.subtitle = tk.Label(
            self.header,
            text="",
            bg=BG,
            fg=SUB,
            font=(FONT, 9),
        )
        self.subtitle.pack(anchor="w", pady=(4, 0))

        self.pages = tk.Frame(body, bg=BG)
        self.pages.pack(fill="both", expand=True, padx=26, pady=(0, 18))
        self.page_frames: Dict[str, tk.Frame] = {}
        for key in self.nav_buttons:
            frame = tk.Frame(self.pages, bg=BG)
            self.page_frames[key] = frame
        self._build_overview(self.page_frames["overview"])
        self._build_content(self.page_frames["content"])
        self._build_experiment(self.page_frames["experiment"])
        self._build_api(self.page_frames["api"])
        self._build_trajectory(self.page_frames["trajectory"])
        self.status = tk.Label(
            body,
            text="就绪",
            bg=BG,
            fg=SUB,
            font=(FONT, 8),
        )
        self.status.pack(anchor="w", padx=28, pady=(0, 10))
        self.show("overview")

    def show(self, key: str) -> None:
        for name, frame in self.page_frames.items():
            frame.pack_forget()
            self.nav_buttons[name].configure(
                bg=SIDE,
                fg=TXT if name != key else "#07111D",
            )
        self.page_frames[key].pack(fill="both", expand=True)
        if key != "overview":
            self.nav_buttons[key].configure(bg=ACC, fg="#07111D")
        self.refresh()

    def _card(self, parent, label):
        card = tk.Frame(parent, bg=CARD, highlightbackground=EDGE, highlightthickness=1)
        tk.Label(card, text=label, bg=CARD, fg=SUB, font=(FONT, 9)).pack(
            anchor="w", padx=14, pady=(12, 0)
        )
        value = tk.Label(
            card, text="0", bg=CARD, fg=TXT, font=(FONT, 24, "bold")
        )
        value.pack(anchor="w", padx=14, pady=(4, 12))
        return card, value

    def _build_overview(self, page: tk.Frame) -> None:
        row = tk.Frame(page, bg=BG)
        row.pack(fill="x")
        cards = []
        for label in ("学生", "学习事件", "评估", "知识状态", "状态转移", "快照"):
            card, value = self._card(row, label)
            card.pack(side="left", fill="both", expand=True, padx=(0, 10))
            cards.append(value)
        self.cards = cards
        self.origin_label = tk.Label(page, text="", bg=BG, fg=SUB, font=(FONT, 9))
        self.origin_label.pack(anchor="w", pady=(10, 6))
        self.canvas = tk.Canvas(page, bg=CARD, height=240, highlightthickness=1,
                                highlightbackground=EDGE)
        self.canvas.pack(fill="x")
        actions = tk.Frame(page, bg=BG)
        actions.pack(fill="x", pady=(12, 0))
        for text, command in (
            ("创建空白学生", self.create_blank_student),
            ("刷新数据", self.refresh),
            ("生成离线诊断", self.generate_report),
        ):
            tk.Button(
                actions, text=text, command=command, bg=ACC, fg="#07111D",
                activebackground=ACC2, relief="flat", padx=16, pady=10,
                font=(FONT, 9, "bold"), cursor="hand2",
            ).pack(side="left", padx=(0, 8))

    def _build_content(self, page: tk.Frame) -> None:
        tk.Label(page, text="统一内容输入", bg=BG, fg=TXT, font=(FONT, 15, "bold")).pack(
            anchor="w"
        )
        tk.Label(
            page,
            text="支持 TXT、MD、JSON、JSONL、CSV、DOCX、PPTX、PDF；视频/音频/图像会登记模态并等待解析器。",
            bg=BG, fg=SUB, font=(FONT, 9), justify="left",
        ).pack(anchor="w", pady=(4, 12))
        for text, command in (
            ("选择教材/课件并解析", self.inspect_content),
            ("导入多模态仿真学生数据集", self.import_dataset),
        ):
            tk.Button(
                page, text=text, command=command, bg=ACC, fg="#07111D",
                activebackground=ACC2, relief="flat", padx=16, pady=10,
                font=(FONT, 9, "bold"), cursor="hand2",
            ).pack(anchor="w", pady=4)
        self.content_output = tk.Text(page, bg=CARD, fg=TXT, insertbackground=TXT,
                                      relief="flat", font=(FONT, 9), wrap="word")
        self.content_output.pack(fill="both", expand=True, pady=(12, 0))
        self.content_output.configure(state="disabled")

    def _build_experiment(self, page: tk.Frame) -> None:
        tk.Label(page, text="仿真学生实验", bg=BG, fg=TXT, font=(FONT, 15, "bold")).pack(
            anchor="w"
        )
        tk.Label(
            page,
            text="三个不同初始状态的学生，同一学习目标和固定路线，只证明模拟环境内的轨迹差异。",
            bg=BG, fg=SUB, font=(FONT, 9), justify="left",
        ).pack(anchor="w", pady=(4, 12))
        tk.Button(
            page, text="运行匀变速直线运动实验", command=self.run_experiment,
            bg=ACC, fg="#07111D", activebackground=ACC2, relief="flat",
            padx=16, pady=10, font=(FONT, 9, "bold"), cursor="hand2",
        ).pack(anchor="w")
        self.experiment_output = tk.Text(page, bg=CARD, fg=TXT, insertbackground=TXT,
                                         relief="flat", font=(FONT, 9), wrap="word")
        self.experiment_output.pack(fill="both", expand=True, pady=(12, 0))
        self.experiment_output.configure(state="disabled")

    def _build_api(self, page: tk.Frame) -> None:
        tk.Label(page, text="大模型接口", bg=BG, fg=TXT, font=(FONT, 15, "bold")).pack(
            anchor="w"
        )
        tk.Label(
            page,
            text="兼容 OpenAI 接口和 Ollama。模型结论只作为 inferred 证据保存，不冒充真实观察。",
            bg=BG, fg=SUB, font=(FONT, 9), justify="left",
        ).pack(anchor="w", pady=(4, 12))
        fields = tk.Frame(page, bg=BG)
        fields.pack(fill="x")
        self.api_vars = {
            "provider": tk.StringVar(value="remote"),
            "base_url": tk.StringVar(),
            "model": tk.StringVar(),
            "api_key": tk.StringVar(),
        }
        for row, (key, label, width) in enumerate(
            (("provider", "Provider", 12), ("base_url", "Base URL", 48),
             ("model", "Model", 24), ("api_key", "API Key", 40))
        ):
            tk.Label(fields, text=label, bg=BG, fg=SUB, font=(FONT, 9)).grid(
                row=row, column=0, sticky="w", padx=(0, 8), pady=4
            )
            tk.Entry(
                fields, textvariable=self.api_vars[key], width=width, bg=CARD,
                fg=TXT, insertbackground=TXT, relief="flat", font=(FONT, 9),
                show="*" if key == "api_key" else "",
            ).grid(row=row, column=1, sticky="ew", pady=4)
        fields.grid_columnconfigure(1, weight=1)
        for text, command in (("保存配置", self.save_api), ("离线诊断", self.generate_report),
                              ("调用模型诊断", self.run_ai_diagnosis)):
            tk.Button(
                page, text=text, command=command, bg=ACC, fg="#07111D",
                activebackground=ACC2, relief="flat", padx=16, pady=10,
                font=(FONT, 9, "bold"), cursor="hand2",
            ).pack(anchor="w", pady=4)

    def _build_trajectory(self, page: tk.Frame) -> None:
        tk.Label(page, text="成长轨迹", bg=BG, fg=TXT, font=(FONT, 15, "bold")).pack(
            anchor="w"
        )
        self.trajectory_tree = ttk.Treeview(
            page, columns=("time", "type", "subject", "origin"), show="headings",
            style="V7.Treeview",
        )
        for col, text in (("time", "时间"), ("type", "类型"), ("subject", "学科"),
                          ("origin", "来源")):
            self.trajectory_tree.heading(col, text=text)
            self.trajectory_tree.column(col, width=170, anchor="w")
        self.trajectory_tree.pack(fill="both", expand=True)

    def set_status(self, text: str) -> None:
        self.status.configure(text=text)

    def _summary(self) -> Dict[str, Any]:
        return self.store.summary()

    def refresh(self) -> None:
        try:
            summary = self._summary()
            for value, key in zip(
                self.cards,
                ("students", "learning_events", "assessments", "knowledge_states",
                 "state_transitions", "state_snapshots"),
            ):
                value.configure(text=str(summary.get(key, 0)))
            origins = self.store.get_event_origin_counts(self.student_id)
            self.origin_label.configure(
                text="数据来源："
                + "　".join(
                    "%s %d" % (label, origins.get(key, 0))
                    for key, label in (
                        ("real", "真实"),
                        ("self_reported", "自述"),
                        ("simulated", "模拟"),
                        ("inferred", "推断"),
                    )
                )
            )
            self.draw_mastery()
            self.set_status("数据库：" + str(self.store.db_path))
            self._refresh_trajectory()
        except Exception as exc:
            self.set_status("刷新失败：" + str(exc))

    def draw_mastery(self) -> None:
        self.canvas.delete("all")
        states = self.store.get_knowledge_states(self.student_id)
        if not states:
            self.canvas.create_text(
                700, 120, text="暂无知识状态。先创建空白学生并导入学习证据。",
                fill=SUB, font=(FONT, 10),
            )
            return
        width = max(800, self.canvas.winfo_width())
        height = max(200, self.canvas.winfo_height())
        left, right, top, bottom = 90, width - 40, 30, height - 50
        if len(states) > 8:
            states = sorted(states, key=lambda item: item.mastery, reverse=True)[:8]
        gap = (right - left) / max(1, len(states))
        for index, state in enumerate(states):
            x = left + index * gap + gap / 2
            value = max(0.0, min(1.0, float(state.mastery)))
            bar_height = value * (bottom - top)
            self.canvas.create_rectangle(
                x - 34, bottom - bar_height, x + 34, bottom,
                fill=ACC if value >= 0.6 else WARN if value >= 0.35 else BAD,
                outline="",
            )
            self.canvas.create_text(
                x, bottom + 18, text=state.name[:8], fill=TXT, font=(FONT, 8)
            )
            self.canvas.create_text(
                x, bottom - bar_height - 14,
                text="%d%%" % int(value * 100), fill=SUB, font=(FONT, 8)
            )

    def _refresh_trajectory(self) -> None:
        for item in self.trajectory_tree.get_children():
            self.trajectory_tree.delete(item)
        for event in self.store.query_events(self.student_id, limit=200):
            self.trajectory_tree.insert(
                "",
                "end",
                values=(
                    event.timestamp,
                    event.event_type,
                    event.subject,
                    event.data_origin,
                ),
            )

    def create_blank_student(self) -> None:
        self.store.create_student(
            "student-local",
            "空白学生",
            metadata={
                "age": 6.0,
                "current_goal": "从空白学生开始学习",
                "data_origin": "simulated",
            },
        )
        self.refresh()
        self.set_status("空白学生已创建：student-local")

    def inspect_content(self) -> None:
        paths = filedialog.askopenfilenames(
            title="选择教材、课件或视频",
            filetypes=[
                ("统一内容", "*.txt *.md *.json *.jsonl *.csv *.docx *.pptx *.pdf"),
                ("多模态", "*.mp4 *.mov *.mkv *.mp3 *.wav *.png *.jpg"),
                ("所有文件", "*.*"),
            ],
        )
        if not paths:
            return
        documents = self.content.inspect_many([Path(path) for path in paths])
        lines = ["解析结果", "=" * 48]
        for doc in documents:
            lines.append(
                "%s | %s | %d字符 | 模态=%s"
                % (
                    Path(doc.source_path).name,
                    doc.kind,
                    len(doc.text),
                    ",".join(doc.pending_modalities) or "text",
                )
            )
            for warning in doc.warnings:
                lines.append("  ⚠ " + warning)
        self._set_text(self.content_output, "\n".join(lines))
        self.set_status("已解析 %d 个输入" % len(documents))

    def import_dataset(self) -> None:
        path = filedialog.askopenfilename(
            title="选择仿真学生数据集",
            filetypes=[("数据集", "*.jsonl *.csv *.tsv"), ("所有文件", "*.*")],
        )
        if not path:
            return
        report = self.multimodal.import_dataset(Path(path))
        self._set_text(
            self.content_output, json.dumps(report, ensure_ascii=False, indent=2)
        )
        self.refresh()

    def run_experiment(self) -> None:
        self.set_status("正在运行三学生实验…")
        threading.Thread(target=self._run_experiment_worker, daemon=True).start()

    def _run_experiment_worker(self) -> None:
        try:
            report = UniformAccelerationExperiment(self.store).run()
            self.root.after(
                0,
                lambda: self._set_text(
                    self.experiment_output,
                    json.dumps(report, ensure_ascii=False, indent=2),
                ),
            )
            self.root.after(0, self.refresh)
        except Exception as exc:
            self.root.after(
                0,
                lambda: self._set_text(self.experiment_output, str(exc)),
            )

    def save_api(self) -> None:
        self.store.set_setting(
            "llm_provider",
            {key: var.get() for key, var in self.api_vars.items()},
        )
        self.set_status("模型接口配置已保存")

    def _mentor_config(self) -> MentorConfig:
        values = {key: var.get() for key, var in self.api_vars.items()}
        return MentorConfig(
            provider=values["provider"],
            base_url=values["base_url"],
            model=values["model"],
            api_key=values["api_key"],
        )

    def generate_report(self) -> None:
        try:
            result = MentorService(self.store).offline_diagnose(self.student_id)
            messagebox.showinfo(
                "Typlore 学情诊断",
                result.markdown,
                parent=self.root,
            )
        except Exception as exc:
            messagebox.showerror("诊断失败", str(exc), parent=self.root)

    def run_ai_diagnosis(self) -> None:
        try:
            config = self._mentor_config()
            result = MentorService(self.store).diagnose(self.student_id, config)
            messagebox.showinfo(
                "Typlore AI 诊断",
                result.markdown,
                parent=self.root,
            )
        except MentorUnavailable as exc:
            messagebox.showwarning(
                "模型不可用", str(exc) + "\n已回退到离线规则诊断。", parent=self.root
            )
            self.generate_report()
        except Exception as exc:
            messagebox.showerror("AI 诊断失败", str(exc), parent=self.root)

    def open_classic(self) -> None:
        if self._classic_window is not None and self._classic_window.winfo_exists():
            self._classic_window.deiconify()
            self._classic_window.lift()
            return
        top = tk.Toplevel(self.root)
        top.title("Typlore V5 经典学习工作台")
        top.geometry("1600x980")
        top.minsize(1240, 820)
        top.configure(bg=legacy.BG)
        try:
            legacy.App(top)
        except Exception as exc:
            messagebox.showerror("经典工作台打开失败", str(exc), parent=self.root)
            top.destroy()
            return
        self._classic_window = top

    @staticmethod
    def _set_text(widget: tk.Text, value: str) -> None:
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", value)
        widget.configure(state="disabled")

    def close(self) -> None:
        try:
            self.store.close()
        finally:
            self.root.destroy()


def run_v7(argv: Optional[List[str]] = None) -> int:
    if argv and argv[0] == "--data":
        from ai_student.cli import main as data_main

        return data_main(argv[1:])
    root = tk.Tk()
    V7Dashboard(root)
    root.mainloop()
    return 0
