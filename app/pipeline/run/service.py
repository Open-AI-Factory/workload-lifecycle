from celery import chain

from app.core.db import transactional, transactional_new
from app.core.enums import RunStatus
from app.pipeline.run import mapper
from app.pipeline.run.exception import (
    DuplicateRunNameException,
    NotFoundRunException,
    ConcurrentRunInProgressException,
)
from app.pipeline.run.model import PipelineRun
from app.pipeline.run.repository import PipelineRunRepositroy
from app.pipeline.run.schema import PipelineRunCreate, PipelineRunInfoRead, PipelineRunRead
from app.pipeline.run.tasks import (
    devops_run_task,
    devops_poll_task,
    kfp_run_task,
    kfp_poll_task,
    kserve_run_task,
    kserve_poll_task,
    pipeline_succeeded_task,
    pipeline_failed_task,
)
from app.pipeline.template import pipeline_template_service
from app.pipeline.template.exception import NotFoundTemplateException
from app.jenkins.run import devops_run_service
from app.kubeflow.run import kfp_run_service
from app.kserve.run import kserve_run_service


class PipelineRunService:
    def __init__(self, repo: PipelineRunRepositroy):
        self.repo = repo


    def exists_running_pipeline(self, pipeline_name: str) -> bool:
        """파이프라인의 어떤 버전이든 실행 중(PENDING/RUNNING)인 run이 있는지"""
        return self.repo.exists_running_by_pipeline_name(pipeline_name=pipeline_name)


    def exists_running_pipeline_version(self, template_id: int) -> bool:
        """해당 템플릿 버전으로 실행 중(PENDING/RUNNING)인 run이 있는지"""
        return self.repo.exists_running_by_template_id(template_id=template_id)


    def _validate_stage_runs(self, run: PipelineRunCreate):
        # devops
        devops_run_service.validate_run(template_id=run.run_info.template_id, devops_run=run.devops_stage)
        
        # mlops_kfp
        kfp_run_service.validate_run(template_id=run.run_info.template_id, kfp_run=run.mlops_kfp_stage)

        # mlops_serving
        kserve_run_service.validate_run()


    def _create_stage_pending_runs(slef, run: PipelineRunCreate, run_model: PipelineRun):
        # devops
        devops_run_info = mapper.to_devops_run_info_schema(run_model=run_model)
        devops_run_service.create_pending_jenkins_run(run_info=devops_run_info, devops_run=run.devops_stage)

        # mlops_kfp
        kfp_run_info = mapper.to_kfp_run_info_schema(run_model=run_model)
        kfp_run_service.create_pending_kfp_run(run_info=kfp_run_info, kfp_run=run.mlops_kfp_stage)

        # mlops_serving
        kserve_run_info = mapper.to_kserve_run_info_schema(run_model=run_model)
        kserve_run_service.create_pending_kserve_run(run_info=kserve_run_info)


    @transactional
    def create_run(self, run: PipelineRunCreate) -> PipelineRunInfoRead:
        """PENDING run DB 생성 (실제 실행 요청 X)"""
        
        # 파이프라인 validation
        template = pipeline_template_service.get_template_version(id=run.run_info.template_id)
        if template is None:
            raise NotFoundTemplateException

        if self.repo.exists_by_name(name=run.run_info.name, template_id=run.run_info.template_id):
            raise DuplicateRunNameException

        if self.repo.exists_running_by_template_id(template_id=template.pipeline_info.id):
            raise ConcurrentRunInProgressException

        # stage validation
        self._validate_stage_runs(run=run)

        # DB create
        run_model = self.repo.create(mapper.to_run_model(run=run, template=template))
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

        return PipelineRunRead(
            run_info=mapper.to_run_schema(run_model=run_model),
            devops_stage=devops_run_service.get_jenkins_run(run_id=id),
            mlops_kfp_stage=kfp_run_service.get_kfp_run(run_id=id),
            mlops_serving_stage=kserve_run_service.get_kserve_run(run_id=id),
        )


    @transactional_new
    def run_chain_background(self, id: int) -> None:
        """celery chain으로 비동기 run 진행"""

        run_model = self.repo.get_by_id(id=id)
        run_model.status = RunStatus.RUNNING

        tasks = []
        if devops_run_service.has_jenkins_run(run_id=id):
            tasks += [
                devops_run_task.si(run_id=id),
                devops_poll_task.si(run_id=id)
            ]
        if kfp_run_service.has_kfp_run(run_id=id):
            tasks += [
                kfp_run_task.si(run_model.id, run_model.template_id, run_model.name),
                kfp_poll_task.si(run_model.id),
            ]
        if kserve_run_service.has_kserve_run(run_id=id):
            tasks += [
                kserve_run_task.si(run_model.id, run_model.template_id),
                kserve_poll_task.si(run_model.id),
            ]

        run_chain = chain(*tasks).on_error(
            pipeline_failed_task.s(id)
        )

        # .link()는 콜백(인자)을 반환해서 fluent 연결 불가능
        run_chain.link(pipeline_succeeded_task.si(id))
        
        # chain 실행
        run_chain.apply_async()