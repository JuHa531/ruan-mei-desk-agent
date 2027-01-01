# -*- coding: utf-8 -*-
"""Offline retrieval hit-rate on the fixed dev set (12-18 section 3).

No API call.  For every knowledge item of devset-v1 the gold card ids are
read from ``retrieval_gold.json`` (built once with ``--build-gold`` from the
item's ``source`` field; story items are mapped to the story paragraphs that
share the most character bigrams with the item's key points).  The script then
runs the app's own retrieval code and reports whether a gold card is in

* ``raw@k``   – ``retrieval.retrieve(q, top=k)`` ranking,
* ``ctx``     – the cards ``world_lore_context`` keeps for the prompt,
* ``ctx+own`` – ``ctx`` plus the own-story top-up the app does when the turn
                is about her own past (``own_past_turn`` or router about_self).

Usage::

    python scripts/eval_retrieval_offline.py --build-gold   # once
    python scripts/eval_retrieval_offline.py [--k 6] [--out test-logs/x.json]
"""
import argparse
import io
import json
import re
import sys
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "scripts"))

DEV = ROOT / "work" / "persona-20261112" / "eval" / "devset-v1"
DEVSET = DEV / "devset_v1.json"
GOLD = DEV / "retrieval_gold.json"
FAMILY_GOLD = DEV / "family_gold.json"
STORY = ROOT / "data" / "阮梅角色故事.md"
SECTION = {"cs1": "story:角色故事一", "cs2": "story:角色故事二"}


def _bigrams(text):
    text = re.sub(r"[\s，。、；：！？「」『』（）()…—·,.!?:;\"'-]", "", str(text))
    return {text[i:i + 2] for i in range(len(text) - 1)}


def knowledge_items():
    items = json.loads(DEVSET.read_text(encoding="utf-8"))["items"]
    return [it for it in items if it.get("group") == "knowledge"]


def build_gold(cards):
    gold = {}
    for it in knowledge_items():
        ids = []
        for src in str(it.get("source") or "").split(","):
            src = src.strip()
            if src in SECTION:
                points = [re.sub(r"（可选）", "", p) for p in it["key_points"]
                          if "可选" not in p] or it["key_points"]
                want = set().union(*(_bigrams(p) for p in points))
                scored = [(len(want & _bigrams(c["text"])), c["id"]) for c in cards
                          if str(c["id"]).startswith(SECTION[src])]
                best = max(s for s, _ in scored) if scored else 0
                ids += [cid for s, cid in scored if best and s >= 0.7 * best]
            elif src:
                ids.append("entry:" + src)
        gold[it["id"]] = ids
    GOLD.write_text(json.dumps(gold, ensure_ascii=False, indent=1), encoding="utf-8")
    return gold


def _legacy(retrieval):
    """Pre-r190 behaviour for a before/after comparison (--legacy)."""
    def merge_own_story(query, cards, top=3, limit=retrieval.TOTAL_LIMIT):
        if not retrieval.asks_about_own_past(query):
            return cards
        if any(c.get("kind") == "story_para" for c in cards):
            return cards
        story = retrieval.retrieve_own_story(query, top=2, limit=limit)
        if not story:
            return cards
        result = list(story) + [c for c in cards if c not in story]
        return result[:max(top, len(story))]
    retrieval.merge_own_story = merge_own_story
    retrieval.OWN_STORY_TOP = 2
    del retrieval.union_own_story


def evaluate(k, legacy=False):
    import persona_retrieval as retrieval
    import world_lore
    import agent_server as app
    if legacy:
        _legacy(retrieval)
    gold = json.loads(GOLD.read_text(encoding="utf-8"))
    rows = []
    for it in knowledge_items():
        q = it["turns"][0]
        want = set(gold.get(it["id"]) or [])
        with redirect_stdout(io.StringIO()):
            raw = [c["id"] for c in retrieval.retrieve(q, top=k, limit=10 ** 6)]
            _, ctx_cards = world_lore.world_lore_context(q)
            ctx = [c["id"] for c in ctx_cards]
            own = list(ctx)
            if app.own_past_turn(q, "knowledge") or it["subcat"] == "lore":
                # mirrors agent_server's about_self top-up (router says "her")
                story = retrieval.retrieve_own_story(
                    q, top=getattr(retrieval, "OWN_STORY_TOP", 2), require_cue=False)
                if story:
                    if hasattr(retrieval, "union_own_story") and \
                            any(c.get("kind") == "story_para" for c in ctx_cards):
                        merged = retrieval.union_own_story(ctx_cards, story)
                    elif not any(c.get("kind") == "story_para" for c in ctx_cards):
                        merged = story + [c for c in ctx_cards if c not in story][:1]
                    else:
                        merged = ctx_cards
                    _, merged = world_lore.world_lore_context_for_cards(q, merged)
                    own = [c["id"] for c in merged]
        rows.append({"id": it["id"], "subcat": it["subcat"], "q": q,
                     "gold": sorted(want),
                     "raw": raw, "ctx": ctx, "ctx_own": own,
                     "hit_raw": bool(want & set(raw)),
                     "hit_ctx": bool(want & set(ctx)),
                     "hit_own": bool(want & set(own)),
                     "own_past": bool(app.own_past_turn(q, "knowledge"))})
    return rows


