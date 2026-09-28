from app.core.db import session
from app.kubeflow.run.model import MlopsKfpStageRun


class KFPRunRepository():
    def create(self, kfp_run_model: MlopsKfpStageRun) -> MlopsKfpStageRun:
        session.add(kfp_run_model)
        session.flush()