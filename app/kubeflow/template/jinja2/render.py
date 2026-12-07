import shlex
from typing import Any

from jinja2 import Environment, PackageLoader

from app.kubeflow.template.schema import KfpComponentCreate, KfpParameterCreate, MlopsKfpStageCreate

_env = Environment(
    loader=PackageLoader("app.kubeflow.template", "jinja2"),
    trim_blocks=True,
    lstrip_blocks=True,
)


def _build_param_signature(params: list[KfpParameterCreate]) -> list[dict[str, Any]]:
    result = []
    for p in params:
        entry: dict[str, Any] = {"name": p.name, "python_type": p.data_type}
        if p.default_value is not None:
            entry["has_default"] = True
            entry["default_value"] = repr(p.default_value)
        else:
            entry["has_default"] = False
        result.append(entry)

    result.sort(key=lambda entry: entry["has_default"])
    return result


def render_header() -> str:
    template = _env.get_template("header.py.j2")
    return template.render()


def render_component(component: KfpComponentCreate) -> str:
    template = _env.get_template("component.py.j2")

    arguments = []
    for arg in component.arguments:
        arguments.append(repr(arg.flag))
        arguments.append(arg.param_name)
    
    return template.render(
        component_name=component.name,
        image_name=component.image_name,
        params=_build_param_signature(component.params),
        artifact_params=[ap.model_dump() for ap in component.artifact_params],
        commands=[repr(c) for c in shlex.split(component.command)],
        args=arguments
    )


def set_pipeline_func_name(pipeline_name: str) -> str:
    return f"p_{pipeline_name.replace('-', '_')}"


def _set_task_name(component_name: str) -> str:
    return f"t_{component_name}"


def _build_specs(component: KfpComponentCreate) -> dict[str, Any]:
    return {
        "cpu": None if component.cpu is None else repr(str(component.cpu)),
        "cpu_limit": None if component.cpu_limit is None else repr(str(component.cpu_limit)),
        "mem": None if component.mem is None else repr(component.mem),
        "mem_limit": None if component.mem_limit is None else repr(component.mem_limit),
        "gpu_limit": None if component.gpu_limit is None else repr(str(component.gpu_limit)),
    }


def _build_dag(kfp_stage: MlopsKfpStageCreate) -> list[dict[str, Any]]:
    sorted_components = sorted(kfp_stage.components, key=lambda c: c.step_order)
    pipeline_param_names = {p.name for p in kfp_stage.params}

    tasks = []
    prev_task_var = None
    for component in sorted_components:
        task_var = _set_task_name(component.name)
        call_args = []

        for p in component.params:
            if p.name in pipeline_param_names:
                call_args.append({"name": p.name, "value_expr": p.name})

        has_artifact_dependency = False
        for ap in component.artifact_params:
            if ap.direction_type == "Input" and ap.source_component_name:
                source_task_var = _set_task_name(ap.source_component_name)
                call_args.append(
                    {"name": ap.name, "value_expr": f"{source_task_var}.outputs['{ap.name}']"}
                )
                has_artifact_dependency = True

        after_deps = []
        if not has_artifact_dependency and prev_task_var is not None:
            after_deps.append(prev_task_var)

        tasks.append(
            {
                "var_name": task_var,
                "component_name": component.name,
                "call_args": call_args,
                "after_deps": after_deps,
                "specs": _build_specs(component),
            }
        )
        prev_task_var = task_var

    return tasks


def render_pipeline(
    pipeline_name: str, pipeline_description: str | None, kfp_stage: MlopsKfpStageCreate
) -> str:
    template = _env.get_template("pipeline.py.j2")
    return template.render(
        pipeline_name=pipeline_name,
        pipeline_func_name=set_pipeline_func_name(pipeline_name),
        pipeline_description=repr(pipeline_description),
        params=_build_param_signature(kfp_stage.params),
        tasks=_build_dag(kfp_stage),
    )