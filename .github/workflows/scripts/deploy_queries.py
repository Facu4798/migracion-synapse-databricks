import json

from databricks.sdk import WorkspaceClient
from databricks.sdk.errors import BadRequest, NotFound
from databricks.sdk.service.sql import CreateQueryRequestQuery, UpdateQueryRequestQuery

from config import REPO_NAME, REPO_ROOT, SHARED_REPO_PATH

MANAGED_BY_TAG = f"managed_by={REPO_NAME}"


def local_queries() -> dict[str, dict]:
    queries = {}
    for path in REPO_ROOT.rglob("*.dbquery.ipynb"):
        rel = path.relative_to(REPO_ROOT)
        if rel.parts[0] == ".git":
            continue
        notebook = json.loads(path.read_text(encoding="utf-8"))
        options = notebook["metadata"]["application/vnd.databricks.v1+notebook"]["notebookMetadata"]["sqlQueryOptions"]
        name = rel.name.removesuffix(".dbquery.ipynb")
        if name in queries:
            raise RuntimeError(f"two queries named {name!r}: query names must be unique in the repo")
        queries[name] = {
            "remote": f"{SHARED_REPO_PATH}/{rel.as_posix().removesuffix('.dbquery.ipynb')}",
            "text": "".join(notebook["cells"][0]["source"]),
            "catalog": options.get("catalog"),
            "schema": options.get("schema"),
            "auto_limit": options.get("applyAutoLimit"),
        }
    return queries


def main() -> None:
    client = WorkspaceClient()
    queries = local_queries()
    managed = {q.display_name: q.id for q in client.queries.list() if MANAGED_BY_TAG in (q.tags or [])}

    for name, query in sorted(queries.items()):
        remote = query["remote"]
        try:
            client.workspace.get_status(remote)
            client.workspace.delete(remote)
            print(f"removed {remote} (was not a query)")
        except (NotFound, BadRequest):
            pass
        if name in managed:
            client.queries.update(
                id=managed[name],
                update_mask="query_text,catalog,schema,apply_auto_limit,tags",
                query=UpdateQueryRequestQuery(
                    query_text=query["text"],
                    catalog=query["catalog"],
                    schema=query["schema"],
                    apply_auto_limit=query["auto_limit"],
                    tags=[MANAGED_BY_TAG],
                ),
            )
            print(f"updated {remote}")
        else:
            client.workspace.mkdirs(remote.rsplit("/", 1)[0])
            client.queries.create(
                query=CreateQueryRequestQuery(
                    display_name=name,
                    parent_path=remote.rsplit("/", 1)[0],
                    query_text=query["text"],
                    catalog=query["catalog"],
                    schema=query["schema"],
                    apply_auto_limit=query["auto_limit"],
                    tags=[MANAGED_BY_TAG],
                )
            )
            print(f"created {remote}")

    for name, query_id in sorted(managed.items()):
        if name not in queries:
            client.queries.delete(id=query_id)
            print(f"deleted orphan query {name}")

    print(f"queries: {len(queries)} in repo, {len(managed)} managed in workspace")


if __name__ == "__main__":
    main()
