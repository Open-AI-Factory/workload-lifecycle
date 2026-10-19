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


class ConcurrentRunInProgressException(CustomException):
    code = HTTPStatus.CONFLICT
    error_code = 6002
    message = "Another run for this pipeline template version is still in progress"
