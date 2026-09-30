from celery import chain

from app.core.db import transactional, transactional_new
from app.core.enums import RunStatus
from app.pipeline.run import mapper
from app.pipeline.run.model import PipelineRun
from app.pipeline.run.repository import PipelineRunRepositroy
from app.pipeline.run.schema import PipelineRunCreate, PipelineRunInfoRead
from app.pipeline.run.tasks import (
    kfp_run_task,
    kfp_poll_task,
    pipeline_succeeded_task,
    pipeline_failed_task,
)
from app.kubeflow.run import kfp_run_service


class PipelineRunService():
    def __init__(self, repo: PipelineRunRepositroy):
        self.repo = repo


    def _validate_stage_runs(self, run: PipelineRunCreate):
        pass


    def _create_stage_pending_runs(slef, run: PipelineRunCreate, run_model: PipelineRun):

        # mlops_kfp
        kfp_run_info = mapper.to_kfp_run_info_schema(run_model=run_model)
        kfp_run_service.create_pending_run(run_info=kfp_run_info, kfp_run=run.mlops_kfp_stage)


    @transactional
    def create_run(self, run: PipelineRunCreate) -> PipelineRunInfoRead:
        # run validation
        self._validate_stage_runs(run=run)

        # DB create
        run_model = self.repo.create(mapper.to_run_model(run))
        self._create_stage_pending_runs(run=run, run_model=run_model)

        return mapper.to_run_schema(run_model=run_model)


    @transactional_new
    def run_chain_background(self, run_id: int) -> None:
        """celery chain으로 비동기 run 진행"""

        run_model = self.repo.get_by_id(run_id=run_id)
        run_model.status = RunStatus.RUNNING

        run_chain = chain(
            kfp_run_task.si(run_model.id, run_model.template_id, run_model.name),
            kfp_poll_task.si(run_model.id),
        )

        # .link()는 콜백(인자)을 반환하고 .on_error()는 체인을 반환해서 fluent 연결 불가능

        # 성공 시 task
        run_chain.link(pipeline_succeeded_task.si(run_id))
        # 오류 시 task
        run_chain.on_error(pipeline_failed_task.s(run_id))
        # chain 실행
        run_chain.apply_async()