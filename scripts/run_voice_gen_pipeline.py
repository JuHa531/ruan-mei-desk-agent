# -*- coding: utf-8 -*-
"""Run voice_data_gen questions + samples in sequence (for run_detached).

    python scripts/run_voice_gen_pipeline.py --run v2p200 --plan p200 --format points
"""
import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GEN = str(ROOT / "scripts" / "voice_data_gen.py")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--plan", required=True)
    ap.add_argument("--format", default="points")
    ap.add_argument("--workers", default="4")
    args, rest = ap.parse_known_args()
    py = [sys.executable, "-X", "utf8", GEN]
    code = subprocess.call(py + ["questions", "--run", args.run, "--plan", args.plan] + rest)
    if code:
        sys.exit(code)
    sys.exit(subprocess.call(py + ["samples", "--run", args.run, "--format", args.format,
                                   "--workers", args.workers] + rest))


if __name__ == "__main__":
    main()
