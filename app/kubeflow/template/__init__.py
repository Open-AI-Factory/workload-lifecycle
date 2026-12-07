from .service import KFPTemplateService
from .repository import KFPTemplateRepository


kfp_template_service = KFPTemplateService(repo=KFPTemplateRepository())
