from enum import StrEnum


type KfpParamValueType = str | int | float | bool | list | dict | None

class KfpParamDataType(StrEnum):
    STR = "str"
    INT = "int"
    FLOAT = "float"
    BOOL = "bool"
    LIST = "list"
    DICT = "dict"


