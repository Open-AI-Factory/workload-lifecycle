from http import HTTPStatus

from app.core.exception import CustomException


class DuplicateTemplateNameException(CustomException):
    code = HTTPStatus.UNPROCESSABLE_ENTITY
    error_code = 3000
    message = "Already used pipleline template name"


class NotFoundTemplateException(CustomException):
    code = HTTPStatus.NOT_FOUND
    error_code = 3001
    message = "Not found pipline template"


class MismatchTemplateNameException(CustomException):
    code = HTTPStatus.UNPROCESSABLE_ENTITY
    error_code = 3002
    message = "Pipeline template id does not belong to the given pipeline name"


class InvalidRequestTemplateNameException(CustomException):
    code = HTTPStatus.UNPROCESSABLE_ENTITY
    error_code = 3003
    message = "Path pipeline name does not match with data"


class EmptyPipelineTemplateException(CustomException):
    code = HTTPStatus.UNPROCESSABLE_ENTITY
    error_code = 3004
    message = "Pipeline template must have at least one stage"
