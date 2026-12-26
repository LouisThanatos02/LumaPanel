"""Offline checks with isolated settings. Run from the repository on Windows."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

tests = Path(__file__).resolve().parent
root = tests.parent


def main():
    failures = []
    cases = sorted(tests.glob("*_test.py"))
    if not cases or not __debug__:
        raise RuntimeError("Tests require normal Python mode with assertions enabled.")
    for case in cases:
        with tempfile.TemporaryDirectory() as scratch:
            env = dict(os.environ, PYTHONPATH=str(root), PYTHONUTF8="1",
                       LOCALAPPDATA=scratch, APPDATA=scratch, TEMP=scratch, TMP=scratch,
                       QT_QPA_PLATFORM="offscreen")
            print(f"Running {case.name}", flush=True)
            try:
                result = subprocess.run([sys.executable, "-B", str(case)], env=env,
                                        cwd=root, timeout=180, capture_output=True)
                if result.returncode or any(error in result.stderr for error in
                        (b"Traceback (most recent call last)", b"QThread: Destroyed",
                         b"QProcess: Destroyed")):
                    print((result.stdout + result.stderr).decode("utf-8", "replace"))
                    failures.append(case.name)
            except subprocess.TimeoutExpired:
                failures.append(case.name + " (timeout)")
    print(f"Passed {len(cases) - len(failures)}/{len(cases)}")
    if failures:
        sys.exit("Failures: " + ", ".join(failures))


if __name__ == "__main__":
    main()
