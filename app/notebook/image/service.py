"""이미지 카탈로그 API 처리: Notebook에 쓸 수 있는 IDE별 이미지 목록 (HTTP 요청 스레드)."""
from fastapi import HTTPException
from kubernetes.client import V1ConfigMap

from app.core.config import config
from app.notebook.enums import ImageSource
from app.notebook.exception import unavailable_as_503
from app.notebook.image.mapper import to_image_options, to_static_image_options
from app.notebook.image.validator import validate_single_spawner_config
from app.notebook.k8s.client import NotebookClient

# Kubeflow spawner ConfigMap에서 이미지 카탈로그가 들어 있는 data 키
_SPAWNER_CONFIG_KEY = "spawner_ui_config.yaml"


class ImageService:
    def image_catalog(self) -> dict:
        """이미지 목록 API 응답: 목록 출처(source)와 선택지(items)"""
        return {"source": config.NOTEBOOK_IMAGE_SOURCE, "items": self.images()}


    def images(self, client: NotebookClient | None = None) -> list[dict]:
        """설정값(STATIC) 또는 Kubeflow spawner ConfigMap(CONFIGMAP)의 이미지 목록"""
        if config.NOTEBOOK_IMAGE_SOURCE == ImageSource.STATIC:
            return to_static_image_options(config.NOTEBOOK_IMAGES)
        if config.NOTEBOOK_IMAGE_SOURCE == ImageSource.CONFIGMAP:
            return to_image_options(self._read_spawner_config(client))
        raise HTTPException(503, "NOTEBOOK_IMAGE_SOURCE_INVALID")


    @unavailable_as_503("NOTEBOOK_IMAGE_CATALOG_UNAVAILABLE")
    def _read_spawner_config(self, client: NotebookClient | None) -> str:
        """spawner_ui_config.yaml 내용. 그 키를 가진 ConfigMap이 정확히 하나여야 한다"""
        client = client or NotebookClient()
        candidates = [config_map for config_map in self._spawner_config_maps(client)
                      if _SPAWNER_CONFIG_KEY in (config_map.data or {})]
        validate_single_spawner_config(candidates)
        return candidates[0].data[_SPAWNER_CONFIG_KEY]


    def _spawner_config_maps(self, client: NotebookClient) -> list[V1ConfigMap]:
        """ConfigMap 이름이 설정돼 있으면 그것만, 아니면 label selector로 찾는다"""
        if config.NOTEBOOK_CONFIGMAP_NAME:
            return [client.read_config_map(config.NOTEBOOK_CONFIGMAP_NAMESPACE, config.NOTEBOOK_CONFIGMAP_NAME)]
        return client.list_config_maps(config.NOTEBOOK_CONFIGMAP_NAMESPACE, config.NOTEBOOK_CONFIGMAP_SELECTOR)
