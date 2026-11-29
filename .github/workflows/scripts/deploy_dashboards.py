import json
import os
from pathlib import Path

from databricks.sdk import WorkspaceClient
from databricks.sdk.service.dashboards import Dashboard
from databricks.sdk.service.workspace import ObjectType

from config import DASHBOARDS_DIR, DASHBOARDS_REMOTE_PATH, REPO_NAME

DASHBOARD_EXT = ".lvdash.json"
DATASET_CATALOG = os.environ.get("DASHBOARD_DATASET_CATALOG") or None
DATASET_SCHEMA = os.environ.get("DASHBOARD_DATASET_SCHEMA") or None
PARENT_PATH = DASHBOARDS_REMOTE_PATH


def load_dashboards() -> dict[str, str]:
    dashboards = {}
    for path in sorted(DASHBOARDS_DIR.rglob(f"*{DASHBOARD_EXT}")):
        name = path.name.removesuffix(DASHBOARD_EXT)
        if name in dashboards:
            raise RuntimeError(f"two dashboards named {name!r}: dashboard names must be unique in the repo")
        content = path.read_text(encoding="utf-8")
        json.loads(content)  # falla temprano si el export está roto
        dashboards[name] = content
    return dashboards


def find_managed(client: WorkspaceClient) -> dict[str, str]:
    # Se lee la carpeta y no lakeview.list(): list() no devuelve parent_path y no
    # encontró el dashboard que ya existía. resource_id es el id del dashboard.
    managed = {}
    for obj in client.workspace.list(PARENT_PATH):
        if obj.object_type != ObjectType.DASHBOARD:
            continue
        name = obj.path.rsplit("/", 1)[1].removesuffix(DASHBOARD_EXT)
        managed[name] = obj.resource_id
    return managed


def deploy_dashboard(client: WorkspaceClient, name: str, content: str, managed: dict[str, str]) -> None:
    if name in managed:
        dashboard_id = managed[name]
        client.lakeview.update(
            dashboard_id,
            dashboard=Dashboard(
                display_name=name,
                serialized_dashboard=content,
            ),
            dataset_catalog=DATASET_CATALOG,
            dataset_schema=DATASET_SCHEMA,
        )
        action = "updated"
    else:
        dashboard_id = client.lakeview.create(
            dashboard=Dashboard(
                display_name=name,
                parent_path=PARENT_PATH,
                serialized_dashboard=content,
            ),
            dataset_catalog=DATASET_CATALOG,
            dataset_schema=DATASET_SCHEMA,
        ).dashboard_id
        action = "created"
    client.lakeview.publish(dashboard_id, embed_credentials=False)
    print(f"{action} and published '{name}' (dashboard_id={dashboard_id})")


def delete_orphan_dashboards(client: WorkspaceClient, managed: dict[str, str], wanted: set[str]) -> None:
    for name, dashboard_id in sorted(managed.items()):
        if name in wanted:
            continue
        client.lakeview.trash(dashboard_id)
        print(f"trashed orphan dashboard '{name}' (dashboard_id={dashboard_id})")


def main() -> None:
    client = WorkspaceClient()
    dashboards = load_dashboards()
    if not dashboards:
        print(f"no dashboards found under {DASHBOARDS_DIR}")

    client.workspace.mkdirs(PARENT_PATH)
    managed = find_managed(client)

    failures = []
    for name, content in sorted(dashboards.items()):
        try:
            deploy_dashboard(client, name, content, managed)
        except Exception as exc:
            failures.append(name)
            print(f"FAILED to deploy '{name}': {exc}")

    if failures:
        raise SystemExit(f"{len(failures)} dashboard(s) failed to deploy: {', '.join(failures)}")

    delete_orphan_dashboards(client, managed, set(dashboards))
    print(f"dashboards: {len(dashboards)} in repo, {len(managed)} managed in workspace before deploy")


if __name__ == "__main__":
    main()
