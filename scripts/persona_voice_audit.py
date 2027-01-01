# -*- coding: utf-8 -*-
"""Out-of-world (fourth-wall) wording audit for retrieval cards and answers.

Cards whose title/summary talk like a game wiki ("4.1版本开放", "配队表",
"可操作角色", "合作档案的编号字段", "我会在记录里补上") get copied into
answers verbatim, because knowledge answers must reuse proper nouns exactly.
``data/persona/card_voice_overrides_v1.json`` rewrites those cards into
in-world wording; this module holds the single regex used to find them, so the
retrieval loader test, the audit report and testers' answer scans agree.

In-world usages stay allowed: 实验记录, 年表记载, 千星纪游记下, 幻月游戏 …
The rule only flags game-meta vocabulary and clerical bookkeeping phrasing.

Usage: python scripts/persona_voice_audit.py [--out test-logs/x.txt] [file ...]
With no files it audits the loaded retrieval cards.  With files (txt/json/
jsonl answer sheets) it scans every line.
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OVERRIDES_FILE = ROOT / "data" / "persona" / "card_voice_overrides_v1.json"

META_RE = re.compile(
    r"版本|可操作角色|可操作|可玩角色|配队|练度|卡池|战斗定位|角色定位|编队|编入队伍|"
    r"HoYoWiki|[Ww]iki|官网|玩家|抽卡|星魂|遗器|实装|前瞻|公告|官方|档案|卷宗|归档|字段|资料|"
    r"这一栏|那一栏|两栏|另立一页|落款|标作|"
    r"记录(?:里|上|中)?(?:补|写)|(?:观察|航线|启程)记录|分开记|分两段记|来记|该记下|"
    r"沿途的记录|分别记录|(?:当前|现有|手头)的?(?:记录|资料)")


def find(text):
    return [m.group(0) for m in META_RE.finditer(str(text or ""))]


def load_overrides(path=OVERRIDES_FILE):
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(e["id"]): e for e in payload.get("entries") or []
            if isinstance(e, dict) and e.get("id")}


def render_summary(summary, release=None):
    """Card body text; the release tag stays out of the sentence itself."""
    summary = str(summary or "")
    return summary + ("〔%s〕" % release if release else "")


def _strip_release(text):
    return re.sub(r"〔[^〕]*〕", "", str(text or ""))


def audit_cards(cards):
    hits = []
    for card in cards:
        body = _strip_release(str(card.get("title") or "") + "：" + str(card.get("text") or ""))
        found = find(body)
        if found:
            hits.append((card.get("id"), card.get("kind"), sorted(set(found)), body[:120]))
    return hits


def _lines(path):
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    for number, line in enumerate(text.splitlines(), 1):
        yield number, line


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("files", nargs="*")
    parser.add_argument("--out")
    parser.add_argument("--kind", help="only audit cards of this kind (entry/lore/runtime/corpus/story_para)")
    args = parser.parse_args(argv)
    rows = []
    if args.files:
        for path in args.files:
            for number, line in _lines(path):
                found = find(line)
                if found:
                    rows.append("%s:%d|%s|%s" % (path, number, ",".join(sorted(set(found))), line.strip()[:160]))
    else:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import persona_retrieval
        cards = persona_retrieval.load_cards(refresh=True)
        if args.kind:
            cards = [c for c in cards if c.get("kind") == args.kind]
        for card_id, kind, found, body in audit_cards(cards):
            rows.append("%s|%s|%s|%s" % (card_id, kind, ",".join(found), body))
    report = "\n".join(rows)
    if args.out:
        Path(args.out).write_text(report + ("\n" if report else ""), encoding="utf-8")
    print("hits=%d" % len(rows))
    for row in rows[:15]:
        print(row[:200])
    return 0


if __name__ == "__main__":
    sys.exit(main())
