from urllib.parse import quote

from celery import Celery

from app.core.config import config


_redis_auth = f":{quote(config.REDIS_PASSWORD, safe='')}@" if config.REDIS_PASSWORD else ""
_redis_base = f"redis://{_redis_auth}{config.REDIS_HOST}:{config.REDIS_PORT}"

celery_app = Celery(
    "aifactory-wlm",
    broker=f"{_redis_base}/1",
    backend=f"{_redis_base}/2",
    include=[
        "app.pipeline.run.tasks"
    ]
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="Asia/Seoul",
    enable_utc=False,
    # 태스크 STARTED 상태 체크 가능
    task_track_started=True,
    # 태스크가 완료된 후에 ack (워커->브로커).
    task_acks_late=True,
    # 워커 동시성
    worker_concurrency=100,
    # 워커 당 태스크 큐 사이즈
    worker_prefetch_multiplier=1,
)