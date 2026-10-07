from http import HTTPStatus

from app.core.exception import CustomException


class NotFoundKFPRunException(CustomException):
    code = HTTPStatus.NOT_FOUND
    error_code = 5000
    message = "There is no KFP Run"


class InvalidKFPRunRequestException(CustomException):
    code = HTTPStatus.UNPROCESSABLE_ENTITY
    error_code = 5001
    message = "KFP template and run must be provided together"