"""V6 desktop shell: V5 GUI plus the new Typlore intelligence workbench."""

from __future__ import annotations

import json
import os
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Any, Dict, Optional

import ai_student_legacy as legacy
from ai_student.importers.legacy_vault import V5VaultImporter
from ai_student.integration.legacy_bridge import LegacyV6Bridge
from ai_student.storage.database import TyploreStore
from ai_student.ui.workbench import V6Workbench


class TyploreV6App(legacy.App):
    """Extend the mature V5 window without changing its learning engine.

    The V6 bridge is additive: database failures only produce an in-app
    warning and never block the V5 desktop interface.
    """

    def __init__(self, root: tk.Misc) -> None:
        super().__init__(root)
        self._v6_store: Optional[TyploreStore] = None
        self._v6_bridge: Optional[LegacyV6Bridge] = None
        self._v6_workbench: Optional[V6Workbench] = None
        self._v6_ready = False
        self._v6_initial_sync_job = None
        self._v6_periodic_job = None
        self._v6_last_sync: Dict[str, Any] = {}
        self._v6_last_error: Optional[str] = None
        self._v6_import_report: Optional[Dict[str, Any]] = None
        self._v6_original_save = None
        self._v6_init_thread: Optional[threading.Thread] = None
        try:
            self._v6_store = TyploreStore()
            self._v6_bridge = LegacyV6Bridge(
                self._v6_store,
                student_id="student-local",
                display_name=self.engine.student_name,
            )
            self._v6_hook_vault()
            self._v6_install_ui()
            self._v6_initial_sync_job = self.root.after(2600, self._v6_start_initial_sync)
            self._v6_periodic_job = self.root.after(4500, self._v6_periodic_tick)
            if "--v6-smoke" in sys.argv:
                self._v6_smoke_attempts = 0
                try:
                    self.root.withdraw()
                except Exception:
                    pass
                self.root.after(6500, self._v6_smoke_run)
        except Exception as exc:  # keep V5 usable even if V6 storage fails
            self._v6_last_error = "V6 init failed: " + str(exc)
            self._v6_store = None
            self._v6_bridge = None
            try:
                self.think(
                    "TIP",
                    "⚠ V6 智能层初始化失败，但 V5 原有功能仍可正常使用："
                    + str(exc)[:160],
                )
            except Exception:
                pass

    # -------------------------------------------------------------- setup --
    def _v6_install_ui(self) -> None:
        menu = tk.Menu(self.menu, tearoff=0, font=(legacy.FONT, 9))
        menu.add_command(label="🧠 V6 智能驾驶舱", command=self.open_v6_workbench)
        menu.add_command(label="🔄 立即同步 V5 并生成快照", command=self.v6_sync_now)
        menu.add_command(label="📥 导入 V5 数据仓库到 V6…", command=self.import_v5_vault)
        menu.add_command(label="📄 生成 V6 离线诊断报告", command=self.v6_offline_report)
        menu.add_separator()
        menu.add_command(label="ℹ V6 数据底座状态", command=self.show_v6_status)
        self.menu.add_cascade(label="V6 智能", menu=menu)
        self.v6_menu = menu
        # Also surface the same entry in the existing 「数据」 menu, which is
        # where V5 users already look for trajectory/import tools.
        try:
            for index in range(self.menu.index("end") + 1):
                if self.menu.entrycget(index, "label") == "数据":
                    data_menu = self.menu.nametowidget(
                        self.menu.entrycget(index, "menu")
                    )
                    data_menu.add_separator()
                    data_menu.add_command(
                        label="🧠 V6 智能驾驶舱…", command=self.open_v6_workbench
                    )
                    break
        except Exception:
            pass
        try:
            self.root.bind(
                "<Control-Key-6>",
                lambda _event: (self.open_v6_workbench(), "break")[1],
            )
        except Exception:
            pass

    def _v6_hook_vault(self) -> None:
        self._v6_original_save = self.vault.save_learning_trajectory

        def save_and_sync(engine):
            result = self._v6_original_save(engine)
            if self._v6_ready and not self._closing and self._v6_bridge is not None:
                try:
                    self._v6_bridge.sync_engine(engine)
                except Exception as exc:
                    self._v6_note_error(exc)
            return result

        self.vault.save_learning_trajectory = save_and_sync

    # ---------------------------------------------------------- initial sync --
    def _v6_start_initial_sync(self) -> None:
        if self._closing or self._v6_store is None or self._v6_bridge is None:
            return
        self._v6_initial_sync_job = None

        def work() -> None:
            report = None
            error = None
            try:
                report = V5VaultImporter(self._v6_store).import_vault(
                    Path(self.vault.root),
                    student_id=self._v6_bridge.student_id,
                    display_name=self.engine.student_name,
                )
            except ValueError as exc:
                if "未找到" not in str(exc):
                    error = str(exc)
            except Exception as exc:
                error = str(exc)
            self.push_ui(lambda: self._v6_finish_initial_sync(report, error))

        self._v6_init_thread = threading.Thread(target=work, daemon=True)
        self._v6_init_thread.start()

    def _v6_finish_initial_sync(
        self, report: Optional[Dict[str, Any]], error: Optional[str]
    ) -> None:
        if self._closing or self._v6_store is None or self._v6_bridge is None:
            return
        self._v6_import_report = report
        if error:
            self._v6_note_error(error)
        try:
            self._v6_bridge.initialize(
                vault_root=None,
                import_vault=False,
                display_name=self.engine.student_name,
            )
            self._v6_ready = True
            stats = self._v6_bridge.sync_engine(self.engine, take_snapshot=True)
            self._v6_last_sync = stats
            if report and report.get("episodes", {}).get("imported_events"):
                self.think(
                    "SYS",
                    "🧠 Typlore V6 已连接：导入 V5 事件 %d 条、评估 %d 条、知识点 %d 个；"
                    "来源全部标记为 simulated"
                    % (
                        report["episodes"].get("imported_events", 0),
                        report["episodes"].get("imported_assessments", 0),
                        report.get("knowledge_states", 0),
                    ),
                )
            else:
                self.think(
                    "SYS",
                    "🧠 Typlore V6 已连接：影子同步完成（新增事件 %d 条）。"
                    % stats.get("new_events", 0),
                )
            if self._v6_workbench is not None:
                try:
                    self._v6_workbench.refresh()
                except Exception:
                    pass
        except Exception as exc:
            self._v6_note_error(exc)

    def _v6_periodic_tick(self) -> None:
        try:
            if (
                not self._closing
                and self._v6_ready
                and self._v6_bridge is not None
            ):
                stats = self._v6_bridge.sync_engine(self.engine)
                if stats.get("new_events") or stats.get("updated_skills"):
                    self._v6_last_sync = stats
        except Exception as exc:
            self._v6_note_error(exc)
        finally:
            if not self._closing:
                try:
                    self._v6_periodic_job = self.root.after(
                        4500, self._v6_periodic_tick
                    )
                except Exception:
                    self._v6_periodic_job = None

    def _v6_note_error(self, error: Any) -> None:
        text = str(error)
        self._v6_last_error = text
        if getattr(self, "_v6_last_notified", None) == text:
            return
        self._v6_last_notified = text
        try:
            self.think("TIP", "⚠ V6 同步提示：" + text[:160])
        except Exception:
            pass

    # ------------------------------------------------------------- actions --
    def _v6_require(self) -> bool:
        if self._v6_store is None or self._v6_bridge is None:
            messagebox.showinfo(
                "V6 不可用",
                "V6 数据底座初始化失败，请查看主界面的提示。\n"
                + (self._v6_last_error or ""),
                parent=self.root,
            )
            return False
        return True

    def open_v6_workbench(self) -> None:
        if not self._v6_require():
            return
        try:
            if self._v6_workbench is not None and self._v6_workbench.winfo_exists():
                self._v6_workbench.deiconify()
                self._v6_workbench.lift()
                self._v6_workbench.refresh()
                return
            self._v6_workbench = V6Workbench(self)
        except Exception as exc:
            messagebox.showerror("V6 驾驶舱打开失败", str(exc), parent=self.root)

    def v6_sync_now(self) -> None:
        if not self._v6_require():
            return
        try:
            if not self._v6_ready:
                self._v6_bridge.initialize(
                    vault_root=None,
                    import_vault=False,
                    display_name=self.engine.student_name,
                )
                self._v6_ready = True
            stats = self._v6_bridge.sync_engine(self.engine, take_snapshot=True)
            self._v6_last_sync = stats
            if self._v6_workbench is not None:
                self._v6_workbench.refresh()
            self.toast(
                "🧠 V6 已同步",
                "新增事件 %d，评估 %d，技能更新 %d。"
                % (
                    stats.get("new_events", 0),
                    stats.get("new_assessments", 0),
                    stats.get("updated_skills", 0),
                ),
                legacy.OK,
                4,
            )
        except Exception as exc:
            self._v6_note_error(exc)
            messagebox.showerror("V6 同步失败", str(exc), parent=self.root)

    def v6_offline_report(self) -> None:
        self.open_v6_workbench()
        if (
            self._v6_workbench is not None
            and self._v6_workbench.winfo_exists()
            and self._v6_ready
        ):
            self._v6_workbench.run_offline()

    def import_v5_vault(self) -> None:
        if not self._v6_require():
            return
        path = filedialog.askdirectory(
            title="选择 V5 数据仓库（包含 数据集 文件夹）",
            initialdir=str(self.vault.root),
            parent=self.root,
        )
        if not path:
            return
        self.toast("📥 V6 正在导入", str(path), legacy.WARN, 4)

        def work() -> None:
            report = None
            error = None
            try:
                report = V5VaultImporter(self._v6_store).import_vault(
                    Path(path),
                    student_id="student-local",
                    display_name=self.engine.student_name,
                )
            except Exception as exc:
                error = str(exc)
            self.push_ui(lambda: self._v6_import_done(report, error, path))

        threading.Thread(target=work, daemon=True).start()

    def _v6_import_done(
        self, report: Optional[Dict[str, Any]], error: Optional[str], path: str
    ) -> None:
        if error:
            messagebox.showerror("导入失败", error, parent=self.root)
            return
        if report:
            self._v6_import_report = report
            self.think(
                "SYS",
                "🧠 V6 导入完成：%s（事件 +%d，评估 +%d，知识点状态 %d）"
                % (
                    Path(path).name,
                    report.get("episodes", {}).get("imported_events", 0),
                    report.get("episodes", {}).get("imported_assessments", 0),
                    report.get("knowledge_states", 0),
                ),
            )
            self.toast(
                "📥 V5 导入完成",
                "旧数据仍保留在原文件；V6 仅新增事件和派生状态。",
                legacy.OK,
                5,
            )
        if self._v6_workbench is not None:
            self._v6_workbench.refresh()
        self.v6_sync_now()

    def show_v6_status(self) -> None:
        if not self._v6_require():
            return
        try:
            summary = self._v6_store.summary()
            payload = {
                "database": summary["database"],
                "schema_version": summary["schema"]["schema_version"],
                "tables": summary["schema"]["total_tables"],
                "students": summary["students"],
                "learning_events": summary["learning_events"],
                "assessments": summary["assessments"],
                "knowledge_states": summary["knowledge_states"],
                "analysis_reports": summary["analysis_reports"],
                "bridge_ready": self._v6_ready,
                "last_error": self._v6_last_error,
            }
            messagebox.showinfo(
                "Typlore V6 数据底座",
                json.dumps(payload, ensure_ascii=False, indent=2),
                parent=self.root,
            )
        except Exception as exc:
            messagebox.showerror("V6 状态读取失败", str(exc), parent=self.root)

    def _v6_smoke_run(self) -> None:
        """Undocumented packaging self-check: workbench + offline report."""

        self._v6_smoke_attempts = getattr(self, "_v6_smoke_attempts", 0) + 1
        if not self._v6_ready and self._v6_smoke_attempts < 40:
            self.root.after(500, self._v6_smoke_run)
            return
        result: Dict[str, Any] = {"ok": False, "ready": self._v6_ready}
        try:
            self.open_v6_workbench()
            workbench = self._v6_workbench
            if workbench is not None:
                workbench.withdraw()
                workbench.run_offline()
                result["workbench_opened"] = True
                result["markdown_chars"] = len(workbench._last_markdown)
                result["report_id"] = workbench._last_report_meta.get("report_id")
            if self._v6_store is not None:
                summary = self._v6_store.summary()
                result["learning_events"] = summary["learning_events"]
                result["assessments"] = summary["assessments"]
                result["knowledge_states"] = summary["knowledge_states"]
                result["analysis_reports"] = summary["analysis_reports"]
            result["v6_menu"] = any(
                self.menu.entrycget(index, "label") == "V6 智能"
                for index in range(self.menu.index("end") + 1)
            )
            result["data_menu_v6"] = False
            try:
                for index in range(self.menu.index("end") + 1):
                    if self.menu.entrycget(index, "label") == "数据":
                        data_menu = self.menu.nametowidget(
                            self.menu.entrycget(index, "menu")
                        )
                        result["data_menu_v6"] = any(
                            "V6 智能驾驶舱" in str(data_menu.entrycget(i, "label"))
                            for i in range(data_menu.index("end") + 1)
                            if data_menu.type(i) == "command"
                        )
                        break
            except Exception:
                pass
            result["ok"] = bool(
                result.get("workbench_opened")
                and result.get("markdown_chars", 0) > 100
                and result.get("analysis_reports", 0) > 0
                and result.get("v6_menu")
                and result.get("data_menu_v6")
            )
        except Exception as exc:
            result["error"] = str(exc)
        log_path = os.environ.get("AI_STUDENT_V6_SMOKE_LOG") or os.environ.get(
            "AI_STUDENT_SMOKE_LOG"
        )
        if log_path:
            try:
                Path(log_path).write_text(
                    json.dumps(result, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
            except Exception:
                pass
        self.root.after(300, self.close)

    # --------------------------------------------------------------- close --
    def _v6_flush(self) -> None:
        if self._v6_store is None or self._v6_bridge is None:
            return
        thread = self._v6_init_thread
        if thread is not None and thread.is_alive():
            # Let the initial import finish so we do not close SQLite while it
            # is still writing; the import is normally well under a second.
            thread.join(timeout=10.0)
        if not self._v6_ready:
            self._v6_bridge.initialize(
                vault_root=None,
                import_vault=False,
                display_name=self.engine.student_name,
            )
            self._v6_ready = True
        self._v6_bridge.sync_engine(self.engine, take_snapshot=True)

    def close(self) -> None:
        if getattr(self, "_closing", False):
            return
        try:
            self._v6_flush()
        except Exception as exc:
            self._v6_last_error = "flush failed: " + str(exc)
        try:
            super().close()
        finally:
            try:
                if self._v6_store is not None:
                    self._v6_store.close()
            except Exception:
                pass
