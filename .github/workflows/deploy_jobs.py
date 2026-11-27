import json
import os
from pathlib import Path

from databricks.sdk import WorkspaceClient
from databricks.sdk.service.jobs import JobSettings

JOBS_DIR = Path(__file__).resolve().parents[2] / "jobs"

# Path of the repo in the Databricks workspace. The repo name is taken from the
# GitHub repository running the workflow (GITHUB_REPOSITORY="owner/name", set
# automatically by GitHub Actions), so nothing has to be configured per project.
SHARED_REPO_BASE = "/Workspace/Shared"
_GITHUB_REPOSITORY = os.environ.get("GITHUB_REPOSITORY", "")
if "/" not in _GITHUB_REPOSITORY:
    raise RuntimeError("GITHUB_REPOSITORY is not set (expected 'owner/repo'); run from GitHub Actions")
REPO_NAME = _GITHUB_REPOSITORY.split("/", 1)[1]
SHARED_REPO_PATH = f"{SHARED_REPO_BASE}/{REPO_NAME}"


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


def deploy_job(client: WorkspaceClient, job_path: Path) -> None:
    spec = json.loads(job_path.read_text())
    job_name = spec.get("name")
    if not job_name:
        raise ValueError(f"{job_path.name} has no 'name' field")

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
        client.jobs.reset(job_id=existing.job_id, new_settings=JobSettings.from_dict(spec))
        print(f"updated '{job_name}' (job_id={existing.job_id}) from {job_path.relative_to(JOBS_DIR)}")
    else:
        created = client.jobs.create(**spec)
        print(f"created '{job_name}' (job_id={created.job_id}) from {job_path.relative_to(JOBS_DIR)}")


# Branch the shared Databricks repo is pulled from, and the git URL used to
# create the repo when it does not exist yet. Both are set per environment in
# the workflow (DATABRICKS_REPO_BRANCH, DATABRICKS_REPO_URL).
REPO_BRANCH = os.environ.get("DATABRICKS_REPO_BRANCH") or "main"
REPO_URL = os.environ.get("DATABRICKS_REPO_URL") or ""


def ensure_shared_repo(client: WorkspaceClient) -> int:
    """Return the id of the shared repo, creating it from REPO_URL if missing."""
    existing = [
        r for r in client.repos.list(path_prefix=SHARED_REPO_PATH) if r.path == SHARED_REPO_PATH
    ]
    if existing:
        return existing[0].id

    if not REPO_URL:
        raise RuntimeError(
            f"repo {SHARED_REPO_PATH} does not exist and DATABRICKS_REPO_URL is not set"
        )
    created = client.repos.create(url=REPO_URL, provider="gitHub", path=SHARED_REPO_PATH)
    print(f"created repo {SHARED_REPO_PATH} from {REPO_URL}")
    return created.id


def sync_shared_repo(client: WorkspaceClient, branch: str = REPO_BRANCH) -> None:
    repo_id = ensure_shared_repo(client)
    client.repos.update(repo_id=repo_id, branch=branch)
    print(f"pulled '{branch}' into {SHARED_REPO_PATH}")


def main() -> None:
    client = WorkspaceClient()

    # Repo first: jobs must point at code that is already on the target branch,
    # and a missing repo should abort before any job is touched.
    sync_shared_repo(client)

    job_paths = sorted(JOBS_DIR.rglob("*.json"))
    if not job_paths:
        print(f"no job specs found under {JOBS_DIR}, nothing to deploy")

    failures = []
    for job_path in job_paths:
        try:
            deploy_job(client, job_path)
        except Exception as exc:  # noqa: BLE001 - report and keep deploying the rest
            failures.append(job_path.name)
            print(f"FAILED to deploy '{job_path.name}': {exc}")

    if failures:
        raise SystemExit(f"{len(failures)} job(s) failed to deploy: {', '.join(failures)}")


if __name__ == "__main__":
    main()
