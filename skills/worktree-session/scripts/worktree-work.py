#!/usr/bin/env python3
"""Read-only inventory for manifest-backed multi-repository work roots."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time


class Invalid(ValueError):
    pass


def git(path, *args):
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0", GIT_ALLOW_PROTOCOL="")
    p = subprocess.run(["git", "-c", "core.fsmonitor=false", "-C", str(path), *args], text=True,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    if p.returncode:
        raise Invalid(f"git {args[0]} failed for {path}: {p.stderr.strip() or 'unknown error'}")
    return p.stdout.strip()


def session_fields(path):
    text = path.read_text(errors="replace")
    def field(label):
        m = re.search(r"(?m)^\s*-\s*\*{0,2}" + re.escape(label) + r"\*{0,2}[:：]\s*(.*)$", text)
        if not m:
            return ""
        value = re.sub(r"<!--.*?-->", "", m.group(1)).strip().strip("`* ")
        return re.sub(r"\s+", " ", value)
    raw_state = field("状态")
    state = (re.match(r"[a-z]+", raw_state) or [None])[0] or "-"
    return state, field("目标"), field("当前"), field("接手者下一步")


def is_gitless(root):
    """Recognize only explicit/empty non-Git roots; never hide stray repos."""
    if (root / ".git").exists() or (root / ".git").is_symlink():
        raise Invalid("Gitless work root must not contain .git")
    repos = root / "repos"
    if repos.exists() and (not repos.is_dir() or any(repos.iterdir())):
        raise Invalid("Gitless work root has unregistered repos/ entries")
    manifest_path = root / "work.json"
    if manifest_path.exists():
        try:
            manifest = json.loads(manifest_path.read_text())
        except (OSError, json.JSONDecodeError) as e:
            raise Invalid(f"cannot read {manifest_path}: {e}")
        if manifest != {"version": 1, "members": []}:
            raise Invalid("empty Gitless work.json must be exactly version 1 with no members")
    if not (root / "SESSION.md").is_file():
        raise Invalid("Gitless work root requires SESSION.md")
    return True


def gitless_entry(root):
    session = root / "SESSION.md"
    state, goal, current, next_step = session_fields(session)
    idle = max(0, int((time.time() - session.stat().st_mtime) // 86400))
    sessions = sorted(p.name for p in root.iterdir() if p.is_file() and re.fullmatch(r"SESSION-[^/]+\.md", p.name))
    notes_dir = root / "notes"
    notes = sorted(p.name for p in notes_dir.iterdir() if p.is_file() and p.suffix == ".md") if notes_dir.is_dir() else []
    return {"name": root.name, "paths": [str(root)], "branch": "-", "kind": "gitless",
            "worktrees": 0, "idleDays": idle, "goal": goal, "current": current, "dirty": 0,
            "sessions": sessions, "notes": notes, "state": state, "mergeState": "n/a",
            "next": next_step or "按 SESSION.md 的接手者下一步继续；无需检查 Git 成员",
            "root": str(root), "members": []}


def inspect(root):
    supplied_root = Path(root).expanduser()
    if supplied_root.is_symlink():
        raise Invalid(f"work root must not be a symlink: {supplied_root}")
    root = supplied_root.resolve(strict=True)
    if not root.is_dir():
        raise Invalid(f"work root must be a directory: {root}")
    manifest_path = root / "work.json"
    if not manifest_path.exists():
        is_gitless(root)
        return root, []
    try:
        manifest = json.loads(manifest_path.read_text())
    except (OSError, json.JSONDecodeError) as e:
        raise Invalid(f"cannot read {manifest_path}: {e}")
    if not isinstance(manifest, dict) or manifest.get("version") != 1 or not isinstance(manifest.get("members"), list):
        raise Invalid("work.json must have version 1 and a members array")
    if not manifest["members"]:
        is_gitless(root)
        return root, []
    members, names = [], set()
    for item in manifest["members"]:
        if not isinstance(item, dict):
            raise Invalid("each member must be an object")
        name, rel, repo, branch = (item.get(k) for k in ("name", "path", "repo", "branch"))
        if not all(isinstance(x, str) and x for x in (name, rel, repo, branch)):
            raise Invalid("member requires non-empty name, path, repo, and branch")
        if name in names:
            raise Invalid(f"duplicate member name: {name}")
        names.add(name)
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name):
            raise Invalid(f"invalid member name: {name}")
        relpath = Path(rel)
        if relpath.is_absolute() or relpath.parts != ("repos", name):
            raise Invalid(f"member path must be repos/{name}: {rel}")
        member = root / relpath
        cursor = root
        for part in relpath.parts:
            cursor /= part
            if cursor.is_symlink():
                raise Invalid(f"member path contains symlink: {cursor}")
        member = member.resolve(strict=True)
        if not member.is_dir() or not member.is_relative_to(root / "repos"):
            raise Invalid(f"member path is outside work-root repos/: {rel}")
        top = Path(git(member, "rev-parse", "--show-toplevel")).resolve()
        common = Path(git(member, "rev-parse", "--git-common-dir"))
        common = (member / common).resolve() if not common.is_absolute() else common.resolve()
        actual_branch = git(member, "symbolic-ref", "--quiet", "--short", "HEAD")
        if top != member:
            raise Invalid(f"Git top level mismatch for {name}: {top} != {member}")
        if common != Path(repo).expanduser().resolve():
            raise Invalid(f"Git common-dir mismatch for {name}: {common} != {repo}")
        if actual_branch != branch:
            raise Invalid(f"branch mismatch for {name}: {actual_branch} != {branch}")
        head = git(member, "rev-parse", "HEAD")
        base, base_sha, mr = item.get("base"), item.get("baseSha"), item.get("mr")
        if not isinstance(base, str) or not base:
            raise Invalid(f"member requires a base ref: {name}")
        if not isinstance(base_sha, str) or not re.fullmatch(r"[0-9a-fA-F]{40}", base_sha):
            raise Invalid(f"member requires a full 40-hex baseSha: {name}")
        git(member, "cat-file", "-e", f"{base_sha}^{{commit}}")
        if mr is not None and not isinstance(mr, str):
            raise Invalid(f"invalid MR reference for {name}")
        lfs_mode = item.get("lfsMode", "normal")
        if lfs_mode not in ("normal", "review"):
            raise Invalid(f"invalid LFS checkout mode for {name}")
        record = {"name": name, "path": str(member), "repo": str(common), "branch": actual_branch,
                  "head": head, "base": base, "baseSha": base_sha, "mr": mr, "dirty": 0}
        if lfs_mode == "review":
            record["lfsMode"] = lfs_mode
        members.append(record)
    return root, members


def entry(root, members, fast=False):
    if not members:
        return gitless_entry(root)
    session = root / "SESSION.md"
    state, goal, current, _next = session_fields(session)
    idle = max(0, int((time.time() - session.stat().st_mtime) // 86400))
    for member in members:
        status = git(member["path"], "status", "--porcelain", *(["--untracked-files=no"] if fast else []))
        member["dirty"] = len(status.splitlines())
    dirty = sum(m["dirty"] for m in members)
    sessions = sorted(p.name for p in root.iterdir() if p.is_file() and re.fullmatch(r"SESSION-[^/]+\.md", p.name))
    notes_dir = root / "notes"
    notes = sorted(p.name for p in notes_dir.iterdir() if p.is_file() and p.suffix == ".md") if notes_dir.is_dir() else []
    return {"name": root.name, "paths": [str(root), *(m["path"] for m in members)],
            "branch": members[0]["branch"] if len(members) == 1 else "multi", "kind": "work",
            "worktrees": len(members), "idleDays": idle, "goal": goal, "current": current, "dirty": dirty,
            "sessions": sessions, "notes": notes, "state": state, "mergeState": "unknown",
            "next": "核对所有成员仓库、MR 终态与联合验证；此索引不授权清理",
            "root": str(root), "members": members}


def invalid_entry(root, error):
    return {"name": root.name, "root": str(root), "paths": [str(root)], "branch": "-",
            "kind": "invalid", "worktrees": 0, "idleDays": None, "goal": "", "current": "",
            "dirty": 0, "sessions": [], "notes": [], "state": "invalid", "mergeState": "unknown",
            "next": f"工作根校验失败：{error}；暂停清理并修复", "members": [], "error": str(error)}


def list_roots(parent, fast=False):
    parent = Path(parent).expanduser().resolve(strict=True)
    if not parent.is_dir():
        raise Invalid(f"not a directory: {parent}")
    def scan(root):
        try:
            return entry(*inspect(root), fast=fast)
        except (Invalid, OSError, ValueError, subprocess.SubprocessError) as e:
            return invalid_entry(root, e)

    roots = []
    for root in sorted(parent.iterdir()):
        if root.is_symlink() or not root.is_dir():
            continue
        if not (root / "SESSION.md").is_file() and not (root / "work.json").exists():
            continue
        if (root / ".git").is_file() or (root / ".git").is_dir():
            if not (root / "work.json").exists():
                continue  # 旧版平铺式 worktree，由 legacy inventory 负责
        roots.append(root)
    # Bound disk/Git pressure; executor.map preserves the sorted root order.
    with ThreadPoolExecutor(max_workers=8) as pool:
        result = list(pool.map(scan, roots))
    return result


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    listing = sub.add_parser("list")
    listing.add_argument("--root", required=True)
    listing.add_argument("--fast", action="store_true")
    verify = sub.add_parser("verify")
    verify.add_argument("root")
    args = parser.parse_args()
    try:
        if args.command == "list":
            result = list_roots(args.root, args.fast)
        else:
            result = entry(*inspect(args.root))
        print(json.dumps(result, ensure_ascii=False))
    except (Invalid, OSError, ValueError, subprocess.SubprocessError) as e:
        print(f"worktree-work: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