def summary(rows, k):
    out = []
    for sub in ("lore", "world", "all"):
        part = [r for r in rows if sub == "all" or r["subcat"] == sub]
        if not part:
            continue
        n = len(part)
        out.append("%-5s n=%2d raw@%d %5.1f%%  ctx %5.1f%%  ctx+own %5.1f%%  own_past_cue %d"
                   % (sub, n, k, 100.0 * sum(r["hit_raw"] for r in part) / n,
                      100.0 * sum(r["hit_ctx"] for r in part) / n,
                      100.0 * sum(r["hit_own"] for r in part) / n,
                      sum(r["own_past"] for r in part)))
    return out


# ---- r196 P2: family story lines sent to the draft (select_lines)
def family_rows():
    """Recall of the lines that should be sent, and share of unrelated ones,
    for every devset family turn (daily family items with hand gold; knowledge
    items that the app treats as family turns with gold from key_points)."""
    import family_anchor
    import agent_server as app
    story = family_anchor.story_sentences(str(STORY))
    hand = json.loads(FAMILY_GOLD.read_text(encoding="utf-8"))
    items = json.loads(DEVSET.read_text(encoding="utf-8"))["items"]
    rows = []
    for it in items:
        q = it["turns"][0]
        if it["id"] in hand:
            gold = [i for i, line in enumerate(story)
                    if any(line.startswith(p) for p in hand[it["id"]])]
        elif it.get("group") == "knowledge" and app.family_turn(q, it["subcat"]):
            points = [p for p in it["key_points"] if "可选" not in p] or it["key_points"]
            want = set().union(*(_bigrams(p) for p in points))
            scored = [(len(want & _bigrams(line)), i) for i, line in enumerate(story)]
            best = max(s for s, _ in scored)
            gold = [i for s, i in scored if best >= 3 and s >= 0.7 * best]
            if not gold:
                continue
        else:
            continue
        sel = family_anchor.select_lines(q, story, semantic=app.story_semantic.rank)
        got = [story.index(line) for line in sel]
        rows.append({"id": it["id"], "q": q, "gold": gold, "got": got,
                     "recall": len(set(gold) & set(got)) / len(gold),
                     "noise": (len(set(got) - set(gold)) / len(got)) if got else 0.0})
    return rows


def family_summary(rows):
    out = []
    for tag, part in (("daily", [r for r in rows if r["id"].startswith("DD")]),
                      ("know", [r for r in rows if not r["id"].startswith("DD")]),
                      ("all", rows)):
        if not part:
            continue
        n = len(part)
        out.append("family-%-5s n=%2d line_recall %5.1f%%  all_gold_sent %5.1f%%  "
                   "unrelated_share %5.1f%%  lines/turn %.1f"
                   % (tag, n, 100.0 * sum(r["recall"] for r in part) / n,
                      100.0 * sum(r["recall"] == 1 for r in part) / n,
                      100.0 * sum(r["noise"] for r in part) / n,
                      sum(len(r["got"]) for r in part) / n))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--build-gold", action="store_true")
    ap.add_argument("--k", type=int, default=6)
    ap.add_argument("--out", default="")
    ap.add_argument("--misses", type=int, default=12)
    ap.add_argument("--legacy", action="store_true", help="pre-r190 own-story merge")
    ap.add_argument("--family", action="store_true", help="family story-line subset")
    args = ap.parse_args()
    if args.family:
        with redirect_stdout(io.StringIO()):
            rows = family_rows()
        for line in family_summary(rows):
            print(line)
        for r in rows:
            if r["recall"] < 1:
                print("MISS", r["id"], r["q"][:28], "gold", r["gold"], "got", r["got"])
        if args.out:
            Path(args.out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.out).write_text(json.dumps(rows, ensure_ascii=False, indent=1),
                                      encoding="utf-8")
        return
    if args.build_gold:
        import persona_retrieval as retrieval
        gold = build_gold(retrieval.load_cards())
        print("gold written:", GOLD, len(gold), "items;",
              sum(1 for v in gold.values() if not v), "empty")
        return
    rows = evaluate(args.k, args.legacy)
    for line in summary(rows, args.k):
        print(line)
    misses = [r for r in rows if not r["hit_own"]]
    for r in misses[:args.misses]:
        print("MISS", r["id"], r["q"][:30], "gold", r["gold"][:2], "got", r["ctx_own"][:3])
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(rows, ensure_ascii=False, indent=1),
                                  encoding="utf-8")


if __name__ == "__main__":
    main()
