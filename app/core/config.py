import os
from typing import Optional

from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import SecretStr


ENVS  = ["local", "dev", "prod"]

class Config(BaseSettings):
    ENV: str = "local"
    APP_HOST: str = "0.0.0.0"
    APP_PORT: int = 8000
    UVICORN_WORKERS: int = 1
    
    DB_HOST: str
    DB_USER_NAME: str
    DB_PASSWORD: str
    DB_PORT: int = 5432
    DB_DATABASE_NAME: str

    K8S_HOST: str | None = None
    K8S_TOKEN: str | None = None

    REDIS_HOST: str
    REDIS_PORT: int = 6379
    REDIS_PASSWORD: str = ""

    KFP_HOST: str
    KFP_PORT: int
    KFP_PATH: Optional[str] = None
    KFP_FILE_BASE_DIR: str = "kfp_files"

    MLMD_HOST: str
    MLMD_PORT: int

    DEX_USERNAME: str = ""
    DEX_PASSWORD: str = ""

    JWT_SECRET_KEY: str
    JWT_ALGORITHM: str

    NOTEBOOK_NAMESPACE: str = ""
    NOTEBOOK_DEFAULT_WORKSPACE_ID: str = "default"
    NOTEBOOK_WORKSPACE_ENABLED: bool = False
    NOTEBOOK_WORKSPACE_NAMESPACES: dict[str, str] = {}
    NOTEBOOK_IMAGES: list[str] = []
    NOTEBOOK_STORAGE_CLASSES: list[str] = []
    NOTEBOOK_MAX_GPU: int = 0
    NOTEBOOK_MAX_CPU: float = 32
    NOTEBOOK_MAX_MEMORY_GI: float = 128
    NOTEBOOK_SYNC_SECONDS: int = 10
    NOTEBOOK_OPERATION_TIMEOUT: int = 300
    # Kubernetes API 호출 타임아웃(초). 연결은 짧게, 읽기는 API 서버 자체 상한(60초)보다 짧게
    NOTEBOOK_K8S_CONNECT_TIMEOUT: int = 5
    NOTEBOOK_K8S_READ_TIMEOUT: int = 30
    NOTEBOOK_PUBLIC_BASE_URL: str = ""
    NOTEBOOK_GIT_IMAGE: str = ""
    # 1차년도 단일 계정 기준 Git 커밋 작성자
    NOTEBOOK_GIT_AUTHOR_NAME: str = "aifactory-wlm"
    NOTEBOOK_GIT_AUTHOR_EMAIL: str = "wlm@users.wlm.invalid"
    NOTEBOOK_IMAGE_SOURCE: str = "CONFIGMAP"
    NOTEBOOK_CONFIGMAP_NAMESPACE: str = "kubeflow"
    NOTEBOOK_CONFIGMAP_NAME: str = ""
    NOTEBOOK_CONFIGMAP_SELECTOR: str = "app=jupyter-web-app"
    
    GITLAB_URL: str = "https://gitlab.example.com:31543"
    GITLAB_API_TOKEN: SecretStr = SecretStr("")
    GITLAB_NAMESPACE_ID: int = 0
    GITLAB_NAMESPACE_PATH: str = "default"
    GITLAB_NOTEBOOK_TOKEN_ACCESS_LEVEL: int = 0
    GITLAB_NOTEBOOK_TOKEN_TTL_DAYS: int = 0
    GITLAB_CA_FILE: str = ""
    GITLAB_CA_SECRET: str = ""

    JENKINS_URL: str
    JENKINS_USER: str
    JENKINS_TOKEN: str
    JENKINS_GITLAB_CREDENTIALS_ID: str
    JENKINS_HARBOR_CREDENTIALS_ID: str

    HARBOR_IP: str
    HARBOR_PORT: int
    HARBOR_HOST: str
    HARBOR_CA_SECRET: str

    @property
    def HARBOR_REGISTRY(self) -> str:
        return f"{self.HARBOR_HOST}:{self.HARBOR_PORT}"


class FileConfig(Config):
    model_config = SettingsConfigDict(env_file=f".env.{os.getenv('ENV', 'local')}")


def get_config() -> Config:
    env = os.getenv("ENV", "local")
    if env not in ENVS:
        raise ValueError(f"Unknown ENV: {env}")

    if env == "prod":
        return Config()
    else:
        return FileConfig()

config = get_config()
