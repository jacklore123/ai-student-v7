"""Typlore V6.0 launcher.

Without arguments this opens the existing V5 desktop application.
Use ``python V6.py --data ...`` for the V6 data/analytics/AI CLI.
"""

from __future__ import annotations

import json
import sys

import ai_student_legacy as legacy
from ai_student_v5.diagnostics import health_json
from ai_student_v5.runtime import RuntimeFacade


APP_NAME = "Typlore · AI学生"
APP_VERSION = "6.0.0"


def main(argv=None):
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments[:1] == ["--data"]:
        from ai_student.cli import main as data_main

        return data_main(arguments[1:])
    if "--version" in arguments:
        print("Typlore V" + APP_VERSION)
        return 0
    if "--health" in arguments:
        print(health_json(APP_VERSION))
        return 0

    runtime = RuntimeFacade()
    runtime.bootstrap()
    if "--runtime-status" in arguments:
        print(json.dumps(runtime.summary(), ensure_ascii=False, indent=2))
        return 0

    legacy.APP_NAME = APP_NAME
    legacy.APP_VER = APP_VERSION
    # Add the V6 workbench and shadow-sync bridge through a subclass instead
    # of editing the mature V5 compatibility kernel.
    try:
        from ai_student.ui.v6_app import TyploreV6App

        legacy.App = TyploreV6App
    except Exception as exc:  # V5 remains usable if optional UI imports fail
        print("V6 UI initialization failed; continuing with V5 UI: " + str(exc))
    return legacy.main(arguments)


if __name__ == "__main__":
    raise SystemExit(main())
