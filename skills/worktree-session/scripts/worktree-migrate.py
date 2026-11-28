#!/usr/bin/env python3
"""Plan or move one legacy linked worktree into a standalone work root.

Git writes require explicit per-repository approval before invoking `apply`.
The new root uses `<old-name>-work` so one Git worktree move suffices; the old
path is never reused or removed by this program.
"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time


def run(*args, cwd=None):
    p = subprocess.run(args, cwd=cwd, text=True, capture_output=True)
    if p.returncode:
        raise RuntimeError(f"{' '.join(map(str, args))}: {p.stderr.strip() or p.stdout.strip()}")
    return p.stdout.strip()


def git(path, *args):
    return run('git', '-C', str(path), *args)


def parse_old(session, path):
    text = session.read_text(errors='replace')
    match = re.search(r'(?m)^-\s*分支[:：].*?(?:基线|共同祖先|rebase 到)\s*`?([^`\s@（）;；]+)`?\s*@\s*`?([0-9a-fA-F]{7,40})', text)
    if not match:
        raise RuntimeError(f'cannot identify recorded base ref and snapshot in {session}')
    base, abbrev = match.groups()
    base_sha = git(path, 'rev-parse', '--verify', f'{abbrev}^{{commit}}')
    def field(label):
        found = re.search(r'(?m)^-\s*\*{0,2}' + re.escape(label) + r'\*{0,2}[:：]\s*(.*)$', text)
        return re.sub(r'<!--.*', '', found.group(1)).strip().strip('`* ') if found else ''
    state_match = re.match('[a-z]+', field('状态'))
    mr_line = field('目标 MR')
    if not mr_line:
        current_mr = re.search(r'(?m)^-.*(?:本轮新 MR|当前 MR).*$', text)
        mr_line = current_mr.group(0) if current_mr else ''
    mr_match = re.search(r'https?://[^\s>)]+', mr_line)
    return dict(base=base, baseSha=base_sha, state=state_match.group() if state_match else '-',
                goal=field('目标'), current=field('当前'), unresolved=field('未决'),
                blocked=field('阻塞'), mr=mr_match.group() if mr_match else None, original=text)


def holders(path):
    """CWD and open file handles in the old tree; fail closed for visible holders."""
    found = set()
    prefix = str(path) + os.sep
    for proc in Path('/proc').iterdir():
        if not proc.name.isdigit():
            continue
        try:
            if proc.stat().st_uid != os.getuid():
                continue
            cwd = os.readlink(proc / 'cwd')
            if cwd == str(path) or cwd.startswith(prefix):
                found.add(int(proc.name))
            for fd in (proc / 'fd').iterdir():
                try:
                    target = os.readlink(fd)
                    if target == str(path) or target.startswith(prefix):
                        found.add(int(proc.name))
                except OSError:
                    pass
        except (OSError, PermissionError):
            pass
    return sorted(found)

def holder_details(pids):
    # Process names, not cmdlines: arguments may contain secrets.
    details = []
    for pid in pids:
        proc = Path('/proc') / str(pid)
        try:
            details.append({'pid': pid, 'name': (proc / 'comm').read_text().strip(),
                            'cwd': os.readlink(proc / 'cwd')})
        except OSError:
            details.append({'pid': pid, 'name': 'exited', 'cwd': ''})
    return details


def aliases(path, parent):
    found = []
    prefix = str(path) + os.sep
    for candidate in parent.iterdir():
        if candidate.is_symlink():
            points = os.path.realpath(candidate)
            if points == str(path) or points.startswith(prefix):
                found.append(str(candidate))
        elif candidate.is_dir() and candidate != path:
            try:
                for child in candidate.iterdir():
                    if child.is_symlink():
                        points = os.path.realpath(child)
                        if points == str(path) or points.startswith(prefix):
                            found.append(str(child))
            except OSError:
                pass
    return found


def preflight(old, member, root_base):
    supplied = Path(old).expanduser()
    if supplied.is_symlink():
        raise RuntimeError(f'source is a symlink: {supplied}')
    old = supplied.resolve(strict=True)
    root_base = Path(root_base).expanduser().resolve(strict=True)
    if old.parent != root_base or not (old / '.git').is_file():
        raise RuntimeError('source must be a direct-child linked worktree under WORK_ROOT_BASE')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', member):
        raise RuntimeError('invalid member name')
    session = old / 'SESSION.md'
    if not session.is_file() or (old / 'work.json').exists():
        raise RuntimeError('source must have a legacy SESSION.md and no work.json')
    if Path(git(old, 'rev-parse', '--show-toplevel')).resolve() != old:
        raise RuntimeError('source is not its own Git top-level')
    common = Path(git(old, 'rev-parse', '--git-common-dir'))
    common = (common if common.is_absolute() else old / common).resolve()
    branch = git(old, 'symbolic-ref', '--quiet', '--short', 'HEAD')
    head = git(old, 'rev-parse', 'HEAD')
    status = git(old, 'status', '--porcelain')
    if git(old, 'submodule', 'status', '--recursive'):
        raise RuntimeError('worktree contains submodules; git worktree move may not support them')
    info = parse_old(session, old)
    destination = root_base / f'{old.name}-work'
    if destination.exists() or destination.is_symlink():
        raise RuntimeError(f'destination already exists: {destination}')
    if (old / 'notes/legacy-session.md').exists():
        raise RuntimeError('notes/legacy-session.md already exists; would overwrite user data')
    pids = holders(old)
    return dict(old=str(old), root=str(destination), member=member, memberPath=str(destination / 'repos' / member),
                repo=str(common), branch=branch, head=head, dirty=len(status.splitlines()), status=status,
                base=info['base'], baseSha=info['baseSha'], mr=info['mr'], state=info['state'],
                holders=pids, holderDetails=holder_details(pids), aliases=aliases(old, root_base), legacy=info)


def assert_disposable_base_outside(root_base):
    configured = json.loads(run('omp', 'config', 'get', 'worktree.base', '--json')).get('value') or str(Path.home() / '.omp/wt')
    candidates = [configured]
    override = os.environ.get('OMP_WORKTREE_DIR')
    if override:
        if not Path(override).expanduser().is_absolute():
            raise RuntimeError(f'OMP_WORKTREE_DIR must be absolute: {override}')
        candidates.append(override)
    for candidate in candidates:
        base = Path(candidate).expanduser().resolve()
        if root_base == base or root_base.is_relative_to(base):
            raise RuntimeError(f'OMP worktree.base ({base}) still covers work roots ({root_base}); migrate base first')


def apply(plan, root_base, archive_root=None, confirmed_idle=False, state_override=None,
          alias_container=None, include_build_harness=False):
    assert_disposable_base_outside(root_base)
    if not confirmed_idle:
        raise RuntimeError('explicit --confirmed-idle required after user has quiesced ALL sessions/services using this worktree')
    old, root, member = (Path(plan[k]) for k in ('old', 'root', 'memberPath'))
    alias_source = None
    alias_targets = {}
    build_inode = None
    if alias_container:
        supplied = Path(alias_container).expanduser()
        if supplied.is_symlink():
            raise RuntimeError(f'alias container is a symlink: {supplied}')
        alias_source = supplied.resolve(strict=True)
        if alias_source.parent != root_base or alias_source == old:
            raise RuntimeError('alias container must be a distinct direct child of WORK_ROOT_BASE')
        paths = list(alias_source.iterdir())
        names = {p.name for p in paths}
        expected = {'app', 'output', 'toolchain'} | ({'build'} if include_build_harness else set())
        if names != expected:
            raise RuntimeError(f'alias entries {sorted(names)} differ from explicitly approved {sorted(expected)}')
        if not all((alias_source / name).is_symlink() for name in ('app', 'output', 'toolchain')):
            raise RuntimeError('app/output/toolchain must remain symlinks')
        if include_build_harness:
            build = alias_source / 'build'
            if build.is_symlink() or not build.is_dir() or any(build.rglob('.git')):
                raise RuntimeError('build harness must be a real non-Git directory')
            build_inode = build.stat().st_ino
        if plan['aliases'] != [str(alias_source / 'app')] or os.path.realpath(alias_source / 'app') != str(old):
            raise RuntimeError(f'alias set differs from approved app alias: {plan["aliases"]}')
        for name in ('output', 'toolchain'):
            if not (alias_source / name).readlink().is_absolute():
                raise RuntimeError(f'{name} alias must be absolute before relocating its container')
            target = (alias_source / name).resolve(strict=True)
            if target == old or target.is_relative_to(old):
                raise RuntimeError(f'{name} points inside moving worktree; manual review required')
            alias_targets[name] = target
        if holders(alias_source):
            raise RuntimeError(f'alias container is still in use: {alias_source}')
    elif plan['aliases']:
        raise RuntimeError(f'refusing aliased worktree: {plan["aliases"]}')
    if plan['holders']:
        raise RuntimeError(f'refusing held worktree: {plan["holderDetails"]}')
    valid_states = {'active', 'paused', 'delivered', 'merged', 'abandoned'}
    state = plan['state']
    if state not in valid_states:
        if state_override not in valid_states:
            raise RuntimeError(f'undeclared state {state!r}; pass an explicitly approved --state')
        state = state_override
    elif state_override and state_override != state:
        raise RuntimeError('state override conflicts with existing SESSION.md; resolve before migration')
    # Source and destination were checked above; the archive must be outside both.
    if archive_root:
        archive_root = Path(archive_root).expanduser().resolve()
        if archive_root == root_base or archive_root.is_relative_to(root_base):
            raise RuntimeError(f'archive destination must be outside WORK_ROOT_BASE: {archive_root}')
    # Archive the legacy session before changing any Git worktree path.
    archive = Path(__file__).with_name('worktree-archive.sh')
    archived = run('bash', str(archive), str(old), *([str(archive_root)] if archive_root else []))
    print(archived, flush=True)
    if 'verify:      OK' not in archived:
        raise RuntimeError('legacy archive did not report verify: OK')
    moved = False
    alias_moved = None
    try:
        # Publish the new index before moving anything out of the old tree.
        # If the move or metadata promotion fails, /work-list still shows this root
        # as invalid/partial instead of silently losing the work.
        (root / 'repos').mkdir(parents=True)
        (root / 'notes').mkdir()
        (root / 'notes/legacy-session.md').write_text(plan['legacy']['original'])
        payload = {'version': 1, 'members': [{
            'name': plan['member'], 'path': f'repos/{plan["member"]}', 'repo': plan['repo'],
            'branch': plan['branch'], 'base': plan['base'], 'baseSha': plan['baseSha'], 'mr': plan['mr']
        }]}
        temporary = root / '.work.json.tmp'
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + '\n')
        temporary.replace(root / 'work.json')
        info = plan['legacy']
        (root / 'SESSION.md').write_text(
            f'# SESSION — {old.name}\n\n## 定位\n\n- **状态**: `{state}`\n'
            f'- **最近更新**: {time.strftime("%Y-%m-%d %H:%M")}\n- **工作根**: {root}\n'
            f'- 成员清单: `work.json`（{plan["member"]}）\n\n## 目标与进度\n\n'
            f'- 目标: {info["goal"] or "（见迁移前索引）"}\n- 当前: {info["current"] or "（见迁移前索引）"}\n'
            f'- 未决: {info["unresolved"] or "无"}\n- 阻塞: {info["blocked"] or "无"}\n'
            '- 迁移前完整索引: `notes/legacy-session.md`（原文保留，不覆盖原日志）\n')
        run('git', '--git-dir', plan['repo'], 'worktree', 'move', str(old), str(member))
        moved = True
        if git(member, 'rev-parse', 'HEAD') != plan['head'] or git(member, 'status', '--porcelain') != plan['status']:
            raise RuntimeError('Git HEAD/status changed during worktree move')
        for path in member.glob('SESSION-*.md'):
            path.rename(root / path.name)
        if (member / '.agent-tmp').exists():
            (member / '.agent-tmp').rename(root / '.agent-tmp')
        if (member / 'notes').is_dir():
            for path in (member / 'notes').iterdir():
                target = root / 'notes' / path.name
                if target.exists():
                    raise RuntimeError(f'note target exists: {target}')
                path.rename(target)
            (member / 'notes').rmdir()
        if (member / 'SESSION.md').read_text(errors='replace') != info['original']:
            raise RuntimeError('legacy index changed during migration; keep both copies for repair')
        (member / 'SESSION.md').unlink()
        if alias_source:
            alias_target = root / '.agent-tmp' / 'build-app-verify'
            alias_target.parent.mkdir(exist_ok=True)
            if alias_target.exists():
                raise RuntimeError(f'alias target already exists: {alias_target}')
            alias_source.rename(alias_target)
            alias_moved = alias_target
            replacement = alias_target / '.app-new'
            replacement.symlink_to(member)
            replacement.replace(alias_target / 'app')
            if (alias_target / 'app').resolve() != member:
                raise RuntimeError('migrated app alias does not resolve to member worktree')
            for name, expected_target in alias_targets.items():
                if (alias_target / name).resolve(strict=True) != expected_target:
                    raise RuntimeError(f'migrated {name} alias target changed')
            if build_inode is not None and (alias_target / 'build').stat().st_ino != build_inode:
                raise RuntimeError('build harness inode changed during relocation')
            with (root / 'SESSION.md').open('a') as session:
                contents = '{app,output,toolchain,build}' if build_inode is not None else '{app,output,toolchain}'
                session.write(f'- 构建别名: `.agent-tmp/build-app-verify/{contents}`（app 指向 repos/app）\n')
        verified = run('python3', str(Path(__file__).with_name('worktree-work.py')), 'verify', str(root))
        result = json.loads(verified)
        if result['worktrees'] != 1 or result['members'][0]['head'] != plan['head']:
            raise RuntimeError('new work manifest verification failed')
        print(json.dumps({'root': str(root), 'member': str(member), 'head': plan['head'],
                          'archive': archived.split('archived to: ')[-1].splitlines()[0]}, ensure_ascii=False))
    except Exception:
        print(f'MIGRATION INCOMPLETE: old={old} new={member} moved={moved} alias_moved={alias_moved}. Archive verified; preserve all paths, do not delete or retry blindly.', file=sys.stderr)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('plan', 'apply'))
    parser.add_argument('old')
    parser.add_argument('--member', required=True)
    parser.add_argument('--root-base', default=os.environ.get('WORK_ROOT_BASE', str(Path.home() / 'develop')))
    parser.add_argument('--archive-root', help='archive destination base for disposable fixtures or controlled migrations')
    parser.add_argument('--confirmed-idle', action='store_true', help='operator attests other sessions/services have stopped using the path')
    parser.add_argument('--state', choices=('active', 'paused', 'delivered', 'merged', 'abandoned'))
    parser.add_argument('--alias-container', help='approved top-level build alias folder to move into root .agent-tmp')
    parser.add_argument('--include-build-harness', action='store_true', help='explicitly approved relocation of real build/ directory alongside aliases')
    args = parser.parse_args()
    try:
        root_base = Path(args.root_base).expanduser().resolve(strict=True)
        plan = preflight(args.old, args.member, root_base)
        public = {k: v for k, v in plan.items() if k != 'legacy' and k != 'status'}
        print(json.dumps(public, ensure_ascii=False))
        if args.action == 'apply':
            apply(plan, root_base, args.archive_root, args.confirmed_idle, args.state,
                  args.alias_container, args.include_build_harness)
    except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as e:
        print(f'worktree-migrate: {e}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
