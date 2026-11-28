import json
import os
from dataclasses import fields
from pathlib import Path

from databricks.sdk import WorkspaceClient
from databricks.sdk.service import iam, jobs

from config import JOBS_DIR, REPO_NAME, SHARED_REPO_PATH

MANAGED_BY_TAG = "managed_by"
JOB_ACL_PRESET = os.environ.get("JOB_ACL_PRESET", "")
SP_GROUP = os.environ.get("JOB_SP_GROUP", "cicd-service-principals")


def correct_path(p: str) -> str:
    marker = f"{REPO_NAME}/"
    if marker not in p:
        raise ValueError(
            f"expected job path {p!r} to contain {marker!r} "
            f"(derived from SHARED_REPO_PATH={SHARED_REPO_PATH!r})"
        )
    return f"{SHARED_REPO_PATH}/{p.split(marker, 1)[1]}"


def find_existing_job(client: WorkspaceClient, job_name: str):
    matches = [
        j for j in client.jobs.list(name=job_name) if j.settings and j.settings.name == job_name
    ]
    if len(matches) > 1:
        ids = ", ".join(str(j.job_id) for j in matches)
        raise RuntimeError(f"more than one job named {job_name!r} (job_ids={ids}); fix manually")
    return matches[0] if matches else None


def job_acl() -> list[iam.AccessControlRequest]:
    if JOB_ACL_PRESET == "open":
        return [iam.AccessControlRequest(group_name="users", permission_level=iam.PermissionLevel.CAN_MANAGE)]
    if JOB_ACL_PRESET == "restricted":
        return [
            iam.AccessControlRequest(group_name=SP_GROUP, permission_level=iam.PermissionLevel.CAN_MANAGE),
            iam.AccessControlRequest(group_name="admins", permission_level=iam.PermissionLevel.CAN_MANAGE),
            iam.AccessControlRequest(group_name="users", permission_level=iam.PermissionLevel.CAN_VIEW),
        ]
    raise RuntimeError(f"JOB_ACL_PRESET must be 'open' or 'restricted', got {JOB_ACL_PRESET!r}")


def create_kwargs(settings: jobs.JobSettings) -> dict:
    return {f.name: getattr(settings, f.name) for f in fields(settings) if getattr(settings, f.name) is not None}


def load_job_spec(job_path: Path) -> dict:
    spec = json.loads(job_path.read_text())
    if not spec.get("name"):
        raise ValueError(f"{job_path.name} has no 'name' field")
    return spec


def deploy_job(client: WorkspaceClient, job_path: Path, spec: dict) -> None:
    job_name = spec["name"]
    spec.setdefault("tags", {})[MANAGED_BY_TAG] = REPO_NAME

    for task in spec.get("tasks", []):
        notebook_task = task.get("notebook_task")
        if notebook_task and "notebook_path" in notebook_task:
            notebook_task["notebook_path"] = correct_path(notebook_task["notebook_path"])

        python_task = task.get("spark_python_task")
        if python_task and "python_file" in python_task:
            python_task["python_file"] = correct_path(python_task["python_file"])

    settings = jobs.JobSettings.from_dict(spec)
    acl = job_acl()
    existing = find_existing_job(client, job_name)
    if existing:
        job_id = existing.job_id
        client.jobs.reset(job_id=job_id, new_settings=settings)
        action = "updated"
    else:
        job_id = client.jobs.create(**create_kwargs(settings)).job_id
        action = "created"
    client.permissions.update("jobs", str(job_id), access_control_list=acl)
    print(f"{action} '{job_name}' (job_id={job_id}) from {job_path.relative_to(JOBS_DIR)}")


def delete_orphan_jobs(client: WorkspaceClient, wanted_names: set[str]) -> None:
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

    specs = [(p, load_job_spec(p)) for p in sorted(JOBS_DIR.rglob("*.json"))]
    if not specs:
        print(f"no job specs found under {JOBS_DIR}")

    failures = []
    for job_path, spec in specs:
        try:
            deploy_job(client, job_path, spec)
        except Exception as exc:
            failures.append(job_path.name)
            print(f"FAILED to deploy '{job_path.name}': {exc}")

    if failures:
        raise SystemExit(f"{len(failures)} job(s) failed to deploy: {', '.join(failures)}")

    delete_orphan_jobs(client, {spec["name"] for _, spec in specs})


if __name__ == "__main__":
    main()
