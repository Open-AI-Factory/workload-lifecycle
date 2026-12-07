from http import HTTPStatus

from app.core.exception import CustomException


class DevopsTemplateValidationException(CustomException):
    code = HTTPStatus.UNPROCESSABLE_ENTITY
    error_code = 13000
    message = "Invalid Devops Template content"

    def __init__(self, message=None):
        super().__init__(message)
