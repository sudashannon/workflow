#!/usr/bin/env python3
"""Disk hygiene for work roots: tmp lifecycle, dedupe, dir retention, snapshots, bazel bases.

Every destructive subcommand is dry-run unless --apply is given.

  status <root>                       report .agent-tmp layout, sizes, age, root-owned count,
                                      and the Git object stores this root borrows from outside it
  members <root> [--json]            report registered Git member and shared object sizes
  gc <root> [--days N] [--max-gb N] [--nested]
                                      delete stale scratch entries (never retained/); a stale
                                      entry that is a live Git worktree is skipped with the
                                      `git worktree remove` command that owns it; --nested also
                                      cleans the .agent-tmp directories members carry
  dedupe <dir> [--min-mb N]           hardlink byte-identical files under <dir>, never across
                                      different exec bits (git tracks the exec bit, not the umask)
  prune-dirs <dir> --keep N [--match GLOB]
                                      keep N newest matching subdirs, delete the rest
  snapshot <src> <dst>                cheap snapshot via rsync --link-dest (no full copy)
  bazel [--days N]                    delete stale bazel output bases (no bazel running)
  selfcheck                           run the built-in assertions
"""

import argparse
import fnmatch
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import time

GB = 1 << 30
MB = 1 << 20


def du(path):
    """Allocated size in bytes (st_blocks), so sparse files count what they occupy."""
    total = 0
    for root, dirs, files in os.walk(path):
        for name in files:
            try:
                st = os.lstat(os.path.join(root, name))
            except OSError:
                continue
            if stat.S_ISREG(st.st_mode):
                total += st.st_blocks * 512
    return total


def human(n):
    return f"{n / GB:.2f}G" if n >= GB else f"{n / MB:.0f}M"


def root_owned_count(path):
    n = 0
    for root, dirs, files in os.walk(path):
        for name in files + dirs:
            try:
                if os.lstat(os.path.join(root, name)).st_uid == 0:
                    n += 1
            except OSError:
                pass
    return n


def entries(path):
    """Immediate children with size and mtime."""
    out = []
    if not os.path.isdir(path):
        return out
    for name in sorted(os.listdir(path)):
        full = os.path.join(path, name)
        try:
            st = os.lstat(full)
        except OSError:
            continue
        size = du(full) if (os.path.isdir(full) and not os.path.islink(full)) else st.st_blocks * 512
        out.append((name, full, size, st.st_mtime))
    return out


# ---------------------------------------------------------------- tmp lifecycle


def split_tmp(root):
    """New layout: .agent-tmp/{scratch,retained}. Legacy: flat entries are scratch."""
    tmp = os.path.join(root, '.agent-tmp')
    scratch = os.path.join(tmp, 'scratch')
    retained = os.path.join(tmp, 'retained')
    return tmp, scratch, retained


def worktree_gitdir(path):
    """The gitdir a directory's `.git` file names, or None when it is not a worktree."""
    marker = os.path.join(path, '.git')
    if not os.path.isfile(marker):
        return None
    try:
        with open(marker) as fh:
            line = fh.readline().strip()
    except OSError:
        return None
    return line.split('gitdir: ', 1)[-1] if line.startswith('gitdir: ') else None


def common_dir(gitdir):
    """The repository a worktree gitdir belongs to (worktrees/<name> -> repo, else gitdir)."""
    try:
        with open(os.path.join(gitdir, 'commondir')) as fh:
            return os.path.realpath(os.path.join(gitdir, fh.read().strip()))
    except OSError:
        pass
    if '/worktrees/' in gitdir:
        return os.path.realpath(gitdir.split('/worktrees/')[0])
    return os.path.realpath(gitdir)


def worktrees_under(path, depth=2):
    """Worktree entries at or just below `path`: [(dir, gitdir, gitdir_exists)]."""
    found = []
    base_depth = path.rstrip('/').count('/')
    for current, dirs, files in os.walk(path):
        if current.rstrip('/').count('/') - base_depth >= depth:
            dirs[:] = []
        dirs[:] = [d for d in dirs if d not in ('.git', '.repo', 'node_modules')]
        if '.git' in files:
            gitdir = worktree_gitdir(current)
            if gitdir:
                found.append((current, gitdir, os.path.isdir(gitdir)))
                dirs[:] = []
    return found


