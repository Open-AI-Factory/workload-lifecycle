import keyword
import re
from pathlib import Path

from app.core.config import config
from app.kubeflow.client import KFPClient
from app.kubeflow.template.jinja2 import render
from app.kubeflow.template.schema import (
    KfpArtifactParameterCreate,
    KfpComponentCreate,
    KfpParameterCreate,
    KfpPipelineInfo,
    MlopsKfpStageCreate,
)
from app.kubeflow.template.repository import KFPTemplateRepository


# TODO: repo 연동
# TODO: validation 커스텀exception 생성


class KFPTemplateService():
    SOURCE_FILE_NAME = "dsl.py"
    COMPILE_FILE_NAME = "compile.yaml"

    def __init__(self, repo: KFPTemplateRepository):
        self.repo = repo

    def validate_template(self, pipeline_name: str, kfp_stage: MlopsKfpStageCreate):
        # 1. 파이프라인명 validation - 소문자/숫자/하이픈, 첫 글자는 소문자 또는 숫자, 최대 128자
        if not re.match(r"^[a-z0-9][a-z0-9-]{0,127}$", pipeline_name):
            raise ValueError(f"Invalid pipeline name: {pipeline_name!r}")

        ordered_component = sorted(kfp_stage.components, key=lambda c: c.step_order)
        pipeline_param_dict = {pp.name: pp for pp in kfp_stage.params}
        component_by_names: dict[str, KfpComponentCreate] = {}
        param_names = set()

        prev_order = float("-inf")
        # 2. 컴포넌트 validation
        for component in ordered_component:
            # 2-1. 컴포넌트명 중복 불가
            if component.name in component_by_names:
                raise ValueError(f"Duplicated component name: {component.name!r}")
            # 2-2. 컴포넌트명 형식 - Python 함수명으로 쓰이므로 유효한 식별자(^[a-zA-Z_][a-zA-Z0-9_]*$) + 예약어 아님
            if not component.name.isidentifier() or keyword.iskeyword(component.name):
                raise ValueError(f"Invalid component name: {component.name!r}")
            # 2-3. 컴포넌트 순서 검증
            if component.step_order < 0 or component.step_order <= prev_order:
                raise ValueError()
            component_by_names[component.name] = component
            prev_order = component.step_order

            _component_params: dict[str, KfpParameterCreate | KfpArtifactParameterCreate] = {}
            # 3. 컴포넌트 파라미터 validation
            for p in component.params:
                # 3-1. 컴포넌트 내 파라미터명 중복 불가
                if p.name in _component_params:
                    raise ValueError(f"Duplicated component parameter name: {p.name!r} in component {component.name!r}")
                # 3-2. 컴포넌트 파라미터명 형식
                if not p.name.isidentifier() or keyword.iskeyword(p.name):
                    raise ValueError(f"Invalid component parameter name: {p.name!r} in component {component.name!r}")
                # 3-3. 파이프라인 파라미터에서 사용하는 경우, 동일한 데이터타입
                if p.name in pipeline_param_dict:
                    if pipeline_param_dict[p.name].data_type != p.data_type:
                        raise ValueError()
                # 3-4. 파이프라인 파라미터에서 사용하지 않는 경우, 초기값 필요
                else:
                    if p.default_value is None:
                        raise ValueError()
                _component_params[p.name] = p
                param_names.add(p.name)

            # 4. 컴포넌트 아티팩트 파라미터 validation
            for ap in component.artifact_params:
                # 4-1. 컴포넌트 내 파라미터명 중복 불가
                if ap.name in _component_params:
                    raise ValueError(f"Duplicated component parameter name: {ap.name!r} in component {component.name!r}")
                # 4-2. 컴포넌트 파라미터명 형식
                if not ap.name.isidentifier() or keyword.iskeyword(ap.name):
                    raise ValueError(f"Invalid component parameter name: {ap.name!r} in component {component.name!r}")
                _component_params[ap.name] = ap

            # 5. 컴포넌트 내 arguments validation
            for arg in component.arguments:
                # 5-1. 컴포넌트 내 선언된 파라미터명을 사용했는지 확인
                # 파라미터인 경우
                if arg.param_name in _component_params:
                    if isinstance(_component_params[arg.param_name], KfpArtifactParameterCreate):
                        raise ValueError()
                    continue
                # 아티팩트 파라미터인 경우
                param_sep = arg.param_name.split(".")
                if len(param_sep) < 2:
                    raise ValueError()
                ap_name, ap_value = param_sep[0], ".".join(param_sep[1:])
                if ap_name not in _component_params or not isinstance(_component_params[ap_name], KfpArtifactParameterCreate):
                    raise ValueError()
                # 5-2. 아티팩트 파라미터를 사용한 경우 형식 검증 (.path, .uri 등)
                if ap_value not in ["uri", "path", "name", "custom_path", "schema_title", "schema_version"] and not ap_value.startswith("metadata["):
                    raise ValueError()
            
        # 6. 파이프라인 파라미터 validation - 컴포넌트 파라미터에 존재해야함, ***파라미터명을 기준으로 DAG 연결***
        for pp in kfp_stage.params:
            if pp.name not in param_names:
                raise ValueError()

        # 7. 컴포넌트 Input 아티팩트 파라미터 validation
        for target_component in ordered_component:
            for ap in target_component.artifact_params:
                if ap.direction_type != "Input":
                    continue
                # 7-1. source 컴포넌트 존재 확인
                if ap.source_component_name is None or ap.source_component_name not in component_by_names:
                    raise ValueError(f"Invalid source component name: {ap.source_component_name!r} in {target_component.name!r}.{ap.name!r}")
                # 7-2. source 컴포넌트 step_order 확인
                if target_component.step_order <= component_by_names[ap.source_component_name].step_order:
                    raise ValueError()
                _source_output_params = {_ap.name: _ap  for _ap in component_by_names[ap.source_component_name].artifact_params if _ap.direction_type == "Output"}
                # 7-3. 같은 이름의 Output 아티팩트 파라미터 존재 확인
                if ap.name not in _source_output_params:
                    raise ValueError()
                # 7-4. 같은 타입의 Output 아티팩트 파라미터 확인
                if ap.artifact_type != _source_output_params[ap.name].artifact_type:
                    raise ValueError()


    def create_dsl_source_code(self, pipeline_info: KfpPipelineInfo, kfp_stage: MlopsKfpStageCreate) -> str:
        # 1. 요청 스키마 validation
        self.validate_template(pipeline_name=pipeline_info.name, kfp_stage=kfp_stage)

        # 2. DSL source code 생성
        source_code = render.render_header() + "\n\n"

        for component in kfp_stage.components:
            source_code += render.render_component(component=component)
            source_code += "\n\n"

        source_code += render.render_pipeline(
            pipeline_name=pipeline_info.name,
            pipeline_description=pipeline_info.description,
            stage=kfp_stage
        )

        return source_code


    def _get_kfp_base_dir(self, pipeline_info: KfpPipelineInfo) -> Path:
        return Path(config.KFP_FILE_BASE_DIR, str(pipeline_info.id), str(pipeline_info.version))


    def create_kfp(self, pipeline_info: KfpPipelineInfo, kfp_stage: MlopsKfpStageCreate) -> str:
        pipeline_base_dir = self._get_kfp_base_dir(pipeline_info=pipeline_info)
        code_path = Path(pipeline_base_dir, self.SOURCE_FILE_NAME)
        package_path = Path(pipeline_base_dir, self.COMPILE_FILE_NAME)

        # 1. DSL source code 생성
        source_code = self.create_dsl_source_code(pipeline_info=pipeline_info, kfp_stage=kfp_stage)

        # 2. DSL source code 파일 저장
        code_path.parent.mkdir(parents=True, exist_ok=True)
        code_path.write_text(source_code, encoding="utf-8")

        # 3. IR yaml 컴파일
        KFPClient.compile_pipeline(
            code_path=str(code_path),
            package_path=str(package_path),
            pipeline_func_name=render.set_pipeline_func_name(pipeline_info.name),
        )

        # 4. kfp 파이프라인 등록
        kfp_client = KFPClient(namespace=kfp_stage.k8s_namespace)
        kfp_pipeline_id = kfp_client.register_pipeline(
            pipeline_name=pipeline_info.name,
            description=pipeline_info.description,
            package_path=package_path,
        )

        return kfp_pipeline_id


    def create_kfp_version(self):
        pass


    def get_kfp(self, pipeline_info: KfpPipelineInfo):
        pass
    

