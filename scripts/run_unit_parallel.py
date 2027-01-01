"""Run scripts/test_*.py in parallel, one process per file.

    python scripts/run_unit_parallel.py [--workers 8] [--log DIR] [pattern]

Same tests as ``unittest discover -s scripts -p test_*.py``; prints the total
and every failing file.  Exit code 1 when a file fails, crashes or hangs.
"""
import argparse
import ast
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# One slow file alone would decide the total time: its tests are split.
SHARDS = {"test_persona_retrieval.py": 6}


def jobs(path):
    """[(label, unittest arguments)] for one file."""
    count = SHARDS.get(path.name, 1)
    if count == 1:
        return [(path.stem, ["discover", "-s", "scripts", "-p", path.name])]
    names = ["%s.%s.%s" % (path.stem, cls.name, fn.name)
             for cls in ast.parse(path.read_text(encoding="utf-8")).body
             if isinstance(cls, ast.ClassDef)
             for fn in cls.body
             if isinstance(fn, ast.FunctionDef) and fn.name.startswith("test")]
    return [("%s-%d" % (path.stem, k + 1), names[k::count]) for k in range(count)]


def run(job, log_dir, timeout):
    label, tests = job
    start = time.time()
    log = log_dir / (label + ".txt")
    with open(log, "wb") as out:
        try:
            env = dict(os.environ, OMP_NUM_THREADS="3", MKL_NUM_THREADS="3",
                       PYTHONPATH=os.pathsep.join(
                           [str(ROOT / "scripts"), os.environ.get("PYTHONPATH", "")]).rstrip(os.pathsep))
            code = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "unittest"] + tests,
                cwd=ROOT, env=env, stdout=out, stderr=subprocess.STDOUT, timeout=timeout).returncode
        except subprocess.TimeoutExpired:
            code = -1
    text = log.read_text(encoding="utf-8", errors="replace")
    ran = re.findall(r"^Ran (\d+) tests? in", text, re.M)
    return label, code, int(ran[-1]) if ran else 0, time.time() - start


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pattern", nargs="?", default="test_*.py")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--log", default="test-logs/unit-parallel")
    args = ap.parse_args()
    log_dir = ROOT / args.log
    log_dir.mkdir(parents=True, exist_ok=True)
    files = sorted((ROOT / "scripts").glob(args.pattern),
                   key=lambda p: (p.name != "test_persona_retrieval.py", -p.stat().st_size))
    start = time.time()
    with ThreadPoolExecutor(args.workers) as pool:
        rows = list(pool.map(lambda j: run(j, log_dir, args.timeout),
                             [j for p in files for j in jobs(p)]))
    # a file without unittest cases exits 5 (「NO TESTS RAN」); discover over the
    # whole folder passes it too, so it is listed but is not a failure
    empty = [r for r in rows if r[1] == 5 and r[2] == 0]
    bad = [r for r in rows if r[1] != 0 and r not in empty]
    for row in empty:
        print("no unittest cases: %s" % row[0])
    for name, code, ran, sec in sorted(rows, key=lambda r: -r[3])[:5]:
        print("slow %-36s %4d tests %5.0fs" % (name, ran, sec))
    for name, code, ran, sec in bad:
        print("FAILED %s exit=%d ran=%d" % (name, code, ran))
    print("Ran %d tests in %d files, %.0fs, %s" % (
        sum(r[2] for r in rows), len(files), time.time() - start,
        "FAILED" if bad or not rows else "OK"))
    return 1 if bad or not rows else 0


if __name__ == "__main__":
    sys.exit(main())