def object_bytes(common):
    """Allocated bytes of a repository's object and LFS stores (metadata walk only)."""
    total = 0
    for sub in ('objects', 'lfs'):
        store = os.path.join(common, sub)
        if os.path.isdir(store):
            total += du(store)
    return total


def external_stores(root, depth=3):
    """Git object stores this root borrows from outside itself, with worktree counts."""
    root_real = os.path.realpath(root)
    repos = {}
    base_depth = root_real.rstrip('/').count('/')
    for current, dirs, files in os.walk(root_real):
        if current.rstrip('/').count('/') - base_depth >= depth:
            dirs[:] = []
        dirs[:] = [d for d in dirs if d not in ('.git', '.repo', 'node_modules')]
        if '.git' in files:
            gitdir = worktree_gitdir(current)
            if gitdir:
                common = common_dir(gitdir)
                if not (common + '/').startswith(root_real + '/'):
                    entry = repos.setdefault(common, {'worktrees': 0, 'missing': 0})
                    entry['worktrees'] += 1
                    entry['missing'] += 0 if os.path.isdir(gitdir) else 1
    for common, entry in repos.items():
        entry['bytes'] = object_bytes(common)
    return repos


def nested_tmp_roots(root, depth=2):
    """`.agent-tmp` directories inside members: agents that ran with the member as cwd.

    They are invisible to the root's own budget, and to gc.
    """
    root_real = os.path.realpath(root)
    found = []
    base_depth = root_real.rstrip('/').count('/')
    for current, dirs, files in os.walk(root_real):
        here = current.rstrip('/').count('/') - base_depth
        if here and '.agent-tmp' in dirs:
            found.append(os.path.join(current, '.agent-tmp'))
            dirs[:] = [d for d in dirs if d != '.agent-tmp']
        if here >= depth:
            dirs[:] = []
        else:
            dirs[:] = [d for d in dirs if d not in ('.git', '.repo', 'node_modules')]
    return found


