from fastapi import APIRouter

from .user import user_router
from .pipeline_template import template_router

router = APIRouter()
# router.include_router(user_router)
router.include_router(template_router)