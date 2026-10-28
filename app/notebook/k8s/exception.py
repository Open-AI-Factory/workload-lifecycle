from http import HTTPStatus

from app.core.exception import CustomException


class NotebookConnectException(CustomException):
    code = HTTPStatus.BAD_GATEWAY
    error_code = 11000
    message = "Notebook cluster connection failed"

    def __init__(self, message=None):
        super().__init__(message)


class NotebookApiException(CustomException):
    code = HTTPStatus.BAD_GATEWAY
    error_code = 11001
    message = "Notebook cluster API call failed"

    def __init__(self, message=None):
        super().__init__(message)
