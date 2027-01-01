"""Summarise the cloud API usage log (logs/api_usage.jsonl).

Examples:
  python scripts/api_usage_report.py                      # whole log
  python scripts/api_usage_report.py --tag r77            # one test round
  python scripts/api_usage_report.py --since 2026-12-04T10:00 --until 2026-12-04T12:00
  python scripts/api_usage_report.py --skip 120           # rows appended after line 120
  python scripts/api_usage_report.py --json               # machine-readable summary
"""
import argparse
import datetime
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
TOKEN_KEYS = ('input', 'cache_hit', 'cache_miss', 'output', 'reasoning', 'total')
CALL_TYPES = ('route', 'main', 'review', 'rewrite', 'datagen', 'other')


def parse_time(text):
    """ISO time; naive values use the local timezone so they compare with log stamps."""
    if not text:
        return None
    value = datetime.datetime.fromisoformat(str(text).strip())
    if value.tzinfo is None:
        value = value.astimezone()
    return value


def load_rows(path, skip=0):
    rows = []
    path = Path(path)
    if not path.exists():
        return rows
    with path.open(encoding='utf-8') as f:
        for index, line in enumerate(f):
            if index < skip or not line.strip():
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict):
                rows.append(row)
    return rows


def select(rows, since=None, until=None, tag=None):
    out = []
    for row in rows:
        if tag is not None and row.get('tag') != tag:
            continue
        if since or until:
            try:
                stamp = parse_time(row.get('time'))
            except ValueError:
                continue
            if stamp is None or (since and stamp < since) or (until and stamp >= until):
                continue
        out.append(row)
    return out


def summarise(rows):
    def blank():
        return dict({'calls': 0, 'failed': 0, 'no_usage': 0}, **{k: 0 for k in TOKEN_KEYS})

    total, by_type, models = blank(), {}, {}
    for row in rows:
        kind = row.get('call_type') if row.get('call_type') in CALL_TYPES else 'other'
        bucket = by_type.setdefault(kind, blank())
        models[row.get('model') or '?'] = models.get(row.get('model') or '?', 0) + 1
        for target in (total, bucket):
            target['calls'] += 1
            target['failed'] += 0 if row.get('ok', True) else 1
            target['no_usage'] += 0 if row.get('usage_reported', True) else 1
            for key in TOKEN_KEYS:
                try:
                    target[key] += max(0, int(row.get(key) or 0))
                except (TypeError, ValueError):
                    pass
    for bucket in by_type.values():
        bucket['call_share'] = round(bucket['calls'] / total['calls'], 4) if total['calls'] else 0.0
        bucket['token_share'] = round(bucket['total'] / total['total'], 4) if total['total'] else 0.0
    times = sorted(str(r.get('time')) for r in rows if r.get('time'))
    return {'total': total, 'by_type': by_type, 'models': models,
            'first': times[0] if times else None, 'last': times[-1] if times else None}


def format_report(summary):
    t = summary['total']
    lines = ['调用 %d 次（失败 %d，未返回 usage %d）；时间 %s ~ %s'
             % (t['calls'], t['failed'], t['no_usage'], summary['first'], summary['last']),
             '总 token %d：输入 %d（缓存命中 %d / 未命中 %d），输出 %d（其中思考 %d）'
             % (t['total'], t['input'], t['cache_hit'], t['cache_miss'], t['output'], t['reasoning']),
             '%-8s %6s %7s %10s %7s %9s %9s' % ('类型', '次数', '次数比', 'token', 'token比', '输入', '输出')]
    for kind in CALL_TYPES:
        b = summary['by_type'].get(kind)
        if not b:
            continue
        lines.append('%-8s %6d %6.1f%% %10d %6.1f%% %9d %9d'
                     % (kind, b['calls'], b['call_share'] * 100, b['total'],
                        b['token_share'] * 100, b['input'], b['output']))
    if summary['models']:
        lines.append('模型：' + '，'.join('%s×%d' % kv for kv in sorted(summary['models'].items())))
    return '\n'.join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--log', default=str(ROOT / 'logs' / 'api_usage.jsonl'))
    ap.add_argument('--since', help='包含该时刻（ISO，如 2026-12-04T10:00）')
    ap.add_argument('--until', help='不含该时刻')
    ap.add_argument('--tag', help='只统计 MEIMEI_USAGE_TAG 等于该值的行')
    ap.add_argument('--skip', type=int, default=0, help='跳过日志前 N 行（测试前记下的行数）')
    ap.add_argument('--json', action='store_true')
    args = ap.parse_args(argv)
    rows = select(load_rows(args.log, args.skip), parse_time(args.since),
                  parse_time(args.until), args.tag)
    summary = summarise(rows)
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=1))
    else:
        print('日志：%s' % args.log)
        print(format_report(summary))
    return 0


if __name__ == '__main__':
    sys.exit(main())
