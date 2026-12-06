from pydantic import BaseModel, ConfigDict, Field, SecretStr

from app.schemas.user import UserIdentityResponse


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    username: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9_-]+$")
    password: SecretStr = Field(min_length=1, max_length=256)


class LoginResponse(BaseModel):
    token: str
    user: UserIdentityResponse
