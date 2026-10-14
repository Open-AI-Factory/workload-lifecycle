"""Load Notebook modules without booting unrelated Pipeline/KFP/MLMD adapters.

This is test-only package isolation, not a replacement for application startup
validation. No database connection, app lifespan or cluster worker is started.
"""
import os
from pathlib import Path
import sys
from types import ModuleType


def configure():
    os.environ.update(ENV="prod", DB_HOST="localhost", DB_USER_NAME="test", DB_PASSWORD="test",
                      DB_DATABASE_NAME="test", REDIS_HOST="localhost", KFP_HOST="localhost", KFP_PORT="8888",
                      MLMD_HOST="localhost", MLMD_PORT="8080", JWT_SECRET_KEY="test-key-only", JWT_ALGORITHM="HS256",
                      NOTEBOOK_NAMESPACE="", NOTEBOOK_WORKSPACE_NAMESPACES="{}", NOTEBOOK_GITLAB_AUTO_LINK="false",
                      GITLAB_API_TOKEN="", GITLAB_NAMESPACE_ID="0", GITLAB_NAMESPACE_PATH="default",
                      GITLAB_NOTEBOOK_TOKEN_ACCESS_LEVEL="0", GITLAB_NOTEBOOK_TOKEN_TTL_DAYS="0")
    root = Path(__file__).resolve().parents[1]
    for name, path in (("app", root / "app"), ("app.endpoint", root / "app/endpoint")):
        if name not in sys.modules:
            module = ModuleType(name)
            module.__path__ = [str(path)]
            sys.modules[name] = module
