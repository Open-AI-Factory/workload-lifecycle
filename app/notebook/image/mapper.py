"""이미지 카탈로그 설정 → IDE별 이미지 선택지 매핑 (이미지 목록 API 응답, 생성 요청 검증에 쓴다)."""
import yaml
from fastapi import HTTPException

from app.notebook.enums import Ide

# Kubeflow spawner_ui_config.yaml의 이미지 그룹 키 → IDE
_IMAGE_GROUPS = (("image", Ide.JUPYTER), ("imageGroupOne", Ide.VSCODE), ("imageGroupTwo", Ide.RSTUDIO))


def to_static_image_options(images: list[str]) -> list[dict]:
    """NOTEBOOK_IMAGES 설정값 (Jupyter 전용). 첫 이미지가 기본값"""
    return [_image_option(image, Ide.JUPYTER, index == 0) for index, image in enumerate(images)]


def to_image_options(spawner_config: str) -> list[dict]:
    """Kubeflow spawner_ui_config.yaml → IDE별 이미지 선택지 (그룹 안에서 같은 이미지는 한 번만).
    형식이 틀리거나 선택지가 하나도 없으면 503 NOTEBOOK_IMAGE_CONFIG_INVALID"""
    try:
        defaults = yaml.safe_load(spawner_config)["spawnerFormDefaults"]
        options = [option for key, ide in _IMAGE_GROUPS for option in _group_options(defaults.get(key) or {}, ide)]
    except (yaml.YAMLError, TypeError, KeyError, AttributeError, ValueError):
        raise HTTPException(503, "NOTEBOOK_IMAGE_CONFIG_INVALID") from None
    if not options:
        raise HTTPException(503, "NOTEBOOK_IMAGE_CONFIG_INVALID")
    return options


def _group_options(group: dict, ide: Ide) -> list[dict]:
    """그룹 하나(예: imageGroupOne)의 선택지. value가 기본 이미지"""
    choices = group.get("options", [])
    if not _is_image_list(choices):
        raise ValueError("invalid image options")
    return [_image_option(image, ide, image == group.get("value")) for image in dict.fromkeys(choices)]


def _is_image_list(choices) -> bool:
    """비어 있지 않은 이미지 문자열 목록인지"""
    if not isinstance(choices, list):
        return False
    return all(isinstance(image, str) and image for image in choices)


def _image_option(image: str, ide: Ide, is_default: bool) -> dict:
    return {"value": image, "label": image, "ide": ide, "default": is_default}
