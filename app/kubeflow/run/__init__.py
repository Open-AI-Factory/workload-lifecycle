from .repositroy import KFPRunRepository
from .service import KFPRunService

kfp_run_service = KFPRunService(repo=KFPRunRepository())