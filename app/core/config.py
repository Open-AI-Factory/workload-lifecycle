import os
from typing import Optional

from pydantic_settings import BaseSettings, SettingsConfigDict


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
