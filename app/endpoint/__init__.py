from fastapi import APIRouter

from .pipeline_template import template_router
from .pipeline_run import run_router

router = APIRouter()
router.include_router(template_router)
router.include_router(run_router)