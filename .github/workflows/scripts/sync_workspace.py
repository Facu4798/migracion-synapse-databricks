"""Entry point for the workflow's sync job: mirror the branch into the workspace."""

from databricks.sdk import WorkspaceClient

from config import REPO_ROOT, SHARED_REPO_PATH
from workspace_sync import sync_shared_repo


def main() -> None:
    sync_shared_repo(WorkspaceClient(), REPO_ROOT, SHARED_REPO_PATH)


if __name__ == "__main__":
    main()
