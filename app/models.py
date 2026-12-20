"""请求模型（Pydantic v2）。"""
from pydantic import BaseModel, Field, field_validator

from . import config


def _strip(v: str) -> str:
    return v.strip()


class ItemCreate(BaseModel):
    name: str = Field(min_length=1, max_length=64, description="别名")
    host: str = Field(min_length=1, max_length=253, description="IP 或域名")
    port: int = Field(ge=1, le=65535)
    interval_seconds: int = Field(ge=5, le=86400, default=30)
    alert_threshold: int = Field(ge=1, le=100, default=config.DEFAULT_ALERT_THRESHOLD,
                                 description="连续失败多少次才告警")
    enabled: bool = True

    @field_validator("name", "host")
    @classmethod
    def _norm(cls, v: str) -> str:
        return _strip(v)


class ItemUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    host: str | None = Field(default=None, min_length=1, max_length=253)
    port: int | None = Field(default=None, ge=1, le=65535)
    interval_seconds: int | None = Field(default=None, ge=5, le=86400)
    alert_threshold: int | None = Field(default=None, ge=1, le=100)

    @field_validator("name", "host")
    @classmethod
    def _norm(cls, v):
        return _strip(v) if isinstance(v, str) else v

    def provided(self) -> dict:
        """仅返回调用方显式提供的非空字段。"""
        return {k: v for k, v in self.model_dump().items() if v is not None}


class FeishuSettings(BaseModel):
    webhook_url: str = ""
    webhook_secret: str = ""
    clear_secret: bool = False  # True = 显式移除已保存的 Secret

    @field_validator("webhook_url", "webhook_secret")
    @classmethod
    def _norm(cls, v: str) -> str:
        return v.strip()
