"""Mirror a checked-out branch into a folder of the Databricks workspace.

The folder ends up as an exact copy of the repo: files and folders are created
or updated at any depth, and anything in the folder that is no longer in the
repo is deleted.
"""

from pathlib import Path

from databricks.sdk import WorkspaceClient
from databricks.sdk.errors import NotFound
from databricks.sdk.service.workspace import ImportFormat, Language, ObjectType

from config import REPO_ROOT, SHARED_REPO_PATH

NOTEBOOK_HEADER = "# Databricks notebook source"


def _is_notebook(path: Path) -> bool:
    if path.suffix != ".py":
        return False
    with path.open("r", encoding="utf-8", errors="replace") as fh:
        return fh.readline().strip() == NOTEBOOK_HEADER


def local_tree(repo_root: Path, shared_repo_path: str) -> dict[str, tuple[Path, bool]]:
    """Map every workspace path that should exist to (local file, is_notebook).

    Covers the whole repo except .git and __pycache__. Python notebooks lose their
    .py suffix in the workspace, which is how Databricks stores them.
    """
    tree: dict[str, tuple[Path, bool]] = {}
    for path in repo_root.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(repo_root)
        if rel.parts[0] == ".git" or "__pycache__" in rel.parts:
            continue
        if _is_notebook(path):
            remote = f"{shared_repo_path}/{rel.with_suffix('').as_posix()}"
            tree[remote] = (path, True)
        else:
            tree[f"{shared_repo_path}/{rel.as_posix()}"] = (path, False)
    return tree


def _parent_dirs(remote_path: str, shared_repo_path: str) -> set[str]:
    dirs = set()
    parent = remote_path.rsplit("/", 1)[0]
    while parent.startswith(shared_repo_path) and parent != shared_repo_path:
        dirs.add(parent)
        parent = parent.rsplit("/", 1)[0]
    return dirs


def _list_all(client: WorkspaceClient, path: str) -> set[str]:
    """Every object under path, folders included.

    workspace.list(recursive=True) does not return folders, so walk the tree one
    level at a time and recurse into each folder found.
    """
    found: set[str] = set()
    for obj in client.workspace.list(path):
        found.add(obj.path)
        if obj.object_type == ObjectType.DIRECTORY:
            found |= _list_all(client, obj.path)
    return found


def sync_shared_repo(client: WorkspaceClient, repo_root: Path, shared_repo_path: str) -> None:
    """Make shared_repo_path an exact mirror of the checked-out branch."""
    tree = local_tree(repo_root, shared_repo_path)
    dirs = set().union(*(_parent_dirs(p, shared_repo_path) for p in tree)) if tree else set()

    client.workspace.mkdirs(shared_repo_path)
    for d in sorted(dirs, key=len):
        client.workspace.mkdirs(d)

    for remote, (local, is_notebook) in sorted(tree.items()):
        content = local.read_bytes()
        if is_notebook:
            client.workspace.upload(
                remote, content, format=ImportFormat.SOURCE, language=Language.PYTHON, overwrite=True
            )
        else:
            client.workspace.upload(remote, content, format=ImportFormat.RAW, overwrite=True)
        print(f"synced {remote}")

    expected = set(tree) | dirs
    existing = _list_all(client, shared_repo_path)
    stale = sorted(existing - expected, key=len)  # parents first, so children are covered
    deleted: list[str] = []
    for path in stale:
        if any(path.startswith(d + "/") for d in deleted):
            continue
        try:
            client.workspace.delete(path, recursive=True)
        except NotFound:
            continue
        deleted.append(path)
        print(f"deleted {path}")

    print(
        f"mirrored branch into {shared_repo_path}: {len(tree)} files, {len(dirs)} folders, "
        f"{len(deleted)} stale entries removed"
    )


def main() -> None:
    sync_shared_repo(WorkspaceClient(), REPO_ROOT, SHARED_REPO_PATH)


if __name__ == "__main__":
    main()
