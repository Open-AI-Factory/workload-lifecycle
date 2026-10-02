from celery import Celery

from app.core.config import config


celery_app = Celery(
    "aifactory-wlm",
    broker=f"redis://{config.REDIS_HOST}:{config.REDIS_PORT}/1",
    backend=f"redis://{config.REDIS_HOST}:{config.REDIS_PORT}/2",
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