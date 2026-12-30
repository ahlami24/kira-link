from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, SecretStr


class _MfaRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class EnrollmentStartRequest(_MfaRequest):
    password: SecretStr = Field(min_length=8, max_length=128)
    grant: SecretStr = Field(min_length=20, max_length=128)


class TotpCodeRequest(_MfaRequest):
    code: SecretStr = Field(min_length=6, max_length=6)


class EnrollmentConfirmRequest(TotpCodeRequest):
    grant: SecretStr = Field(min_length=20, max_length=128)


class EnrollmentStartResponse(BaseModel):
    provisioning_uri: str
    expires_at: datetime
