from celery import chain

from app.core.db import transactional, transactional_new
from app.core.enums import RunStatus
from app.pipeline.run import mapper
from app.pipeline.run.exception import DuplicateRunNameException, NotFoundRunException
from app.pipeline.run.model import PipelineRun
from app.pipeline.run.repository import PipelineRunRepositroy
from app.pipeline.run.schema import PipelineRunCreate, PipelineRunInfoRead, PipelineRunRead
from app.pipeline.run.tasks import (
    kfp_run_task,
    kfp_poll_task,
    pipeline_succeeded_task,
    pipeline_failed_task,
)
from app.pipeline.template import pipeline_template_service
from app.kubeflow.run import kfp_run_service
from app.pipeline.template.exception import NotFoundTemplateException


class PipelineRunService():
    def __init__(self, repo: PipelineRunRepositroy):
        self.repo = repo


    def _validate_stage_runs(self, run: PipelineRunCreate):
        pass


    def _create_stage_pending_runs(slef, run: PipelineRunCreate, run_model: PipelineRun):
        # TODO: devops

        # mlops_kfp
        kfp_run_info = mapper.to_kfp_run_info_schema(run_model=run_model)
        kfp_run_service.create_pending_kfp_run(run_info=kfp_run_info, kfp_run=run.mlops_kfp_stage)

        # TODO: mlops_serving


    @transactional
    def create_run(self, run: PipelineRunCreate) -> PipelineRunInfoRead:
        """PENDING run DB 생성 (실제 실행 요청 X)"""
        
        # 파이프라인 validation
        template_model = pipeline_template_service.get_template_version(id=run.run_info.template_id)
        if template_model is None:
            raise NotFoundTemplateException

        if self.repo.exists_by_name(name=run.run_info.name, template_id=run.run_info.template_id):
            raise DuplicateRunNameException

        # stage validation
        self._validate_stage_runs(run=run)

        # DB create
        run_model = self.repo.create(mapper.to_run_model(run=run, template_model=template_model))
        self._create_stage_pending_runs(run=run, run_model=run_model)

        return mapper.to_run_schema(run_model=run_model)


    def get_runs(self) -> list[PipelineRunInfoRead]:
        """run 목록 조회"""

        run_models = self.repo.get_all()
        return [mapper.to_run_schema(run_model=run) for run in run_models]


    def get_run(self, id: int) -> PipelineRunRead:
        """run 상세 조회"""

        run_model = self.repo.get_by_id(id=id)
        if run_model is None:
            raise NotFoundRunException

        # TODO: devops

        # mlops_kfp
        kfp_run = kfp_run_service.get_kfp_run(run_id=id)

        # TODO: mlops_serving

        return PipelineRunRead(
            run_info=mapper.to_run_schema(run_model=run_model),
            mlops_kfp_stage=kfp_run,
        )


    @transactional_new
    def run_chain_background(self, id: int) -> None:
        """celery chain으로 비동기 run 진행"""

        run_model = self.repo.get_by_id(id=id)
        run_model.status = RunStatus.RUNNING

        run_chain = chain(
            kfp_run_task.si(run_model.id, run_model.template_id, run_model.name),
            kfp_poll_task.si(run_model.id),
        )

        # .link()는 콜백(인자)을 반환하고 .on_error()는 체인을 반환해서 fluent 연결 불가능

        # 성공 시 task
        run_chain.link(pipeline_succeeded_task.si(id))
        # 오류 시 task
        run_chain.on_error(pipeline_failed_task.s(id))
        # chain 실행
        run_chain.apply_async()