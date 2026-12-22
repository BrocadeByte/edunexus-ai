from datetime import datetime, timedelta

import httpx
import pytest
import respx

from app.clients.learning import LearningClient
from app.services.learning_overview import (
    build_learning_overview,
    render_learning_overview_markdown,
)
from app.tools.factory import build_tool_registry
from app.tools.governance import ToolArgumentsError, ToolContext, ToolExecutor


# 验证学习客户端各接口的分页参数和身份请求头符合 Java 查询约定。
async def test_learning_client_matches_java_query_contract() -> None:
    with respx.mock(base_url="http://learning-service") as router:
        lessons = router.get("/lessons/page").mock(
            return_value=httpx.Response(
                200, json={"code": 200, "data": {"total": 0, "pages": 0, "list": []}}
            )
        )
        current = router.get("/lessons/now").mock(
            return_value=httpx.Response(200, content=b"")
        )
        plans = router.get("/lessons/plans").mock(
            return_value=httpx.Response(
                200, json={"code": 200, "data": {"total": 0, "pages": 0, "list": []}}
            )
        )
        points = router.get("/points/today").mock(
            return_value=httpx.Response(200, json={"code": 200, "data": []})
        )
        client = LearningClient("http://learning-service", 1)
        try:
            await client.my_lessons(2, 30, 42, "overview-request")
            assert await client.current_lesson(42, "overview-request") is None
            await client.learning_plans(2, 30, 42, "overview-request")
            await client.today_points(42, "overview-request")
        finally:
            await client.close()

    assert dict(lessons.calls[0].request.url.params) == {"pageNo": "2", "pageSize": "30"}
    assert dict(plans.calls[0].request.url.params) == {"pageNo": "2", "pageSize": "30"}
    assert current.calls[0].request.url.query == b""
    assert points.calls[0].request.url.query == b""
    for route in (lessons, current, plans, points):
        request = route.calls[0].request
        assert request.headers["user-info"] == "42"
        assert request.headers["x-request-id"] == "overview-request"


# 验证学习概览的统计、课程风险排序、来源信息及中文展示结果。
def test_learning_overview_calculates_summary_and_alerts() -> None:
    now = datetime(2026, 7, 31, 12, 0, 0)
    lessons = {
        "total": 2,
        "pages": 1,
        "list": [
            {
                "id": 101,
                "courseId": 1,
                "courseName": "Java 高级",
                "status": 1,
                "learnedSections": 8,
                "sections": 40,
                "latestLearnTime": (now - timedelta(days=20)).isoformat(),
                "expireTime": (now + timedelta(days=5)).isoformat(),
                "weekFreq": 7,
            },
            {
                "id": 102,
                "courseId": 2,
                "courseName": "Redis 入门",
                "status": 0,
                "learnedSections": 0,
                "sections": 20,
                "createTime": (now - timedelta(days=18)).isoformat(),
                "expireTime": (now - timedelta(days=2)).isoformat(),
            },
            {
                "id": 103,
                "courseId": 3,
                "courseName": "已学完课程",
                "status": 2,
                "learnedSections": 10,
                "sections": 10,
                "latestLearnTime": (now - timedelta(days=30)).isoformat(),
                "expireTime": (now - timedelta(days=10)).isoformat(),
            },
        ],
    }
    current = {
        "courseId": 1,
        "courseName": "Java 高级",
        "latestSectionName": "线程池",
        "latestSectionIndex": 9,
    }
    plans = {
        "weekPoints": 12,
        "weekFinished": 2,
        "weekTotalPlan": 7,
        "total": 1,
        "pages": 1,
        "list": [
            {
                "courseId": 1,
                "courseName": "Java 高级",
                "weekFreq": 7,
                "weekLearnedSections": 2,
                "latestLearnTime": (now - timedelta(days=20)).isoformat(),
            }
        ],
    }
    points = [
        {"type": "课程学习", "points": 10, "maxPoints": 50},
        {"type": "课程问答", "points": 5, "maxPoints": 20},
    ]

    result = build_learning_overview(lessons, current, plans, points, now=now)

    assert result["summary"] == {
        "courseCount": 2,
        "currentCourseName": "Java 高级",
        "weekFinishedSections": 2,
        "weekPlannedSections": 7,
        "weekCompletionRate": 29,
        "todayPoints": 15,
    }
    assert result["lessons"][0]["latestSectionName"] == "线程池"
    assert result["alerts"]["expiringSoon"] == [
        {"courseId": 1, "courseName": "Java 高级", "daysUntilExpiry": 5}
    ]
    assert result["alerts"]["expired"] == [
        {"courseId": 2, "courseName": "Redis 入门", "expiredDays": 2}
    ]
    assert {item["courseId"] for item in result["alerts"]["inactive"]} == {1, 2}
    assert result["alerts"]["planBehind"] == [
        {
            "courseId": 1,
            "courseName": "Java 高级",
            "expectedSections": 5,
            "weekLearnedSections": 2,
        }
    ]
    assert [risk["riskType"] for risk in result["risks"]] == [
        "EXPIRED",
        "EXPIRING_SOON",
        "PLAN_BEHIND",
        "INACTIVE",
        "INACTIVE",
    ]
    assert result["risks"][1] == {
        "riskType": "EXPIRING_SOON",
        "priority": "HIGH",
        "score": 90,
        "courseId": 1,
        "courseName": "Java 高级",
        "progress": 20,
        "expireTime": (now + timedelta(days=5)).isoformat(),
        "reason": "Java 高级将在 5 天后到期",
        "nextStep": "前往个人中心 > 我的课程继续学习",
        "source": {
            "tool": "query_learning_overview",
            "source": "lessons",
            "endpoint": "GET /lessons/page",
        },
    }

    markdown = render_learning_overview_markdown(result)
    assert "Java 高级" in markdown
    assert "当前进度：20%" in markdown
    assert "到期时间：2026-08-05" in markdown
    assert "下一步：继续学习“线程池”" in markdown


