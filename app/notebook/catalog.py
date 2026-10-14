import yaml
from fastapi import HTTPException
from app.core.config import config
from app.notebook.cluster import Cluster


def parse_images(raw):
    try:
        defaults = yaml.safe_load(raw)["spawnerFormDefaults"]
        result = []
        for key, ide in [("image", "jupyter"), ("imageGroupOne", "vscode"), ("imageGroupTwo", "rstudio")]:
            group = defaults.get(key) or {}
            choices = group.get("options", [])
            if not isinstance(choices, list) or not all(isinstance(i, str) and i for i in choices):
                raise ValueError()
            for image in dict.fromkeys(choices):
                result.append({"value": image, "label": image, "ide": ide,
                               "default": image == group.get("value")})
        if not result:
            raise ValueError()
        return result
    except (yaml.YAMLError, TypeError, KeyError, AttributeError, ValueError):
        raise HTTPException(503, "NOTEBOOK_IMAGE_CONFIG_INVALID") from None


def images(cluster=None):
    if config.NOTEBOOK_IMAGE_SOURCE == "STATIC":
        return [{"value": i, "label": i, "ide": "jupyter", "default": n == 0} for n, i in enumerate(config.NOTEBOOK_IMAGES)]
    if config.NOTEBOOK_IMAGE_SOURCE != "CONFIGMAP":
        raise HTTPException(503, "NOTEBOOK_IMAGE_SOURCE_INVALID")
    try:
        core = (cluster or Cluster()).core
        if config.NOTEBOOK_CONFIGMAP_NAME:
            candidates = [core.read_namespaced_config_map(config.NOTEBOOK_CONFIGMAP_NAME, config.NOTEBOOK_CONFIGMAP_NAMESPACE)]
        else:
            candidates = core.list_namespaced_config_map(config.NOTEBOOK_CONFIGMAP_NAMESPACE,
                label_selector=config.NOTEBOOK_CONFIGMAP_SELECTOR).items
        candidates = [c for c in candidates if "spawner_ui_config.yaml" in (c.data or {})]
        if len(candidates) != 1:
            raise HTTPException(503, "NOTEBOOK_IMAGE_CONFIG_AMBIGUOUS_OR_MISSING")
        return parse_images(candidates[0].data["spawner_ui_config.yaml"])
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(503, "NOTEBOOK_IMAGE_CATALOG_UNAVAILABLE") from None
