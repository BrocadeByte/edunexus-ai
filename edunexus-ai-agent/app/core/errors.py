class AiAgentError(Exception):
    def __init__(self, message: str, status_code: int = 500, code: str = "AI_AGENT_ERROR") -> None:
        """初始化当前对象及其依赖资源。"""
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code


class UnauthorizedError(AiAgentError):
    def __init__(self, message: str = "未登录或登录状态已失效") -> None:
        """初始化当前对象及其依赖资源。"""
        super().__init__(message, 401, "UNAUTHORIZED")


class ForbiddenError(AiAgentError):
    def __init__(self, message: str = "无权访问该会话") -> None:
        """初始化当前对象及其依赖资源。"""
        super().__init__(message, 403, "FORBIDDEN")


class NotFoundError(AiAgentError):
    def __init__(self, message: str = "资源不存在") -> None:
        """初始化当前对象及其依赖资源。"""
        super().__init__(message, 404, "NOT_FOUND")


class ModelUnavailableError(AiAgentError):
    def __init__(self, message: str = "模型服务暂时不可用，请稍后重试") -> None:
        """初始化当前对象及其依赖资源。"""
        super().__init__(message, 503, "MODEL_UNAVAILABLE")

class BusinessServiceError(AiAgentError):
    def __init__(self, message: str, status_code: int = 400) -> None:
        """表示下游业务服务返回的预期业务拒绝。"""
        super().__init__(message, status_code, "BUSINESS_SERVICE_ERROR")
