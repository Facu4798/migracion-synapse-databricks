"""Mirror a checked-out branch into a folder of the Databricks workspace.

The folder ends up as an exact copy of the repo: files and folders are created
or updated at any depth, and anything in the folder that is no longer in the
repo is deleted.
"""

from pathlib import Path

from databricks.sdk import WorkspaceClient
from databricks.sdk.errors import NotFound
from databricks.sdk.service.workspace import ImportFormat, ObjectType

from config import REPO_ROOT, SHARED_REPO_PATH


def _is_notebook(path: Path) -> bool:
    """Notebooks are the .ipynb files created in the workspace. Everything else is a file."""
    return path.suffix == ".ipynb"


def local_tree(repo_root: Path, shared_repo_path: str) -> dict[str, tuple[Path, bool]]:
    """Map every workspace path that should exist to (local file, is_notebook).

    Covers the whole repo except .git and __pycache__. Notebooks (.ipynb) lose their
    extension in the workspace, which is how Databricks stores notebooks. Every other
    file, including .py, keeps its name so it stays a Python file.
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
        else:
            remote = f"{shared_repo_path}/{rel.as_posix()}"
        tree[remote] = (path, _is_notebook(path))
    return tree


def _remove_if_wrong_type(client: WorkspaceClient, path: str, wanted: ObjectType) -> None:
    """Delete path if it exists as another object type (e.g. a file where a notebook goes).

    Overwriting across types fails with ResourceAlreadyExists.
    """
    try:
        status = client.workspace.get_status(path)
    except NotFound:
        return
    if status.object_type != wanted:
        client.workspace.delete(path, recursive=True)
        print(f"removed {path} (was {status.object_type.value}, needs {wanted.value})")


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

    for remote, (local, notebook) in sorted(tree.items()):
        content = local.read_bytes()
        if notebook:
            # A plain file left at this name by an earlier sync would block the import.
            _remove_if_wrong_type(client, remote, ObjectType.NOTEBOOK)
            client.workspace.upload(remote, content, format=ImportFormat.JUPYTER, overwrite=True)
        else:
            client.workspace.upload(remote, content, format=ImportFormat.RAW, overwrite=True)
        print(f"synced {remote} ({'notebook' if notebook else 'file'})")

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
