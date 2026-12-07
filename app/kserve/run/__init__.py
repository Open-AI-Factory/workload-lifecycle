from .repository import KserveRunRepository
from .service import KserveRunService

kserve_run_service = KserveRunService(repo=KserveRunRepository())