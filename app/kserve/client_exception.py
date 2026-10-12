from http import HTTPStatus

from app.core.exception import CustomException


class KserveApiException(CustomException):
    code = HTTPStatus.BAD_GATEWAY
    error_code = 8000
    message = "Kserve API call failed"

    def __init__(self, message=None):
        super().__init__(message)