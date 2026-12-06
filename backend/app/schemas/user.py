from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from app.common.constants import BusinessPermission, ROLE_ADMIN, ROLE_USER
from app.schemas.company import CompanyResponse


CompanyPermission = list[BusinessPermission]
UserRole = Literal[ROLE_USER, ROLE_ADMIN]


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    permissions: dict[str, CompanyPermission]


class UserIdentityResponse(UserResponse):
    role: UserRole
    can_manage_agents: bool = False


class UserSeed(UserIdentityResponse):
    role: UserRole = ROLE_USER


class UserPermissionListResponse(BaseModel):
    users: list[UserIdentityResponse]
    companies: list[CompanyResponse]
    permission_prerequisites: dict[BusinessPermission, BusinessPermission]
    admin_only_permissions: list[BusinessPermission]


class UserPermissionUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    permissions: dict[str, CompanyPermission | None] = Field(default_factory=dict)
    can_manage_agents: StrictBool | None = None

    @model_validator(mode="after")
    def require_changes(self):
        if not self.permissions and self.can_manage_agents is None:
            raise ValueError("请提供要修改的权限")
        return self
