from http import HTTPStatus

from app.core.exception import CustomException


class JenkinsConnectException(CustomException):
    code = HTTPStatus.BAD_GATEWAY
    error_code = 12000
    message = "Jenkins connection failed"

    def __init__(self, message=None):
        super().__init__(message)


class JenkinsApiException(CustomException):
    code = HTTPStatus.BAD_GATEWAY
    error_code = 12001
    message = "Jenkins API call failed"

    def __init__(self, message=None):
        super().__init__(message)