def cmd_status(args):
    root = os.path.abspath(args.root)
    tmp, scratch, retained = split_tmp(root)
    if not os.path.isdir(tmp):
        print(f"{root}: no .agent-tmp")
        for common, entry in sorted(external_stores(root).items(), key=lambda kv: -kv[1]['bytes']):
            print(f"  {human(entry['bytes']):>8s}  {entry['worktrees']:>2d} wts  {common}")
        return 0
    total = du(tmp)
    print(f"{tmp}  total {human(total)}")
    now = time.time()
    warn = False
    for name, full, size, mtime in entries(tmp):
        if name in ('scratch', 'retained'):
            age = (now - mtime) / 86400
            print(f"  {name:10s} {human(size):>8s}  mtime {age:5.1f}d")
            continue
        age = (now - mtime) / 86400
        flag = 'STALE' if age > args.days else ''
        print(f"  {name:10s} {human(size):>8s}  mtime {age:5.1f}d  (legacy scratch) {flag}")
        if age > args.days:
            warn = True
    for label, d in (('scratch', scratch), ('retained', retained)):
        for name, full, size, mtime in entries(d):
            age = (now - mtime) / 86400
            flag = 'STALE' if (label == 'scratch' and age > args.days) else ''
            print(f"  {label}/{name:24s} {human(size):>8s}  {age:5.1f}d {flag}")
            if flag:
                warn = True
    if total > args.max_gb * GB:
        print(f"  OVER BUDGET: {human(total)} > {human(args.max_gb * GB)}")
        warn = True
    else:
        print(f"  .agent-tmp budget: {human(total)} of {human(args.max_gb * GB)}")
    n = root_owned_count(tmp)
    if n:
        print(f"  root-owned entries: {n} — unremovable as {os.environ.get('USER', 'user')}; "
              f"build ran as root. Fix ownership first:\n"
              f"    sudo chown -R $(id -u):$(id -g) {tmp}")
        warn = True
    nested = nested_tmp_roots(root)
    if nested:
        nested_total = 0
        lines = []
        for d in nested:
            size = du(d)
            nested_total += size
            _t, n_scratch, n_retained = split_tmp(os.path.dirname(d))
            stale = [n for n, _f, _s, m in entries(n_scratch) if (now - m) / 86400 > args.days]
            lines.append(f"    {human(size):>8s}  {os.path.relpath(d, root)}"
                         f"{f'  ({len(stale)} stale scratch)' if stale else ''}")
            if stale:
                warn = True
        print(f"  nested .agent-tmp in members (outside the budget above): "
              f"{len(nested)} dirs, {human(nested_total)}")
        print("\n".join(lines))
        print(f"    clean with: gc <root> --nested --days {args.days:g}")
    stores = external_stores(root)
    if stores:
        borrowed = sum(entry['bytes'] for entry in stores.values())
        wts = sum(entry['worktrees'] for entry in stores.values())
        missing = sum(entry['missing'] for entry in stores.values())
        print(f"  external Git objects (outside this root, shared with other roots): "
              f"{len(stores)} repos, {wts} worktrees, {human(borrowed)}")
        for common, entry in sorted(stores.items(), key=lambda kv: -kv[1]['bytes']):
            note = f", {entry['missing']} dangling" if entry['missing'] else ''
            print(f"    {human(entry['bytes']):>8s}  {entry['worktrees']:>2d} wts{note}  {common}")
        print(f"  total for this root: {human(total + borrowed)} "
              f"(.agent-tmp {human(total)} + external objects {human(borrowed)})")
        if missing:
            print(f"  dangling worktrees: {missing} — their gitdir is gone; the directory is "
                  f"scratch, `git worktree prune` is a no-op for them")
            warn = True
    print(f"  verdict: {'NEEDS CLEANUP' if warn else 'ok'}")
    return 0


