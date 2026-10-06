from http import HTTPStatus

from app.core.exception import CustomException


class KFPApiException(CustomException):
    code = HTTPStatus.BAD_GATEWAY
    error_code = 7000
    message = "KFP API call failed"

    def __init__(self, message=None):
        super().__init__(message)


class MLMDApiException(CustomException):
    code = HTTPStatus.BAD_GATEWAY
    error_code = 7001
    message = "MLMD API call failed"

    def __init__(self, message=None):
        super().__init__(message)
