"""AI Student v5 desktop entry point.

The mature v4 engine remains available as a compatibility kernel while new
features are migrated to the modular application layer one bounded context at
a time.
"""

import json
import sys

import ai_student_legacy as legacy
from ai_student_v5.diagnostics import health_json
from ai_student_v5.runtime import RuntimeFacade


APP_NAME = "AI学生 · 教育预测引擎"
APP_VERSION = "5.0.0"


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--version" in argv:
        print("AI Student v{}".format(APP_VERSION))
        return 0
    if "--health" in argv:
        print(health_json())
        return 0

    runtime = RuntimeFacade()
    runtime.bootstrap()
    if "--runtime-status" in argv:
        print(json.dumps(runtime.summary(), ensure_ascii=False, indent=2))
        return 0

    legacy.APP_NAME = APP_NAME
    legacy.APP_VER = APP_VERSION
    return legacy.main(argv)


if __name__ == "__main__":
    sys.exit(main())