# 验证没有学习数据时返回明确空状态，不生成泛化学习建议。
def test_learning_overview_returns_understandable_empty_state() -> None:
    result = build_learning_overview(
        {"total": 0, "pages": 0, "list": []},
        None,
        {"weekFinished": 0, "weekTotalPlan": 0, "list": []},
        [],
    )

    assert result["status"] == "empty"
    assert result["summary"]["courseCount"] == 0
    assert result["weeklyPlan"]["completionRate"] == 0
    assert result["todayPoints"] == {"total": 0, "items": []}
    assert result["emptyStates"] == [
        "当前课表为空，还没有已报名课程",
        "本周暂无学习计划",
        "今日暂无积分记录",
    ]
    assert "泛化建议" not in render_learning_overview_markdown(result)


# 验证部分数据源不可用时仍展示真实可用数据并注明缺失来源。
def test_learning_overview_reports_unavailable_sources_with_real_remaining_data() -> None:
    result = build_learning_overview(
        {
            "total": 1,
            "list": [
                {
                    "courseId": 7,
                    "courseName": "Java 并发",
                    "status": 1,
                    "learnedSections": 2,
                    "sections": 10,
                    "expireTime": "2026-08-20T00:00:00",
                }
            ],
        },
        None,
        None,
        None,
        unavailable_sources=[
            {
                "source": "learningPlans",
                "tool": "query_learning_overview",
                "endpoint": "GET /lessons/plans",
                "errorType": "ReadTimeout",
            }
        ],
    )

    markdown = render_learning_overview_markdown(result)
    assert result["status"] == "partial"
    assert "Java 并发" in markdown
    assert "暂时无法读取：学习计划" in markdown


# 验证课表读取失败时提示无法完整判断，而不误称没有临期课程。
def test_expiring_course_answer_does_not_claim_empty_when_lessons_are_unavailable() -> None:
    result = build_learning_overview(
        None,
        None,
        {"list": []},
        [],
        unavailable_sources=[
            {
                "source": "lessons",
                "tool": "query_learning_overview",
                "endpoint": "GET /lessons/page",
                "errorType": "ConnectError",
            }
        ],
    )

    markdown = render_learning_overview_markdown(result, risks_only=True)

    assert "暂时无法完整判断" in markdown
    assert "当前没有七天内到期" not in markdown
    assert "暂时无法读取：课表" in markdown


class OverviewTools:
    # 初始化学习概览工具替身的调用记录。
    def __init__(self) -> None:
        self.calls = []

    # 记录分页参数及服务端身份，并返回空学习概览。
    async def query_learning_overview(
        self, page_no, page_size, user_id, request_id
    ):
        self.calls.append((page_no, page_size, user_id, request_id))
        return {"status": "empty", "lessons": []}


# 验证学习概览工具无需课程标识即可查询，并注入当前用户身份。
async def test_overview_tool_needs_no_course_id_and_injects_current_user() -> None:
    tools = OverviewTools()
    executor = ToolExecutor(build_tool_registry(tools), session_factory=None)
    context = ToolContext("request-1", "session-1", 42, "consult")

    result = await executor.execute(
        "query_learning_overview", {"pageNo": 2, "pageSize": 10}, context
    )

    assert result == {"status": "empty", "lessons": []}
    assert tools.calls == [(2, 10, 42, "request-1")]

    with pytest.raises(ToolArgumentsError):
        await executor.execute(
            "query_learning_overview", {"sortBy": "user_id"}, context
        )
