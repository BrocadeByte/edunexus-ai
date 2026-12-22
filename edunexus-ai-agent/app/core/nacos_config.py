from functools import lru_cache

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class NacosSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", case_sensitive=False, extra="ignore"
    )

    nacos_enabled: bool = False
    nacos_server_addr: str = "http://192.168.150.101:8848"
    nacos_namespace: str = ""
    nacos_group: str = "DEFAULT_GROUP"
    nacos_username: str = "nacos"
    nacos_password: str = "nacos"
    nacos_service_name: str = "ai-agent-service"
    nacos_service_ip: str = ""
    nacos_service_port: int = Field(default=8094, ge=1, le=65535)
    nacos_cluster_name: str = "DEFAULT"
    nacos_ephemeral: bool = True
    nacos_heartbeat_interval_seconds: float = Field(default=5.0, gt=0)
    nacos_cache_ttl_seconds: float = Field(default=15.0, gt=0)
    nacos_stale_cache_seconds: float = Field(default=60.0, ge=0)

    service_connect_timeout_seconds: float = Field(default=2.0, gt=0)
    service_read_timeout_seconds: float = Field(default=5.0, gt=0)
    service_discovery_retries: int = Field(default=1, ge=0, le=3)
    service_max_connections: int = Field(default=100, gt=0)
    service_keepalive_connections: int = Field(default=20, gt=0)
    internal_service_token: str | None = None

    @field_validator("nacos_server_addr")
    @classmethod
    def normalize_server_address(cls, value: str) -> str:
        # Nacos deployments commonly supply host:port in inherited environment
        # variables. httpx requires a scheme even when .env has a complete URL.
        value = value.strip().rstrip("/")
        return "http://" + value if value and "://" not in value else value

    @model_validator(mode="after")
    def validate_nacos(self) -> "NacosSettings":
        """加载、校验或转换服务的基础配置与上下文。"""
        if not self.nacos_enabled:
            return self
        required = {
            "NACOS_SERVER_ADDR": self.nacos_server_addr,
            "NACOS_NAMESPACE": self.nacos_namespace,
            "NACOS_SERVICE_NAME": self.nacos_service_name,
            "NACOS_SERVICE_IP": self.nacos_service_ip,
        }
        missing = [name for name, value in required.items() if not value.strip()]
        if missing:
            raise ValueError(f"启用 Nacos 后必须配置: {', '.join(missing)}")
        if self.nacos_service_ip in {"127.0.0.1", "localhost"}:
            raise ValueError("NACOS_SERVICE_IP 必须是网关可访问的内网 IP")
        if self.service_keepalive_connections > self.service_max_connections:
            raise ValueError("SERVICE_KEEPALIVE_CONNECTIONS 不能大于 SERVICE_MAX_CONNECTIONS")
        return self


@lru_cache
def get_nacos_settings() -> NacosSettings:
    """加载、校验或转换服务的基础配置与上下文。"""
    return NacosSettings()
