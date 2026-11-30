"""Small, source-attributed lore retrieval; no network or model training at runtime."""
import json
from pathlib import Path
import re

LORE_FILE = Path(__file__).resolve().parents[1] / 'data' / 'world_lore.json'
RUNTIME_LORE_FILE = LORE_FILE.with_name('world_lore_runtime.json')

def _lore_data(path):
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}

def world_lore_for_prompt(query, limit=900):
    if not query or limit <= 0:
        return ''
    q = str(query).casefold()
    core = _lore_data(LORE_FILE)
    runtime = _lore_data(RUNTIME_LORE_FILE)
    entries = core.get('entries', []), runtime.get('entries', [])
    overrides = runtime.get('summary_overrides', {})
    if not isinstance(overrides, dict):
        overrides = {}
    focus_overrides = runtime.get('focus_overrides', {})
    if not isinstance(focus_overrides, dict):
        focus_overrides = {}
    focused = set()
    ranked = []
    for i, entry in enumerate(entry for rows in entries if isinstance(rows, list) for entry in rows):
        score = sum(len(k) for k in entry['keywords'] if k.casefold() in q)
        focus = entry.get('focus') or focus_overrides.get(entry['title'])
        if focus and re.search(focus, q):
            focused.add(i)
        if score or i in focused:
            ranked.append((-score, i, entry))
    header = (
        '【本轮世界观资料】以「亲爱的」开头，用阮·梅平静、克制的语气回答。'
        '专名和编号照资料写，只答所问。只问人名、编号、地点或楼层时，一句答完。'
        '每句的行动者、先后和因果都须有下列资料依据。只把资料明确归于阮·梅的事写成「我」。'
        '遇到资料未交代的原因，直接说目前无法确认。'
        '本轮是档案问答，答完即止，勿加闲聊、邀请、陪同或代办。\n'
    )
    out = header
    for _, i, entry in sorted(ranked):
        if focused and i not in focused:
            continue
        title = entry['title']
        summary = overrides.get(title) or entry['summary']
        block = title + '：' + summary + ' [来源:' + ','.join(entry['sources']) + ']\n'
        if len(out) + len(block) <= limit:
            out += block
    return out.rstrip() if out != header else ''
