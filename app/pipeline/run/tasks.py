from celery import Task
from celery.app.task import Context
from sqlalchemy import func

from app.core.celery import celery_app
from app.core.db import transactional_new
from app.core.enums import RunStatus
from app.jenkins.run import devops_run_service
from app.kubeflow.run import kfp_run_service
from app.kserve.run import kserve_run_service
from app.pipeline.run.repository import PipelineRunRepositroy


_pipeline_run_repo = PipelineRunRepositroy()


def set_task(run_func, stage_name) -> Task:
    return celery_app.task(name=f"{stage_name}.run")(run_func)


def set_polling_task(status_func, stage_name, interval=30, max_retries=None) -> Task:
    def _poll(self: Task, *args, **kwargs):
        status = status_func(*args, **kwargs)
        if status not in (RunStatus.SUCCEEDED, RunStatus.FAILED):
            raise self.retry(countdown=interval, max_retries=max_retries)
        if status == RunStatus.FAILED:
            raise Exception(f"{stage_name} stage failed: {args}, {kwargs}")
        return status

    return celery_app.task(bind=True, name=f"{stage_name}.poll", max_retries=max_retries)(_poll)


# stage 태스크 생성
devops_run_task = set_task(devops_run_service.request_jenkins_run, "devops")
devops_poll_task = set_polling_task(devops_run_service.sync_jenkins_run_status, "devops", interval=15)

kfp_run_task = set_task(kfp_run_service.request_kfp_run, "kfp")
kfp_poll_task = set_polling_task(kfp_run_service.sync_kfp_run_status, "kfp", interval=15)

kserve_run_task = set_task(kserve_run_service.request_kserve_run, "kserve")
kserve_poll_task = set_polling_task(kserve_run_service.sync_kserve_run_status, "kserve", interval=15)


@celery_app.task(name="pipeline.succeeded")
@transactional_new
def pipeline_succeeded_task(run_id: int):
    # chain 전체 성공 시 .link()로 호출. .si(run_id)로 걸어 부모 결과는 안 받음
    run_model = _pipeline_run_repo.get_by_id(id=run_id)
    run_model.status = RunStatus.SUCCEEDED
    run_model.finished_at = func.now()


@celery_app.task(name="pipeline.failed")
@transactional_new
def pipeline_failed_task(request: Context, exc: Exception, traceback: str, run_id: int):
    # chain 진행 중 실패 시 .on_error()로 호출. (request, exc, traceback)는 celery가 주입
    run_model = _pipeline_run_repo.get_by_id(id=run_id)
    run_model.status = RunStatus.FAILED
    run_model.error = str(exc)
    run_model.error_from = request.task  # 실패한 태스크 이름 (예: "kfp.poll", "kfp.run")
    run_model.finished_at = func.now()