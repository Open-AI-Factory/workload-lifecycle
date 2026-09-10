from http import HTTPStatus

from app.core.exception import CustomException


class KFPTemplateValidationExcepion(CustomException):
    code = HTTPStatus.UNPROCESSABLE_ENTITY
    error_code = 0000
    message = "Invalid KFP Template content"

    def __init__(self, ):
        self.message = f""