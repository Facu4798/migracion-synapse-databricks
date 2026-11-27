"""Read-only audit of the jobs this repo manages in the workspace.

Lists the jobs tagged managed_by=<this repo> and flags the ones whose name is no
longer in jobs/. It never changes anything.

Limitation: the Jobs API only returns the jobs the calling service principal can
view, so jobs created by other identities that this SP cannot see are not listed.
"""

import json

from databricks.sdk import WorkspaceClient

from config import JOBS_DIR, REPO_NAME

MANAGED_BY_TAG = "managed_by"


def main() -> None:
    client = WorkspaceClient()
    wanted = {json.loads(p.read_text())["name"] for p in JOBS_DIR.rglob("*.json")}

    visible = list(client.jobs.list())
    managed = [
        j
        for j in visible
        if j.settings and j.settings.tags and j.settings.tags.get(MANAGED_BY_TAG) == REPO_NAME
    ]
    print(f"jobs visibles para este SP: {len(visible)}; gestionados por {REPO_NAME}: {len(managed)}")
    orphans = 0
    for job in sorted(managed, key=lambda j: j.settings.name):
        in_repo = job.settings.name in wanted
        orphans += 0 if in_repo else 1
        status = "en el repo" if in_repo else "HUERFANO (no esta en jobs/)"
        print(f"- {job.settings.name} | job_id={job.job_id} | creador={job.creator_user_name} | {status}")
    print(f"resumen: {len(managed)} gestionados, {orphans} huerfanos")


if __name__ == "__main__":
    main()
