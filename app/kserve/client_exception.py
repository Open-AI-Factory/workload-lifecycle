from http import HTTPStatus

from app.core.exception import CustomException


class KserveConnectException(CustomException):
    code = HTTPStatus.BAD_GATEWAY
    error_code = 8000
    message = "Kserve connection failed"

    def __init__(self, message=None):
        super().__init__(message)


class KserveApiException(CustomException):
    code = HTTPStatus.BAD_GATEWAY
    error_code = 8001
    message = "Kserve API call failed"

    def __init__(self, message=None):
        super().__init__(message)