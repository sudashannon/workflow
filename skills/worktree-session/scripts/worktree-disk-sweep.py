#!/usr/bin/env python3
"""Read-only cross-root disk sweep for `~/develop` work roots.

Why: `worktree-disk.py gc` only runs for the root a session continues, so build
scratch in roots nobody revisits grows forever. This sweep visits every root,
runs gc in dry-run mode (never deletes), and emits one report.

Safety: dry-run only. Deletion stays manual through
`worktree-disk.py gc <root> --apply` after user confirmation.

Usage: worktree-disk-sweep.py [--roots ~/develop] [--days 7] [--tmp-days 3]
                              [--min-gb 1] [--print/--quiet]
Report: ~/.local/state/worktree-disk-sweep/latest.md (+ report-<date>.md)
"""

import argparse
import contextlib
import importlib.util
import io
import os
import re
import subprocess
import sys
import time
from datetime import datetime

HERE = os.path.dirname(os.path.realpath(__file__))
STATE = os.path.expanduser('~/.local/state/worktree-disk-sweep')
UNIT = 1024.0


def load_disk_module():
    path = os.path.join(HERE, 'worktree-disk.py')
    spec = importlib.util.spec_from_file_location('worktree_disk', path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def parse_human(text):
    m = re.match(r'([\d.]+)([GMTK])$', text)
    if not m:
        return 0
    value = float(m.group(1))
    return int(value * {'T': UNIT ** 4, 'G': UNIT ** 3, 'M': UNIT ** 2, 'K': UNIT}[m.group(2)])


def du_bytes(path):
    try:
        out = subprocess.run(['du', '-sb', path], capture_output=True, text=True, timeout=600).stdout
        return int(out.split()[0]) if out else 0
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return 0


def sweep_root(disk, root, days):
    """Dry-run gc for one root, including member-level .agent-tmp via --nested."""
    args = argparse.Namespace(root=root, days=days, nested=True, apply=False, max_gb=5)
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            disk.cmd_gc(args)
    except Exception as exc:                      # keep the sweep going
        return {'root': root, 'error': str(exc)}
    out = buf.getvalue()
    entries = []
    for line in out.splitlines():
        m = re.match(r'would rm (\S+) (\S+) \(([\d.]+)d\)', line)
        if m:
            entries.append({'name': m.group(1), 'bytes': parse_human(m.group(2)), 'age_days': float(m.group(3))})
    freed = 0
    m = re.search(r'would free (\S+)', out)
    if m:
        freed = parse_human(m.group(1))
    skipped = len(re.findall(r'^SKIP ', out, re.M))
    root_owned = 0
    m = re.search(r'root-owned leftovers: (\d+)', out)
    if m:
        root_owned = int(m.group(1))
    return {'root': root, 'freed': freed, 'entries': entries, 'skipped': skipped,
            'root_owned': root_owned, 'raw': out}


def sweep_tmp(tmp_dir, tmp_days, min_bytes):
    results = []
    now = time.time()
    try:
        names = os.listdir(tmp_dir)
    except OSError:
        return results
    for name in names:
        path = os.path.join(tmp_dir, name)
        try:
            st = os.lstat(path)
        except OSError:
            continue
        if not os.path.isdir(path) or os.path.islink(path):
            continue
        age = (now - st.st_mtime) / 86400.0
        if age < tmp_days:
            continue
        size = du_bytes(path)
        if size < min_bytes:
            continue
        results.append({'path': path, 'bytes': size, 'age_days': age})
    results.sort(key=lambda r: -r['bytes'])
    return results


def fmt(nbytes):
    return f'{nbytes / UNIT ** 3:.1f}G' if nbytes >= UNIT ** 3 else f'{nbytes / UNIT ** 2:.0f}M'


def render(roots, tmp_hits, days, tmp_days):
    lines = [f'# 磁盘扫描 {datetime.now():%Y-%m-%d %H:%M}', '',
             f'阈值：`.agent-tmp` 条目 > {days:g} 天；`/tmp` 目录 > {tmp_days:g} 天且 ≥ {fmt(1024 ** 3)} 起。', '']
    active = [r for r in roots if r.get('freed') or r.get('root_owned') or r.get('skipped')]
    active.sort(key=lambda r: -r.get('freed', 0))
    if active:
        lines += ['| 工作根 | 可回收 | 条目 | 最老 | 备注 |', '|---|---:|---:|---:|---|']
        for r in active:
            entries = r.get('entries', [])
            oldest = max((e['age_days'] for e in entries), default=0)
            notes = []
            if r.get('skipped'):
                notes.append(f"{r['skipped']} 个活动 worktree 被跳过")
            if r.get('root_owned'):
                notes.append(f"{r['root_owned']} 个 root 属主条目需 sudo")
            lines.append(f"| `{os.path.basename(r['root'])}` | {fmt(r['freed'])} | {len(entries)} | "
                         f"{oldest:.0f}d | {', '.join(notes)} |")
        lines.append('')
        lines.append(f"合计可回收：**{fmt(sum(r.get('freed', 0) for r in roots))}**")
    else:
        lines.append('没有超龄 scratch。')
    if tmp_hits:
        lines += ['', '| /tmp 目录 | 大小 | 未修改 |', '|---|---:|---:|']
        for t in tmp_hits:
            lines.append(f"| `{t['path']}` | {fmt(t['bytes'])} | {t['age_days']:.0f}d |")
    lines += ['', '只读扫描，未删除任何内容。清理：`worktree-disk.py gc <root> --days %g`（预览）→ 用户确认后 `--apply`。' % days]
    return '\n'.join(lines) + '\n'


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--roots', default=os.path.expanduser('~/develop'))
    ap.add_argument('--days', type=float, default=7)
    ap.add_argument('--tmp-days', dest='tmp_days', type=float, default=3)
    ap.add_argument('--min-gb', dest='min_gb', type=float, default=1)
    ap.add_argument('--tmp-dir', dest='tmp_dir', default='/tmp')
    ap.add_argument('--quiet', action='store_true')
    args = ap.parse_args()

    disk = load_disk_module()
    roots = []
    for name in sorted(os.listdir(args.roots)):
        root = os.path.join(args.roots, name)
        if not os.path.isdir(root) or os.path.islink(root):
            continue
        if not os.path.isdir(os.path.join(root, '.agent-tmp')):
            continue
        roots.append(sweep_root(disk, root, args.days))

    tmp_hits = sweep_tmp(args.tmp_dir, args.tmp_days, int(args.min_gb * UNIT ** 3))
    report = render(roots, tmp_hits, args.days, args.tmp_days)

    os.makedirs(STATE, exist_ok=True)
    with open(os.path.join(STATE, f'report-{datetime.now():%Y%m%d}.md'), 'w') as fh:
        fh.write(report)
    with open(os.path.join(STATE, 'latest.md'), 'w') as fh:
        fh.write(report)
    if not args.quiet:
        sys.stdout.write(report)
    return 0


if __name__ == '__main__':
    sys.exit(main())
