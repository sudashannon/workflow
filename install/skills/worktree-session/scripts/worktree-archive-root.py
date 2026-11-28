#!/usr/bin/env python3
"""Verified Work root archive. Creating and verifying an archive never removes a member."""
import argparse
import hashlib
import json
import os
import re
from pathlib import Path
import stat
import subprocess
import sys
import tarfile

sys.dont_write_bytecode = True
from worktree_members import LFS_POINTER_HEADER, disk_entries, git, lfs_files, lfs_storage, members, tracked_files


def file_digest(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def clean(path, head):
    if git(path, "rev-parse", "HEAD").strip().decode("ascii") != head:
        raise ValueError(f"Member HEAD changed: {path}")
    flags = git(path, "ls-files", "-v", "-z")
    if any(line[:1].islower() or line.startswith(b"S ") for line in flags.split(b"\0")):
        raise ValueError(f"Cannot omit a checkout with assume-unchanged or sparse entries: {path}")
    if git(path, "status", "--porcelain=v1", "-z", "--untracked-files=all", "--ignore-submodules=none"):
        raise ValueError(f"Member must be clean, including untracked files: {path}")


def check_source(member, checked):
    common = Path(member["repo"])
    head = member["head"]
    if not re.fullmatch(r"[0-9a-f]{40}", head):
        raise ValueError("Invalid reconstruction commit")
    git(common, "merge-base", "--is-ancestor", head, "refs/heads/" + member["branch"])
    git(common, "cat-file", "-e", member["baseSha"] + "^{commit}")
    entries = git(common, "ls-tree", "-r", "-z", head)
    blobs = set()
    for entry in entries.split(b"\0"):
        if not entry:
            continue
        mode, kind, oid = entry.split(b"\t", 1)[0].split()
        if kind != b"blob":
            raise ValueError("Reconstructable archives do not support submodule members")
        blobs.add(oid)
    batch = git(common, "cat-file", "--batch-check=%(objecttype)", input_data=b"\n".join(blobs) + b"\n") if blobs else b""
    if batch.splitlines() != [b"blob"] * len(blobs):
        raise ValueError(f"Some Git blobs are unavailable for {member['name']}")
    store = Path(member["lfsStore"])
    for oid in sorted(set(member["lfsPayloads"].values())):
        if not re.fullmatch(r"[0-9a-f]{64}", oid):
            raise ValueError("Invalid LFS object ID")
        cache = store / oid[:2] / oid[2:4] / oid
        if cache in checked:
            continue
        if not cache.is_file() or cache.is_symlink() or file_digest(cache) != oid:
            raise ValueError(f"Missing or invalid local LFS object for {member['name']}: {oid}")
        checked.add(cache)


def rebuild_record(root, entry, checked):
    path = Path(entry["path"])
    clean(path, entry["head"])
    tracked = tracked_files(path)
    lfs = lfs_files(path) if tracked else {}
    if any("\n" in name for name in tracked) or not lfs.keys() <= tracked.keys():
        raise ValueError(f"Cannot verify LFS paths for {entry['name']}")
    for name, mode in tracked.items():
        file = path / name
        if mode == b"160000" or not os.path.lexists(file):
            raise ValueError(f"Submodule or incomplete checkout: {entry['name']}/{name}")
    payloads = {}
    for name, oid in lfs.items():
        file = path / name
        if not stat.S_ISREG(file.lstat().st_mode):
            raise ValueError(f"LFS path is not a regular file: {name}")
        if file.stat().st_size <= 1024:
            with file.open("rb") as stream:
                if stream.read(len(LFS_POINTER_HEADER)) == LFS_POINTER_HEADER:
                    continue
        payloads[name] = oid
    ignored = os.fsdecode(git(path, "ls-files", "--others", "--ignored", "--exclude-standard", "-z"))
    ignored_paths = sorted(set(ignored.rstrip("\0").split("\0"))) if ignored else []
    record = dict(name=entry["name"], path=path.relative_to(root).as_posix(), repo=entry["repo"],
                  branch=entry["branch"], head=entry["head"], baseSha=entry["baseSha"],
                  lfsStore=str(lfs_storage(path, Path(entry["repo"]))), lfsPayloads=payloads,
                  ignoredEntries=len(ignored_paths), ignoredPaths=ignored_paths)
    common = Path(entry["repo"])
    sources = {common, (common / "objects").resolve(), Path(record["lfsStore"])}
    for line in git(common, "count-objects", "-v").splitlines():
        if line.startswith(b"alternate: "):
            alternate = os.fsdecode(line[len(b"alternate: "):])
            if not alternate.startswith("/"):
                raise ValueError("Cannot verify Git alternate object directory")
            sources.add(Path(alternate).resolve())
    if any(source.is_relative_to(root) for source in sources):
        raise ValueError("Git and LFS objects must be stored outside the Work root for this archive mode")
    check_source(record, checked)
    skip = {f"{record['path']}/{name}" for name in tracked}
    skip.add(f"{record['path']}/.git")
    return record, skip


def inventory(root, skip):
    result = {}
    for rel, path, info in disk_entries(root, skip=skip, reject_mounts=True):
        mode = info.st_mode
        if not (stat.S_ISREG(mode) or stat.S_ISDIR(mode) or stat.S_ISLNK(mode)):
            raise ValueError(f"Unsupported archive entry: {rel}")
        result[rel] = (info.st_dev, info.st_ino, mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    return result


def compare_archive(root, archive, before):
    subprocess.run(["tar", "--compare", "--file", str(archive), "--directory", str(root)], check=True)
    links = {}
    with tarfile.open(archive, "r:") as stream:
        for item in stream:
            key = item.name.rstrip("/")
            if key not in before:
                raise ValueError(f"Unexpected archive path: {key}")
            dev, inode, mode, *_ = before[key]
            if stat.S_ISREG(mode):
                first = links.setdefault((dev, inode), key)
                if first != key and (not item.islnk() or item.linkname != first):
                    raise ValueError(f"Hard link was not preserved: {key}")
            yield key


def create(args):
    root, registered = members(args.root)
    destination = Path(args.destination).expanduser().resolve()
    work_base = Path(os.environ.get("WORK_ROOT_BASE", str(Path.home() / "develop"))).expanduser().resolve()
    omp_base = Path(os.environ.get("OMP_WORKTREE_DIR", str(Path.home() / ".omp/wt"))).expanduser().resolve()
    if any(destination.is_relative_to(path) for path in (root, work_base, omp_base)):
        raise ValueError("Archive destination must be outside the Work root and disposable worktree directories")
    wanted = set(args.rebuild_member)
    if not wanted <= {entry["name"] for entry in registered}:
        raise ValueError("Unknown member in --rebuild-member")
    if wanted and not args.confirmed_idle:
        raise ValueError("Use --confirmed-idle only after quiescing all consumers of the selected members")
    skip = {".agent-tmp/scratch"} if args.exclude_scratch else set()
    rebuilt, checked = [], set()
    for entry in registered:
        if entry["name"] in wanted:
            record, omitted = rebuild_record(root, entry, checked)
            rebuilt.append(record)
            skip.update(omitted)
    before = inventory(root, skip)
    for record in rebuilt:
        if any(f"{record['path']}/{name}" not in before for name in record["ignoredPaths"]):
            raise ValueError(f"Ignored files changed before archive: {record['name']}")
    destination.mkdir(mode=0o700)
    partial = destination / "work.tar.part"
    subprocess.run(["tar", "--create", "--format=pax", "--file", str(partial), "--directory", str(root),
                    "--no-recursion", "--null", "--verbatim-files-from", "--files-from=-"],
                   input=b"".join(os.fsencode(name) + b"\0" for name in sorted(before)), check=True)
    archived_paths = list(compare_archive(root, partial, before))
    if len(archived_paths) != len(before) or set(archived_paths) != before.keys() or inventory(root, skip) != before:
        raise ValueError("Work files changed during archive creation, or the archive is incomplete")
    for record in rebuilt:
        clean(root / record["path"], record["head"])
    manifest = dict(version=1, root=str(root), files=len(before), excludedScratch=args.exclude_scratch,
                    rebuiltMembers=rebuilt, archiveSha256=file_digest(partial))
    partial.rename(destination / "work.tar")
    metadata = destination / "archive.json"
    metadata.write_text(json.dumps(manifest, ensure_ascii=True, indent=2) + "\n")
    (destination / "archive.json.sha256").write_text(file_digest(metadata) + "\n")
    print(f"Verified Work archive: {destination}")
    for record in rebuilt:
        print(f"  {record['name']}: {record['head']}, {len(record['lfsPayloads'])} expanded LFS paths, "
              f"{record['ignoredEntries']} ignored entries preserved in the archive")


def verify(args):
    destination = Path(args.archive).expanduser().resolve(strict=True)
    metadata = destination / "archive.json"
    if file_digest(metadata) != (destination / "archive.json.sha256").read_text().strip():
        raise ValueError("Archive metadata checksum does not match")
    manifest = json.loads(metadata.read_text())
    if manifest.get("version") != 1 or file_digest(destination / "work.tar") != manifest["archiveSha256"]:
        raise ValueError("Archive digest does not match archive.json")
    checked = set()
    for record in manifest["rebuiltMembers"]:
        check_source(record, checked)
    print(f"Verified archive and reconstruction sources: {destination}")
    for record in manifest["rebuiltMembers"]:
        print(f"  {record['path']}: branch {record['branch']}, restore commit {record['head']}; "
              f"{len(record['lfsPayloads'])} LFS payload paths listed in archive.json")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    writer = commands.add_parser("create")
    writer.add_argument("root")
    writer.add_argument("destination")
    writer.add_argument("--rebuild-member", action="append", default=[], metavar="NAME")
    writer.add_argument("--confirmed-idle", action="store_true")
    writer.add_argument("--exclude-scratch", action="store_true")
    writer.set_defaults(run=create)
    reader = commands.add_parser("verify")
    reader.add_argument("archive")
    reader.set_defaults(run=verify)
    args = parser.parse_args()
    try:
        args.run(args)
    except (OSError, ValueError, RuntimeError, KeyError, subprocess.SubprocessError) as exc:
        print(f"Work archive failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
