import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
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
