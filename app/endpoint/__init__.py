from fastapi import APIRouter

from .pipeline_template import template_router
from .pipeline_run import run_router
from .notebook import notebook_router
from .pipeline_stage_run import stage_run_router
from .serving import serving_router


router = APIRouter()
router.include_router(template_router)
router.include_router(run_router)
router.include_router(stage_run_router)
router.include_router(serving_router)
router.include_router(notebook_router)
