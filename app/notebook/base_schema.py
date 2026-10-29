"""요청 스키마 공통 설정 (루트·volume·gitlab의 요청 스키마가 상속)."""
from pydantic import BaseModel, ConfigDict


class Input(BaseModel):
    # use_enum_values: 검증 후 Enum 대신 문자열 값으로 보관 → spec JSON에 지금과 같은 문자열로 저장
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, use_enum_values=True)
