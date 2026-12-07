from http import HTTPStatus

from app.core.exception import CustomException


class NotFoundKserveRunException(CustomException):
    code = HTTPStatus.NOT_FOUND
    error_code = 10000
    message = "There is no Kserve Run"


class NotFoundModelUriException(CustomException):
    code = HTTPStatus.NOT_FOUND
    error_code = 10001
    message = "Not found model artifact in KFP run"