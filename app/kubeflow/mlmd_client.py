from functools import wraps
from typing import Callable

from ml_metadata import metadata_store
from ml_metadata.proto import metadata_store_pb2

from app.core.config import config
from app.kubeflow.client_exception import MLMDApiException


_PIPELINE_RUN_TYPE = "system.PipelineRun"
_CONTAINER_EXECUTION_TYPE = "system.ContainerExecution"


def _wrap_mlmd_error[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return func(*args, **kwargs)
        except Exception as e:
            raise MLMDApiException(str(e)) from e
    return wrapper


class MLMDClient:
    @_wrap_mlmd_error
    def __init__(self):
        cfg = metadata_store_pb2.MetadataStoreClientConfig(
            host=config.MLMD_HOST,
            port=config.MLMD_PORT,
        )
        self._store = metadata_store.MetadataStore(cfg)


    @_wrap_mlmd_error
    def get_container_executions_by_kfp_run_id(self, kfp_run_id: str) -> list[metadata_store_pb2.Execution]:
        """KFP 파이프라인 태스크 조회"""
        ctx = self._store.get_context_by_type_and_name(_PIPELINE_RUN_TYPE, kfp_run_id)
        if ctx is None:
            return []
        executions = self._store.get_executions_by_context(ctx.id)
        return [e for e in executions if e.type == _CONTAINER_EXECUTION_TYPE]


    @_wrap_mlmd_error
    def get_events_by_execution_ids(self, execution_ids: list[int]) -> list[metadata_store_pb2.Event]:
        return self._store.get_events_by_execution_ids(execution_ids)


    @_wrap_mlmd_error
    def get_artifacts_by_ids(self, artifact_ids: list[int]) -> list[metadata_store_pb2.Artifact]:
        return self._store.get_artifacts_by_id(artifact_ids)
