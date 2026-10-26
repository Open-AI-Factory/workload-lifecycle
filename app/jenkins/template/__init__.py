from .repository import DevopsTemplateRepository
from .service import DevopsTemplateService

devops_template_service = DevopsTemplateService(repo=DevopsTemplateRepository())