from celery import Celery

celery_app = Celery(
    "aifactory-wlm",
    broker="redis://localhost:6379/1",
    backend="redis://localhost:6379/2",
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
    worker_concurrency=1,
    # 워커 당 태스크 큐 사이즈
    worker_prefetch_multiplier=1,
)