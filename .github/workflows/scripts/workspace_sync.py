import json
from pathlib import Path

from databricks.sdk import WorkspaceClient
from databricks.sdk.errors import BadRequest, NotFound
from databricks.sdk.service.sql import CreateQueryRequestQuery, UpdateQueryRequestQuery
from databricks.sdk.service.workspace import ImportFormat, ObjectType

from config import REPO_ROOT, SHARED_REPO_PATH


def local_tree(repo_root: Path, shared_repo_path: str) -> dict[str, tuple[Path, bool]]:
    tree = {}
    for path in repo_root.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(repo_root)
        if rel.parts[0] == ".git" or "__pycache__" in rel.parts:
            continue
        if path.name.endswith(".dbquery.ipynb"):
            continue
        if path.suffix == ".ipynb":
            remote = f"{shared_repo_path}/{rel.with_suffix('').as_posix()}"
        else:
            remote = f"{shared_repo_path}/{rel.as_posix()}"
        tree[remote] = (path, path.suffix == ".ipynb")
    return tree


def local_queries(repo_root: Path, shared_repo_path: str) -> dict[str, dict]:
    queries = {}
    for path in repo_root.rglob("*.dbquery.ipynb"):
        rel = path.relative_to(repo_root)
        if rel.parts[0] == ".git":
            continue
        notebook = json.loads(path.read_text(encoding="utf-8"))
        options = notebook["metadata"]["application/vnd.databricks.v1+notebook"]["notebookMetadata"]["sqlQueryOptions"]
        remote = f"{shared_repo_path}/{rel.as_posix().removesuffix('.dbquery.ipynb')}"
        queries[remote] = {
            "name": rel.name.removesuffix(".dbquery.ipynb"),
            "parent": remote.rsplit("/", 1)[0],
            "text": "".join(notebook["cells"][0]["source"]),
            "catalog": options.get("catalog"),
            "schema": options.get("schema"),
            "auto_limit": options.get("applyAutoLimit"),
        }
    return queries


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


def _list_all(client: WorkspaceClient, path: str) -> set[str]:
    found = set()
    for obj in client.workspace.list(path):
        found.add(obj.path)
        if obj.object_type == ObjectType.DIRECTORY:
            found |= _list_all(client, obj.path)
    return found


def main() -> None:
    client = WorkspaceClient()
    repo_root = REPO_ROOT
    shared_repo_path = SHARED_REPO_PATH

    tree = local_tree(repo_root, shared_repo_path)
    queries = local_queries(repo_root, shared_repo_path)
    dirs = set().union(*(_parent_dirs(p, shared_repo_path) for p in {**tree, **queries})) if tree or queries else set()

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

    for remote, query in sorted(queries.items()):
        query_id = None
        try:
            client.workspace.get_status(remote)
            client.workspace.delete(remote)
        except NotFound:
            pass
        except BadRequest:
            query_id = next(
                (q.id for q in client.queries.list() if q.display_name == query["name"]),
                None,
            )
        if query_id:
            client.queries.update(
                id=query_id,
                update_mask="query_text,catalog,schema,apply_auto_limit",
                query=UpdateQueryRequestQuery(
                    query_text=query["text"],
                    catalog=query["catalog"],
                    schema=query["schema"],
                    apply_auto_limit=query["auto_limit"],
                ),
            )
            print(f"synced {remote} (query updated)")
        else:
            client.queries.create(
                query=CreateQueryRequestQuery(
                    display_name=query["name"],
                    parent_path=query["parent"],
                    query_text=query["text"],
                    catalog=query["catalog"],
                    schema=query["schema"],
                    apply_auto_limit=query["auto_limit"],
                )
            )
            print(f"synced {remote} (query created)")

    expected = set(tree) | set(queries) | dirs
    existing = _list_all(client, shared_repo_path)
    stale = sorted(existing - expected, key=len)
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
        f"mirrored branch into {shared_repo_path}: {len(tree)} files, {len(queries)} queries, {len(dirs)} folders, "
        f"{len(deleted)} stale entries removed"
    )


if __name__ == "__main__":
    main()
