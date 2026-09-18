from http import HTTPStatus

from app.core.exception import CustomException


class KFPTemplateValidationExcepion(CustomException):
    code = HTTPStatus.UNPROCESSABLE_ENTITY
    error_code = 4000
    message = "Invalid KFP Template content"

    def __init__(self, message=None):
            super().__init__(message)


class NotFoundParentKFPTemplateException(CustomException):
    code = HTTPStatus.NOT_FOUND
    error_code = 4001
    message = "There is no parent KFP template"


class MismatchKFPNamesapceException(CustomException):
    code = HTTPStatus.CONFLICT
    error_code = 4002
    message = "Requested KFP namespace does not match for parent KFP pipeline"


class KFPComplileSourceDSLException(CustomException):
    code = HTTPStatus.UNPROCESSABLE_ENTITY
    error_code = 4003
    message = "Invalid KFP Template content for compile"

    def __init__(self, message=None):
        super().__init__(message)


class KFPApiException(CustomException):
    code = HTTPStatus.BAD_GATEWAY
    error_code = 4004
    message = "KFP API call failed"

    def __init__(self, message=None):
        super().__init__(message)
