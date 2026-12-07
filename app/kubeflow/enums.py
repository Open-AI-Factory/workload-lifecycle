from enum import StrEnum


type KfpParamValueType = str | int | float | bool | list | dict | None

class KfpParamDataType(StrEnum):
    STR = str.__name__
    INT = int.__name__
    FLOAT = float.__name__
    BOOL = bool.__name__
    LIST = list.__name__
    DICT = dict.__name__


