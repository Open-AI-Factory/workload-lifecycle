from http import HTTPStatus

from app.core.exception import CustomException


class DuplicateTemplateNameException(CustomException):
    code = HTTPStatus.UNPROCESSABLE_ENTITY
    error_code = 3000
    message = "Already used pipleline template name"