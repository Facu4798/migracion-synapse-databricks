import json
import os
from pathlib import Path

from databricks.sdk import WorkspaceClient
from databricks.sdk.errors import NotFound
from databricks.sdk.service.workspace import ImportFormat, Language, ObjectType

REPO_ROOT = Path(__file__).resolve().parents[2]
JOBS_DIR = REPO_ROOT / "jobs"

# Path of the repo in the Databricks workspace. The repo name is taken from the
# GitHub repository running the workflow (GITHUB_REPOSITORY="owner/name", set
# automatically by GitHub Actions), so nothing has to be configured per project.
SHARED_REPO_BASE = "/Workspace/Shared"
_GITHUB_REPOSITORY = os.environ.get("GITHUB_REPOSITORY", "")
if "/" not in _GITHUB_REPOSITORY:
    raise RuntimeError("GITHUB_REPOSITORY is not set (expected 'owner/repo'); run from GitHub Actions")
REPO_NAME = _GITHUB_REPOSITORY.split("/", 1)[1]
SHARED_REPO_PATH = f"{SHARED_REPO_BASE}/{REPO_NAME}"

NOTEBOOK_HEADER = "# Databricks notebook source"
MANAGED_BY_TAG = "managed_by"


def correct_path(p: str) -> str:
    marker = f"{REPO_NAME}/"
    if marker not in p:
        raise ValueError(
            f"expected job path {p!r} to contain {marker!r} "
            f"(derived from SHARED_REPO_PATH={SHARED_REPO_PATH!r})"
        )
    return f"{SHARED_REPO_PATH}/{p.split(marker, 1)[1]}"


def find_existing_job(client: WorkspaceClient, job_name: str):
    """Return the job whose settings name is exactly job_name, or None."""
    matches = [
        j for j in client.jobs.list(name=job_name) if j.settings and j.settings.name == job_name
    ]
    if len(matches) > 1:
        ids = ", ".join(str(j.job_id) for j in matches)
        raise RuntimeError(f"more than one job named {job_name!r} (job_ids={ids}); fix manually")
    return matches[0] if matches else None


def load_job_spec(job_path: Path) -> dict:
    spec = json.loads(job_path.read_text())
    if not spec.get("name"):
        raise ValueError(f"{job_path.name} has no 'name' field")
    return spec


def deploy_job(client: WorkspaceClient, job_path: Path, spec: dict) -> None:
    job_name = spec["name"]
    # Marks the job as owned by this repo, so the orphan cleanup only touches
    # jobs this repo created and never jobs created by hand or by other repos.
    spec.setdefault("tags", {})[MANAGED_BY_TAG] = REPO_NAME

    for task in spec.get("tasks", []):
        notebook_task = task.get("notebook_task")
        if notebook_task and "notebook_path" in notebook_task:
            notebook_task["notebook_path"] = correct_path(notebook_task["notebook_path"])

        python_task = task.get("spark_python_task")
        if python_task and "python_file" in python_task:
            python_task["python_file"] = correct_path(python_task["python_file"])

    existing = find_existing_job(client, job_name)
    if existing:
        # Update in place: keeps the job_id, so schedules, permissions and
        # alerts configured on the job survive the deploy.
        # Raw REST call: the spec goes to the API as written in the JSON file.
        client.api_client.do(
            "POST", "/api/2.1/jobs/reset", body={"job_id": existing.job_id, "new_settings": spec}
        )
        print(f"updated '{job_name}' (job_id={existing.job_id}) from {job_path.relative_to(JOBS_DIR)}")
    else:
        created = client.api_client.do("POST", "/api/2.1/jobs/create", body=spec)
        print(f"created '{job_name}' (job_id={created.get('job_id')}) from {job_path.relative_to(JOBS_DIR)}")


def _is_notebook(path: Path) -> bool:
    if path.suffix != ".py":
        return False
    with path.open("r", encoding="utf-8", errors="replace") as fh:
        return fh.readline().strip() == NOTEBOOK_HEADER


def local_tree() -> dict[str, tuple[Path, bool]]:
    """Map every workspace path that should exist to (local file, is_notebook).

    Covers the whole repo except .git. Python notebooks lose their .py suffix in
    the workspace, which is how Databricks stores them.
    """
    tree: dict[str, tuple[Path, bool]] = {}
    for path in REPO_ROOT.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(REPO_ROOT)
        if rel.parts[0] == ".git":
            continue
        if _is_notebook(path):
            remote = f"{SHARED_REPO_PATH}/{rel.with_suffix('').as_posix()}"
            tree[remote] = (path, True)
        else:
            tree[f"{SHARED_REPO_PATH}/{rel.as_posix()}"] = (path, False)
    return tree


def _parent_dirs(remote_path: str) -> set[str]:
    dirs = set()
    parent = remote_path.rsplit("/", 1)[0]
    while parent.startswith(SHARED_REPO_PATH) and parent != SHARED_REPO_PATH:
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


def sync_shared_repo(client: WorkspaceClient) -> None:
    """Make /Workspace/Shared/<repo> an exact mirror of the checked-out branch.

    Creates and updates every file and folder from the branch, at any depth, and
    deletes whatever is in the workspace folder but no longer in the branch.
    """
    tree = local_tree()
    dirs = set().union(*(_parent_dirs(p) for p in tree)) if tree else set()

    client.workspace.mkdirs(SHARED_REPO_PATH)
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
    existing = _list_all(client, SHARED_REPO_PATH)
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

    print(f"mirrored branch into {SHARED_REPO_PATH}: {len(tree)} files, {len(dirs)} folders, {len(deleted)} stale entries removed")


def delete_orphan_jobs(client: WorkspaceClient, wanted_names: set[str]) -> None:
    """Delete jobs this repo created whose name is no longer in the branch.

    Matches on the job's name field (not the file name, which may have typos),
    and only on jobs carrying the managed_by tag for this repo.
    """
    for job in client.jobs.list():
        settings = job.settings
        if not settings or not settings.tags:
            continue
        if settings.tags.get(MANAGED_BY_TAG) != REPO_NAME:
            continue
        if settings.name in wanted_names:
            continue
        client.jobs.delete(job_id=job.job_id)
        print(f"deleted orphan job '{settings.name}' (job_id={job.job_id})")


def main() -> None:
    client = WorkspaceClient()

    # Sync first: jobs must point at code that is already in the workspace, and
    # a failed sync should abort before any job is touched.
    sync_shared_repo(client)

    # Read every spec before touching the workspace: a broken JSON must stop the
    # run, otherwise its job would look like an orphan and get deleted.
    specs = [(p, load_job_spec(p)) for p in sorted(JOBS_DIR.rglob("*.json"))]
    if not specs:
        print(f"no job specs found under {JOBS_DIR}")

    failures = []
    for job_path, spec in specs:
        try:
            deploy_job(client, job_path, spec)
        except Exception as exc:  # noqa: BLE001 - report and keep deploying the rest
            failures.append(job_path.name)
            print(f"FAILED to deploy '{job_path.name}': {exc}")

    if failures:
        # Skip the orphan cleanup: a job that failed still belongs to the branch.
        raise SystemExit(f"{len(failures)} job(s) failed to deploy: {', '.join(failures)}")

    delete_orphan_jobs(client, {spec["name"] for _, spec in specs})


if __name__ == "__main__":
    main()
