from http import HTTPStatus

from app.core.exception import CustomException


class NotFoundRunException(CustomException):
    code = HTTPStatus.NOT_FOUND
    error_code = 6000
    message = "There is no pipeline run"
    