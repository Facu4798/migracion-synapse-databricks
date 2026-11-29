from pathlib import Path

from databricks.sdk import WorkspaceClient
from databricks.sdk.errors import NotFound
from databricks.sdk.service.workspace import ImportFormat, ObjectType

from config import DASHBOARDS_REMOTE_PATH, REPO_ROOT, SHARED_REPO_PATH


def local_tree(repo_root: Path, shared_repo_path: str) -> dict[str, tuple[Path, bool]]:
    tree = {}
    for path in repo_root.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(repo_root)
        if rel.parts[0] == ".git" or "__pycache__" in rel.parts:
            continue
        if path.name.endswith((".dbquery.ipynb", ".lvdash.json")):
            continue
        if path.suffix == ".ipynb":
            remote = f"{shared_repo_path}/{rel.with_suffix('').as_posix()}"
        else:
            remote = f"{shared_repo_path}/{rel.as_posix()}"
        tree[remote] = (path, path.suffix == ".ipynb")
    return tree


def local_query_paths(repo_root: Path, shared_repo_path: str) -> set[str]:
    return {
        f"{shared_repo_path}/{path.relative_to(repo_root).as_posix().removesuffix('.dbquery.ipynb')}"
        for path in repo_root.rglob("*.dbquery.ipynb")
        if path.relative_to(repo_root).parts[0] != ".git"
    }


def _remove_if_wrong_type(client: WorkspaceClient, path: str, wanted: ObjectType) -> None:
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


def _is_protected(path: str) -> bool:
    return path == DASHBOARDS_REMOTE_PATH or path.startswith(DASHBOARDS_REMOTE_PATH + "/")


def _list_all(client: WorkspaceClient, path: str) -> set[str]:
    found = set()
    for obj in client.workspace.list(path):
        if obj.object_type == ObjectType.DASHBOARD:
            # Los dashboards los gestiona deploy_dashboards.py, no el espejado.
            continue
        found.add(obj.path)
        if obj.object_type == ObjectType.DIRECTORY:
            found |= _list_all(client, obj.path)
    return found


def main() -> None:
    client = WorkspaceClient()
    repo_root = REPO_ROOT
    shared_repo_path = SHARED_REPO_PATH

    tree = local_tree(repo_root, shared_repo_path)
    queries = local_query_paths(repo_root, shared_repo_path)
    dirs = set().union(*(_parent_dirs(p, shared_repo_path) for p in tree | dict.fromkeys(queries))) if tree or queries else set()

    client.workspace.mkdirs(shared_repo_path)
    for d in sorted(dirs, key=len):
        client.workspace.mkdirs(d)

    for remote, (local, notebook) in sorted(tree.items()):
        content = local.read_bytes()
        if notebook:
            _remove_if_wrong_type(client, remote, ObjectType.NOTEBOOK)
            client.workspace.upload(remote, content, format=ImportFormat.JUPYTER, overwrite=True)
        else:
            _remove_if_wrong_type(client, remote, ObjectType.FILE)
            client.workspace.upload(remote, content, format=ImportFormat.RAW, overwrite=True)
        print(f"synced {remote} ({'notebook' if notebook else 'file'})")

    expected = set(tree) | queries | dirs
    existing = _list_all(client, shared_repo_path)
    stale = sorted((p for p in existing - expected if not _is_protected(p)), key=len)
    deleted = []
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


if __name__ == "__main__":
    main()
