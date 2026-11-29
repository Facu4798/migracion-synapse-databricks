import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
JOBS_DIR = REPO_ROOT / "jobs"
DASHBOARDS_DIR = REPO_ROOT / "dashboards"

SHARED_REPO_BASE = "/Workspace/Shared"
_GITHUB_REPOSITORY = os.environ.get("GITHUB_REPOSITORY", "")
if "/" not in _GITHUB_REPOSITORY:
    raise RuntimeError("GITHUB_REPOSITORY is not set (expected 'owner/repo'); run from GitHub Actions")
REPO_NAME = _GITHUB_REPOSITORY.split("/", 1)[1]
SHARED_REPO_PATH = f"{SHARED_REPO_BASE}/{REPO_NAME}"
# Carpeta de los dashboards deployados: la maneja deploy_dashboards.py, el espejado no la toca.
DASHBOARDS_REMOTE_PATH = f"{SHARED_REPO_PATH}/dashboards"
