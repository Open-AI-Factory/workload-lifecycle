from http import HTTPStatus

from fastapi import APIRouter, Depends

from app.user_example.schema.request import CreateUserRequest, UpdatePasswordRequest
from app.user_example.schema.response import CreateUserResponse, GetUserResponse
from app.user_example.service import UserReadService, UserWriteService
from app.core.fastapi.dependencies import (
    PermissionDependency,
    IsAdmin,
)
user_router = APIRouter(prefix="/api/users", tags=["User"])


@user_router.post(
    "",
    summary="Create User",
    response_model=CreateUserResponse,
    status_code=HTTPStatus.CREATED,
)
async def create_user(request: CreateUserRequest):
    return await UserWriteService().create_user(**request.model_dump())


@user_router.get(
    "/{user_id}",
    summary="Get User",
    # dependencies=[Depends(PermissionDependency([IsAdmin]))],
    status_code=HTTPStatus.OK,
)
async def get_user(user_id: int):
    user = await UserReadService().get_user(user_id=user_id)
    return GetUserResponse.model_validate(user)



@user_router.put(
    "/{user_id}/password",
    summary="Change User Password",
    status_code=HTTPStatus.OK,
)
async def update_password(request: UpdatePasswordRequest, user_id: int):
    await UserWriteService().update_password(
        user_id=user_id, password1=request.password1, password2=request.password2,
    )
