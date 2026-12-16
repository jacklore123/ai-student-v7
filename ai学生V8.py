"""Typlore V8 entry point.

Usage:
    python ai学生V8.py                      启动 V8 驾驶舱
    python ai学生V8.py --data status        V7.1 数据/实验命令行
    python ai学生V8.py --selftest           兼容内核自检
    python ai学生V8.py --smoke              GUI 冒烟测试
"""

from __future__ import annotations

import sys
import tkinter as tk

from ai_student.cli import main as data_main
from ai_student.ui.v7_dashboard import V7Dashboard


APP_NAME = "Typlore · AI学生"
APP_VERSION = "8.0.0-v7.1"


def main(argv=None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments[:1] == ["--data"]:
        return data_main(arguments[1:])
    if "--version" in arguments:
        print("Typlore V" + APP_VERSION)
        return 0
    if "--selftest" in arguments:
        import ai_student_legacy as legacy

        return legacy.main(["--selftest"])

    smoke = "--smoke" in arguments
    root = tk.Tk()
    app = V7Dashboard(root)
    if smoke:
        root.withdraw()
        root.after(1600, app.close)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
