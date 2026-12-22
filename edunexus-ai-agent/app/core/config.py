from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", case_sensitive=False, extra="ignore"
    )

    app_name: str = "ai-agent-service"
    app_env: Literal["local", "test", "dev", "prod"] = "local"
    app_port: int = 8094
    debug: bool = False

    auth_required: bool = True
    trusted_user_header: str = "user-info"
    dev_user_id: int | None = None
    internal_service_token: str | None = None

    database_url: str = "mysql+asyncmy://root:password@192.168.150.101:3306/tj_aigc?charset=utf8mb4"
    database_echo: bool = False
    redis_url: str | None = "redis://192.168.150.101:6379/0"
    run_ttl_seconds: int = 3600
    redis_health_timeout_seconds: float = Field(default=2.0, gt=0, le=10)
    redis_cancel_channel: str = Field(default="edunexus:ai-agent:run-cancel", min_length=1)

    elasticsearch_url: str | None = "http://127.0.0.1:9200"
    elasticsearch_index: str = "edunexus_ai_agent_documents"

    model_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    model_api_key: str | None = None
    chat_model: str = "qwen-plus"
    embedding_model: str = "text-embedding-v3"
    model_temperature: float = 0.2
    model_stream_usage: bool = True
    chat_history_max_messages: int = Field(default=10, ge=0, le=100)
    # 会话摘要开关：启用前需创建 chat_session_memory 表；关闭时使用原来的近期消息策略。
    context_memory_enabled: bool = False
    long_term_memory_enabled: bool = False
    # 应用输入上限；还要同时满足模型本身的输入与上下文窗口限制。
    context_input_max_tokens: int = Field(default=16000, ge=512)
    # 模型窗口包含输入和输出，配置值需要与实际使用的模型匹配。
    model_context_max_tokens: int = Field(default=32768, ge=1024)
    model_input_max_tokens: int | None = Field(default=None, ge=512)
    # 为回答保留的空间，同时作为模型 max_tokens；安全余量用于降低估算误差风险。
    context_output_reserved_tokens: int = Field(default=4096, ge=128)
    context_safety_tokens: int = Field(default=1024, ge=0)
    # 路由和摘要分别限制完整输入，系统提示和 JSON Schema 也要计入。
    routing_input_max_tokens: int = Field(default=6000, ge=512)
    summary_input_max_tokens: int = Field(default=8000, ge=512)
    # 未摘要原文超过该估算阈值时考虑压缩；实际原文预算更小时会提前触发。
    summary_trigger_tokens: int = Field(default=4000, ge=1)
    # 压缩后保留的原文目标小于触发值，给后续聊天留空间，避免每一轮都重新摘要。
    recent_history_target_tokens: int = Field(default=2000, ge=1)
    # 按 request_id 把问答归为一轮；最多保留这些轮次，超出 token 预算时可以更少。
    recent_history_target_turns: int = Field(default=4, ge=0, le=20)
    # 摘要文字与事实 JSON 合用的预算，不是二者各有一份。
    summary_max_tokens: int = Field(default=1000, ge=64)
    # 历史原文补查有独立的总大小、命中条数和查询超时限制。
    history_recall_max_tokens: int = Field(default=2000, ge=64)
    history_recall_top_k: int = Field(default=3, ge=1, le=3)
    history_recall_timeout_seconds: float = Field(default=3, gt=0, le=15)
    business_state_max_tokens: int = Field(default=500, ge=64)  # 本次携带的课程状态预算。
    # 单次调用、单个请求总时间、总调用次数分别设限；长消息分片也计入调用次数。
    summary_timeout_seconds: float = Field(default=15, gt=0, le=60)
    summary_request_timeout_seconds: float = Field(default=30, gt=0, le=120)
    summary_max_batches: int = Field(default=6, ge=1, le=50)
    # 数据库单次最多读多少条、每条多少字符；字符读取上限不等于 token 压缩阈值。
    context_history_page_size: int = Field(default=64, ge=2, le=128)
    context_message_chunk_chars: int = Field(default=2000, ge=128, le=8000)
    read_tool_singleflight_enabled: bool = True

    course_service_url: str = "http://127.0.0.1:8086"
    search_service_url: str = "http://127.0.0.1:8083"
    trade_service_url: str = "http://127.0.0.1:8088"
    learning_service_url: str = "http://127.0.0.1:8090"
    promotion_service_url: str = "http://127.0.0.1:8092"
    service_timeout_seconds: float = Field(default=5.0, gt=0)
    tool_confirmation_ttl_seconds: int = Field(default=600, ge=60, le=3600)
    tool_max_rounds: int = Field(default=4, ge=1, le=8)

    session_title: str = "EduNexus 智能学习平台 AI 助手"
    session_description: str = "课程咨询、推荐、知识问答和购买辅助"

    @model_validator(mode="after")
    def valid_context_window(self):
        """确保扣掉回答预留和安全余量后，模型窗口仍有空间接收输入。"""
        if self.model_context_max_tokens <= self.context_output_reserved_tokens + self.context_safety_tokens:
            raise ValueError("模型上下文上限必须大于输出预留与安全余量之和")
        return self
    @field_validator("dev_user_id", mode="before")
    @classmethod
    def empty_optional_integer(cls, value):
        """加载、校验或转换服务的基础配置与上下文。"""
        return None if value == "" else value

    session_examples: list[dict[str, str]] = [
        {"title": "课程推荐", "describe": "推荐适合零基础学习的 Java 课程"},
        {"title": "课程咨询", "describe": "这门课程包含哪些内容？"},
        {"title": "知识问答", "describe": "解释一下 Redis 缓存穿透"},
    ]


@lru_cache
def get_settings() -> Settings:
    """加载、校验或转换服务的基础配置与上下文。"""
    return Settings()
