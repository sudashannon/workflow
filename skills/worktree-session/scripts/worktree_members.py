"""Read-only helpers for measuring and archiving registered Work members."""
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import subprocess

_SPEC = importlib.util.spec_from_file_location("worktree_registration", Path(__file__).with_name("worktree-work.py"))
_REGISTRATION = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_REGISTRATION)
LFS_POINTER_HEADER = b"version https://git-lfs.github.com/spec/v1\n"


def members(root):
    root = Path(root).expanduser()
    for name in ("SESSION.md", "work.json"):
        if (root / name).is_symlink():
            raise ValueError(f"{name} must not be a symlink")
    if not (root / "SESSION.md").is_file():
        raise ValueError("Work root must have SESSION.md")
    return _REGISTRATION.inspect(root)


def git(root, *args, timeout=45, input_data=None):
    # These commands inspect local data. Never lazy-fetch a missing Git object.
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0", GIT_ALLOW_PROTOCOL="")
    try:
        return subprocess.check_output(["git", "-c", "core.fsmonitor=false", "-C", str(root), *args],
                                       env=env, stderr=subprocess.PIPE, timeout=timeout, input=input_data)
    except subprocess.CalledProcessError as exc:
        raise ValueError(f"Git {args[0]} failed for {root} (exit {exc.returncode})") from None


def lfs_files(root):
    result = {}
    for line in git(root, "lfs", "ls-files", "--long", "--include=", "--exclude=", "HEAD").split(b"\n"):
        if not line:
            continue
        match = re.fullmatch(rb"([a-f0-9]{64}) [*-] (.+)", line)
        if not match:
            raise ValueError("Unsupported LFS path listing")
        path = os.fsdecode(match[2])
        if path in result:
            raise ValueError("Duplicate LFS path")
        result[path] = match[1].decode("ascii")
    return result


def lfs_storage(root, common):
    try:
        value = os.fsdecode(git(root, "config", "--path", "--get", "lfs.storage")).rstrip("\n")
    except ValueError:
        value = ""
    return (common / (value or "lfs") / "objects").resolve()


def tracked_files(root):
    result = {}
    for entry in git(root, "ls-files", "--stage", "-z").split(b"\0"):
        if entry:
            meta, name = entry.split(b"\t", 1)
            mode, _, stage = meta.split()
            if stage == b"0":
                result[os.fsdecode(name)] = mode
    return result


def disk_entries(root, skip=(), *, reject_mounts=False):
    device = root.stat().st_dev

    def visit(directory):
        with os.scandir(directory) as entries:
            for entry in entries:
                path = Path(entry.path)
                rel = path.relative_to(root).as_posix()
                if rel in skip:
                    continue
                try:
                    info = entry.stat(follow_symlinks=False)
                except FileNotFoundError:
                    continue
                if info.st_dev != device or (reject_mounts and stat.S_ISDIR(info.st_mode) and path.is_mount()):
                    if reject_mounts:
                        raise ValueError(f"Mounted path inside Work root: {rel}")
                    continue
                yield rel, path, info
                if stat.S_ISDIR(info.st_mode):
                    yield from visit(path)

    yield from visit(root)


def allocated(entries):
    inodes = {}
    for _, _, info in entries:
        inodes.setdefault((info.st_dev, info.st_ino), info.st_blocks * 512)
    return inodes


def disk_report(root):
    root, registered = members(root)
    member_inodes, shared_inodes, shared = {}, {}, {}
    rows = []
    for member in registered:
        path, common = Path(member["path"]), Path(member["repo"])
        tracked = tracked_files(path)
        ignored = set(os.fsdecode(git(path, "ls-files", "--others", "--ignored", "--exclude-standard", "-z")).split("\0"))
        try:
            lfs = lfs_files(path)
        except ValueError:
            lfs = None
        if lfs is not None and (any("\n" in name for name in tracked) or not lfs.keys() <= tracked.keys()):
            lfs = None
        local = {}
        categories = {"trackedBytes": 0, "ignoredBytes": 0, "untrackedBytes": 0}
        lfs_bytes = lfs_pointers = 0
        for rel, file, info in disk_entries(path, skip={".git"}):
            key = (info.st_dev, info.st_ino)
            size = info.st_blocks * 512
            if key in local:
                continue
            local[key] = size
            if stat.S_ISDIR(info.st_mode):
                continue
            if rel in tracked:
                categories["trackedBytes"] += size
                if lfs is not None and rel in lfs and stat.S_ISREG(info.st_mode):
                    if info.st_size <= 1024:
                        with file.open("rb") as stream:
                            if stream.read(len(LFS_POINTER_HEADER)) == LFS_POINTER_HEADER:
                                lfs_pointers += 1
                                continue
                    lfs_bytes += size
            elif rel in ignored:
                categories["ignoredBytes"] += size
            else:
                categories["untrackedBytes"] += size
        member_inodes.update(local)
        rows.append(dict(name=member["name"], bytes=sum(local.values()), **categories,
                         lfsBytes=lfs_bytes if lfs is not None else None,
                         lfsPointers=lfs_pointers if lfs is not None else None))
        for kind, store in (("git", (common / "objects").resolve()), ("lfs", lfs_storage(path, common))):
            if store in shared:
                continue
            store_inodes = allocated(disk_entries(store)) if store.is_dir() else {}
            shared[store] = dict(kind=kind, bytes=sum(store_inodes.values()))
            shared_inodes.update(store_inodes)
    return dict(version=1, root=str(root), members=rows, memberBytes=sum(member_inodes.values()),
                shared=list(shared.values()), sharedBytes=sum(shared_inodes.values()))

