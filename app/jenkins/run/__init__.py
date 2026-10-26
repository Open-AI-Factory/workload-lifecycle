from .repository import DevopsRunRepository
from .service import DevopsRunService

devops_run_service = DevopsRunService(repo=DevopsRunRepository())