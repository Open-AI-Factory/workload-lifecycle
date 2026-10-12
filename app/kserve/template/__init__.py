from .repository import KserveTemplateRepository
from .service import KserveTemplateService

kserve_template_service = KserveTemplateService(repo=KserveTemplateRepository())