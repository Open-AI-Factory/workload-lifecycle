from http import HTTPStatus

from app.core.exception import CustomException


class KserveTemplateValidationExcepion(CustomException):
    code = HTTPStatus.UNPROCESSABLE_ENTITY
    error_code = 9000
    message = "Invalid KFP Template content"

    def __init__(self, message=None):
            super().__init__(message)