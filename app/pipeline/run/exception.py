from http import HTTPStatus

from app.core.exception import CustomException


class NotFoundRunException(CustomException):
    code = HTTPStatus.NOT_FOUND
    error_code = 6000
    message = "There is no pipeline run"


class DuplicateRunNameException(CustomException):
    code = HTTPStatus.UNPROCESSABLE_ENTITY
    error_code = 6001
    message = "Already used run name in pipeline"

    