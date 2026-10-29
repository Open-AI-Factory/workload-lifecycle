"""이미지 카탈로그 규칙 검증. I/O 없이 받은 값만 보고 판단한다."""
from fastapi import HTTPException
from kubernetes.client import V1ConfigMap


def validate_single_spawner_config(candidates: list[V1ConfigMap]) -> None:
    """spawner_ui_config.yaml을 가진 ConfigMap이 정확히 하나여야 어떤 카탈로그를 쓸지 정할 수 있다"""
    if len(candidates) != 1:
        raise HTTPException(503, "NOTEBOOK_IMAGE_CONFIG_AMBIGUOUS_OR_MISSING")


def validate_image_selection(image: str, ide: str, catalog: list[dict]) -> None:
    """생성 요청의 이미지·IDE 조합이 카탈로그에 있어야 한다"""
    if not any(option["value"] == image and option["ide"] == ide for option in catalog):
        raise HTTPException(400, "NOTEBOOK_CONFIGURATION_INVALID")
