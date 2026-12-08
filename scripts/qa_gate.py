"""Automated offline QA gate: compileall + unit tests + core system regression.

Runs with a hard faulthandler timeout (default 60s) to prevent hung loops.
Skips test_01_real_database_non_destructive_migration (requires pre-seeded external DB)
and never invokes real paid MCP APIs.
"""
from __future__ import annotations

import argparse
import compileall
import faulthandler
import os
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

CORE_FULL_SYSTEM_PREFIXES = ("test_02", "test_03", "test_04", "test_05", "test_06")


def build_suite(extra_targets: list[str]) -> unittest.TestSuite:
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()

    if extra_targets:
        for target in extra_targets:
            suite.addTests(loader.loadTestsFromName(target))
    else:
        tests_dir = ROOT / "tests"
        for path in sorted(tests_dir.glob("test_*.py")):
            if path.name == "test_full_system.py":
                continue
            suite.addTests(loader.loadTestsFromName(f"tests.{path.stem}"))

    import tests.test_full_system as full_system_mod

    for name in sorted(dir(full_system_mod.FullSystemTestSuite)):
        if name.startswith(CORE_FULL_SYSTEM_PREFIXES):
            suite.addTest(full_system_mod.FullSystemTestSuite(name))

    return suite


def main() -> int:
    # app.main constructs its default application at import time. Never migrate the
    # operator's configured database or connect to Redis during offline discovery.
    os.environ.update(DATABASE_URL="sqlite:///:memory:", REDIS_URL=" ",
                      RAG_EMBEDDING_MODEL=" ", HF_HUB_OFFLINE="1",
                      DEEPSEEK_API_KEY=" ", SCHEDULER_ENABLED="false")
    parser = argparse.ArgumentParser(description="Run ecommerce-agent offline QA gate.")
    parser.add_argument("--timeout", type=int, default=60, help="Per-phase timeout in seconds.")
    parser.add_argument("targets", nargs="*", help="Optional dotted unittest targets (defaults to all tests/test_*.py except test_full_system.py).")
    args = parser.parse_args()

    faulthandler.dump_traceback_later(args.timeout, exit=True)

    ok_app = compileall.compile_dir(str(ROOT / "app"), quiet=1)
    ok_tests = compileall.compile_dir(str(ROOT / "tests"), quiet=1)
    ok_scripts = compileall.compile_dir(str(ROOT / "scripts"), quiet=1)
    if not (ok_app and ok_tests and ok_scripts):
        print("[QA_GATE] compileall FAILED", file=sys.stderr)
        return 1
    print("[QA_GATE] compileall PASS")

    faulthandler.cancel_dump_traceback_later()
    faulthandler.dump_traceback_later(args.timeout, exit=True)

    suite = build_suite(args.targets)
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    faulthandler.cancel_dump_traceback_later()

    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