def cmd_members(args):
    sys.dont_write_bytecode = True
    from worktree_members import disk_report

    try:
        report = disk_report(args.root)
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
        print(f"Work member scan failed: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(report, ensure_ascii=True))
    else:
        for row in report["members"]:
            lfs = "unknown" if row["lfsBytes"] is None else human(row["lfsBytes"])
            print(f"{row['name']}: {human(row['bytes'])} on disk; tracked {human(row['trackedBytes'])} (LFS payloads {lfs}), "
                  f"ignored {human(row['ignoredBytes'])}, untracked {human(row['untrackedBytes'])}")
        print(f"Member total (hardlinks counted once): {human(report['memberBytes'])}")
        print(f"Shared Git and LFS object storage (separate): {human(report['sharedBytes'])}")
    return 0


def cmd_gc(args):
    root = os.path.abspath(args.root)
    tmp, scratch, retained = split_tmp(root)
    if not os.path.isdir(tmp):
        if not args.nested:
            print(f"{root}: no .agent-tmp")
            return 0
        print(f"{root}: no .agent-tmp of its own; --nested only")
    cutoff = time.time() - args.days * 86400
    targets = [(n, f, s, m) for n, f, s, m in entries(tmp) if n not in ('scratch', 'retained')]
    targets += [(f'scratch/{n}', f, s, m) for n, f, s, m in entries(scratch)]
    if args.nested:
        for nested in nested_tmp_roots(root):
            label = os.path.relpath(nested, root)
            _t, n_scratch, _r = split_tmp(os.path.dirname(nested))
            targets += [(f'{label}/{n}', f, s, m) for n, f, s, m in entries(nested)
                        if n != 'scratch']
            targets += [(f'{label}/scratch/{n}', f, s, m) for n, f, s, m in entries(n_scratch)]
    freed = 0
    skipped = []
    for name, full, size, mtime in targets:
        if mtime >= cutoff:
            continue
        live = [wt for wt in worktrees_under(full) if wt[2]]
        if live:
            for wt_path, gitdir, _ in live:
                common = common_dir(gitdir)
                skipped.append((name, full, size, wt_path, common))
            continue
        note = ' (dangling worktree: gitdir gone)' if worktrees_under(full) else ''
        if os.path.islink(full):
            note += ' (symlink: target not counted, removing the link only)'
        print(f"{'rm' if args.apply else 'would rm'} {name} {human(size)} "
              f"({(time.time() - mtime) / 86400:.1f}d){note}")
        freed += size
        if args.apply:
            if os.path.islink(full) or not os.path.isdir(full):
                os.remove(full)
            else:
                shutil.rmtree(full, ignore_errors=True)
    for name, full, size, wt_path, common in skipped:
        print(f"SKIP {name} {human(size)}: live Git worktree, plain rm leaves a stale admin entry")
        print(f"  git --git-dir={common} worktree remove --force {wt_path}")
    print(f"{'freed' if args.apply else 'would free'} {human(freed)} "
          f"(retained/ untouched: {human(du(retained))})")
    if skipped:
        print(f"skipped {len(skipped)} live worktree(s) holding {human(sum(s[2] for s in skipped))}; "
              f"remove each with the printed git command, then rerun gc")
    n = root_owned_count(tmp)
    if n:
        print(f"root-owned leftovers: {n} entries — needs sudo, e.g.\n"
              f"  sudo rm -rf {tmp}   (after copying anything under retained/)")
    return 0


# ------------------------------------------------------------------- dedupe


def sha256(path, chunk=8 * MB):
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for block in iter(lambda: fh.read(chunk), b''):
            h.update(block)
    return h.hexdigest()


def link_key(digest, mode):
    """Group byte-identical files only when their exec bit agrees.

    A hardlink shares one inode, so it shares the permission bits too. Git
    compares the exec bit but not the umask, so linking a 0644 and a 0755 copy
    turns both checkouts into a false `M` that `git diff` cannot explain.
    """
    return digest, bool(mode & 0o111)


def cmd_dedupe(args):
    base = os.path.abspath(args.directory)
    by_size = {}
    uid = os.getuid()
    for root, dirs, files in os.walk(base):
        dirs[:] = [d for d in dirs if d not in ('.repo', '.git')]
        for name in files:
            full = os.path.join(root, name)
            try:
                st = os.lstat(full)
            except OSError:
                continue
            if not stat.S_ISREG(st.st_mode) or st.st_size < args.min_mb * MB:
                continue
            by_size.setdefault(st.st_size, []).append((full, st))
    linked = 0
    freed = 0
    foreign = 0
    mode_kept = 0
    for size, items in by_size.items():
        if len(items) < 2:
            continue
        groups = {}
        for full, st in items:
            try:
                groups.setdefault(link_key(sha256(full), st.st_mode), []).append((full, st))
            except OSError as exc:
                print(f"skip {full}: {exc}")
        if len(groups) > 1:
            mode_kept += len(items) - max(len(g) for g in groups.values())
        for digest, same in groups.items():
            if len(same) < 2:
                continue
            same.sort(key=lambda x: (x[1].st_uid != uid, x[0]))
            src, src_st = same[0]
            for dst, dst_st in same[1:]:
                if (src_st.st_dev, src_st.st_ino) == (dst_st.st_dev, dst_st.st_ino):
                    continue
                if src_st.st_uid != uid or not os.access(os.path.dirname(dst), os.W_OK):
                    foreign += 1
                    continue
                print(f"{'link' if args.apply else 'would link'} {dst} -> {src} ({human(size)})")
                if args.apply:
                    tmp = dst + '.hl'
                    os.link(src, tmp)
                    os.replace(tmp, dst)
                linked += 1
                freed += size
    print(f"{'linked' if args.apply else 'would link'} {linked} files, "
          f"{human(freed)} reclaimed; skipped {foreign} non-owned (need root)")
    if mode_kept:
        print(f"kept {mode_kept} files unlinked: same bytes under a different exec bit "
              f"(linking would make git report a false mode change)")
    return 0


# -------------------------------------------------------------- dir retention


def cmd_prune_dirs(args):
    base = os.path.abspath(args.directory)
    if not os.path.isdir(base):
        print(f"{base}: not a directory")
        return 2
    cands = [(n, os.path.join(base, n), m) for n, _f, _s, m in entries(base)
             if fnmatch.fnmatch(n, args.match)]
    cands.sort(key=lambda x: x[2], reverse=True)
    keep = cands[:args.keep]
    drop = cands[args.keep:]
    print(f"{base}: {len(cands)} entries matching {args.match!r}, keeping {len(keep)}")
    for n, _f, m in keep:
        print(f"  keep {n} ({time.strftime('%Y-%m-%d', time.localtime(m))})")
    freed = 0
    for n, full, m in drop:
        size = du(full) if os.path.isdir(full) else os.lstat(full).st_blocks * 512
        freed += size
        print(f"  {'rm' if args.apply else 'would rm'} {n} {human(size)} "
              f"({time.strftime('%Y-%m-%d', time.localtime(m))})")
        if args.apply:
            shutil.rmtree(full, ignore_errors=True) if os.path.isdir(full) else os.remove(full)
    print(f"{'freed' if args.apply else 'would free'} {human(freed)}")
    return 0


# ------------------------------------------------------------------ snapshot


def cmd_snapshot(args):
    src = os.path.abspath(args.src).rstrip('/')
    dst = os.path.abspath(args.dst)
    if not os.path.isdir(src):
        print(f"{src}: not a directory")
        return 2
    if os.path.exists(dst):
        print(f"{dst}: already exists")
        return 2
    if shutil.which('rsync'):
        cmd = ['rsync', '-a', '--numeric-ids', f'--link-dest={src}', src + '/', dst + '/']
    else:
        cmd = ['cp', '-al', src, dst]
    print(' '.join(cmd))
    if not args.apply:
        print('(dry-run; pass --apply)')
        return 0
    rc = subprocess.run(cmd).returncode
    if rc == 0:
        print(f"{human(du(dst))} allocated in {dst} (unchanged files are hardlinks of {src})")
    return rc


# --------------------------------------------------------------------- bazel


def cmd_bazel(args):
    root = os.path.expanduser('~/.cache/bazel')
    if not os.path.isdir(root):
        print(f"{root}: absent")
        return 0
    if subprocess.run(['pgrep', '-x', 'bazel'], capture_output=True).returncode == 0:
        print('bazel is running; abort')
        return 1
    cutoff = time.time() - args.days * 86400
    freed = 0
    for user in sorted(os.listdir(root)):
        udir = os.path.join(root, user)
        if not os.path.isdir(udir):
            continue
        for name in sorted(os.listdir(udir)):
            if name in ('install', 'cache'):
                continue
            base = os.path.join(udir, name)
            try:
                mtime = os.path.getmtime(base)
            except OSError:
                continue
            age = (time.time() - mtime) / 86400
            if mtime >= cutoff:
                print(f"keep {user}/{name} ({age:.1f}d)")
                continue
            size = du(base)
            freed += size
            print(f"{'rm' if args.apply else 'would rm'} {user}/{name} {human(size)} ({age:.1f}d)")
            if args.apply:
                subprocess.run(['chmod', '-R', 'u+w', base], capture_output=True)
                shutil.rmtree(base, ignore_errors=True)
    print(f"{'freed' if args.apply else 'would free'} {human(freed)}")
    return 0


# ----------------------------------------------------------------- selfcheck


def selfcheck():
    import tempfile

    tmpd = tempfile.mkdtemp(prefix='wt-disk-')
    try:
        root = os.path.join(tmpd, 'root')
        scratch = os.path.join(root, '.agent-tmp', 'scratch', 'old')
        retained = os.path.join(root, '.agent-tmp', 'retained', 'keepme')
        for d in (scratch, retained):
            os.makedirs(d)
            with open(os.path.join(d, 'f.bin'), 'wb') as fh:
                fh.write(b'x' * (2 * MB))
        old = time.time() - 30 * 86400
        os.utime(scratch, (old, old))

        # gc: stale scratch goes, retained stays
        rc = cmd_gc(argparse.Namespace(root=root, days=7, apply=True, max_gb=1, nested=False))
        assert rc == 0
        assert not os.path.exists(scratch), 'stale scratch must be removed'
        assert os.path.isdir(retained), 'retained must survive gc'

        # status still succeeds on the remaining layout
        cmd_status(argparse.Namespace(root=root, days=7, max_gb=1))

        # dedupe: identical content -> one inode, different content -> untouched
        dd = os.path.join(tmpd, 'dd')
        os.makedirs(dd)
        payload = b'z' * (3 * MB)
        for name in ('a.bin', 'b.bin'):
            with open(os.path.join(dd, name), 'wb') as fh:
                fh.write(payload)
        with open(os.path.join(dd, 'c.bin'), 'wb') as fh:
            fh.write(b'other' * MB)
        cmd_dedupe(argparse.Namespace(directory=dd, min_mb=1, apply=True))
        sa, sb = os.lstat(os.path.join(dd, 'a.bin')), os.lstat(os.path.join(dd, 'b.bin'))
        sc = os.lstat(os.path.join(dd, 'c.bin'))
        assert sa.st_ino == sb.st_ino, 'identical files must share an inode'
        assert sa.st_ino != sc.st_ino, 'different files must not be linked'

        # dedupe: same bytes under a different exec bit must stay two inodes
        md = os.path.join(tmpd, 'modes')
        os.makedirs(md)
        for name, mode in (('plain.bin', 0o644), ('exec.bin', 0o755)):
            target = os.path.join(md, name)
            with open(target, 'wb') as fh:
                fh.write(payload)
            os.chmod(target, mode)
        cmd_dedupe(argparse.Namespace(directory=md, min_mb=1, apply=True))
        sp, se = os.lstat(os.path.join(md, 'plain.bin')), os.lstat(os.path.join(md, 'exec.bin'))
        assert sp.st_ino != se.st_ino, 'exec bit differs: files must not be linked'
        assert stat.S_IMODE(se.st_mode) & 0o111, 'exec file must stay executable'

        # gc: a stale live worktree is skipped, a stale dangling one is removed
        wr = os.path.join(tmpd, 'wt-root')
        tmpdir = os.path.join(wr, '.agent-tmp', 'scratch')
        live_wt = os.path.join(tmpdir, 'live')
        gone_wt = os.path.join(tmpdir, 'gone')
        os.makedirs(os.path.join(wr, '.agent-tmp', 'retained'))
        common = os.path.join(tmpd, 'bare.git')
        os.makedirs(os.path.join(tmpd, 'bare.git', 'worktrees', 'live'))
        for wt, gitdir in ((live_wt, os.path.join(common, 'worktrees', 'live')),
                           (gone_wt, os.path.join(common, 'worktrees', 'gone'))):
            os.makedirs(wt)
            with open(os.path.join(wt, '.git'), 'w') as fh:
                fh.write(f'gitdir: {gitdir}\n')
            with open(os.path.join(wt, 'f.bin'), 'wb') as fh:
                fh.write(payload)
            old = time.time() - 30 * 86400
            os.utime(wt, (old, old))
        assert common_dir(os.path.join(common, 'worktrees', 'live')) == os.path.realpath(common)
        stores = external_stores(wr)
        assert stores and list(stores.values())[0] == {'worktrees': 2, 'missing': 1, 'bytes': 0}, stores

        rc = cmd_gc(argparse.Namespace(root=wr, days=7, apply=True, max_gb=1, nested=False))
        assert rc == 0
        assert os.path.isdir(live_wt), 'a live worktree must survive gc'
        assert not os.path.exists(gone_wt), 'a dangling worktree is scratch and must go'

        # nested: a member's own .agent-tmp is reported, and cleaned only with --nested
        nr = os.path.join(tmpd, 'nested-root')
        member_tmp = os.path.join(nr, 'repos', 'm', '.agent-tmp')
        stale = os.path.join(member_tmp, 'scratch', 'old')
        keep = os.path.join(member_tmp, 'retained', 'keep')
        for d in (stale, keep):
            os.makedirs(d)
            with open(os.path.join(d, 'f.bin'), 'wb') as fh:
                fh.write(b'n' * (2 * MB))
        old = time.time() - 30 * 86400
        os.utime(stale, (old, old))
        assert nested_tmp_roots(nr) == [member_tmp], nested_tmp_roots(nr)
        cmd_gc(argparse.Namespace(root=nr, days=7, apply=True, max_gb=1, nested=False))
        assert os.path.isdir(stale), 'gc without --nested must not touch a member'
        cmd_gc(argparse.Namespace(root=nr, days=7, apply=True, max_gb=1, nested=True))
        assert not os.path.exists(stale), 'gc --nested must remove stale member scratch'
        assert os.path.isdir(keep), 'gc --nested must not touch a member retained/'

        # status: reports the object store this root borrows from outside itself
        cmd_status(argparse.Namespace(root=wr, days=7, max_gb=1))
        assert list(external_stores(wr).values())[0]['worktrees'] == 1, 'gone is no longer borrowed'

        # prune-dirs keeps the newest N by mtime
        pd = os.path.join(tmpd, 'bd')
        os.makedirs(pd)
        for i in range(4):
            d = os.path.join(pd, f'bundle-{i}')
            os.makedirs(d)
            with open(os.path.join(d, 'img'), 'wb') as fh:
                fh.write(b'q' * MB)
            ts = time.time() - i * 86400
            os.utime(d, (ts, ts))
        cmd_prune_dirs(argparse.Namespace(directory=pd, keep=2, match='bundle-*', apply=True))
        left = sorted(os.listdir(pd))
        assert left == ['bundle-0', 'bundle-1'], left
        print('selfcheck OK')
        return 0
    finally:
        subprocess.run(['chmod', '-R', 'u+w', tmpd], capture_output=True)
        shutil.rmtree(tmpd, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)

    p = sub.add_parser('status')
    p.add_argument('root')
    p.add_argument('--days', type=float, default=7)
    p.add_argument('--max-gb', dest='max_gb', type=float, default=5)
    p.set_defaults(func=cmd_status)

    p = sub.add_parser('members')
    p.add_argument('root')
    p.add_argument('--json', action='store_true')
    p.set_defaults(func=cmd_members)

    p = sub.add_parser('gc')
    p.add_argument('root')
    p.add_argument('--days', type=float, default=7)
    p.add_argument('--max-gb', dest='max_gb', type=float, default=5)
    p.add_argument('--nested', action='store_true',
                   help='also clean .agent-tmp directories inside members')
    p.add_argument('--apply', action='store_true')
    p.set_defaults(func=cmd_gc)

    p = sub.add_parser('dedupe')
    p.add_argument('directory')
    p.add_argument('--min-mb', dest='min_mb', type=float, default=64)
    p.add_argument('--apply', action='store_true')
    p.set_defaults(func=cmd_dedupe)

    p = sub.add_parser('prune-dirs')
    p.add_argument('directory')
    p.add_argument('--keep', type=int, required=True)
    p.add_argument('--match', default='*')
    p.add_argument('--apply', action='store_true')
    p.set_defaults(func=cmd_prune_dirs)

    p = sub.add_parser('snapshot')
    p.add_argument('src')
    p.add_argument('dst')
    p.add_argument('--apply', action='store_true')
    p.set_defaults(func=cmd_snapshot)

    p = sub.add_parser('bazel')
    p.add_argument('--days', type=float, default=7)
    p.add_argument('--apply', action='store_true')
    p.set_defaults(func=cmd_bazel)

    p = sub.add_parser('selfcheck')
    p.set_defaults(func=lambda _a: selfcheck())

    args = ap.parse_args()
    return args.func(args)


if __name__ == '__main__':
    sys.exit(main())
