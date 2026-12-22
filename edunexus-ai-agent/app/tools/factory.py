from app.tools.business import BusinessTools
from app.tools.governance import (
    ActionItemsArgs,
    CourseIdArgs,
    EmptyArgs,
    LearningPageArgs,
    PrePlaceOrderArgs,
    RiskLevel,
    SearchCoursesArgs,
    ToolContext,
    ToolRegistry,
    ToolSpec,
)


def build_tool_registry(tools: BusinessTools) -> ToolRegistry:
    """构建业务工具注册表，并为每个工具绑定服务端可信上下文。"""
    async def search_courses(args: SearchCoursesArgs, context: ToolContext):
        """使用服务端注入的用户身份执行课程搜索。"""
        return await tools.search_courses(
            args.keyword, args.page_no, args.page_size, context.user_id, context.request_id
        )

    async def query_course(args: CourseIdArgs, context: ToolContext):
        """使用服务端注入的请求上下文查询课程详情。"""
        return await tools.query_course(args.course_id, context.user_id, context.request_id)

    async def query_learning_progress(args: CourseIdArgs, context: ToolContext):
        """使用当前登录用户身份查询其学习进度。"""
        return await tools.query_learning_progress(
            args.course_id, context.user_id, context.request_id
        )

    async def pre_place_order(args: PrePlaceOrderArgs, context: ToolContext):
        """为当前用户生成无写入副作用的订单预览。"""
        return await tools.pre_place_order(args.course_ids, context.user_id, context.request_id)

    # 使用已校验的分页参数和服务端用户身份查询当前用户课程。
    async def query_my_lessons(args: LearningPageArgs, context: ToolContext):
        return await tools.query_my_lessons(
            args.page_no, args.page_size, context.user_id, context.request_id
        )

    # 注入服务端用户及请求标识，查询最近学习的课程。
    async def query_current_lesson(args: EmptyArgs, context: ToolContext):
        del args
        return await tools.query_current_lesson(context.user_id, context.request_id)

    # 使用分页参数和服务端身份查询当前用户的学习计划。
    async def query_learning_plans(args: LearningPageArgs, context: ToolContext):
        return await tools.query_learning_plans(
            args.page_no, args.page_size, context.user_id, context.request_id
        )

    # 注入当前用户身份查询今日积分，不接受模型提供身份参数。
    async def query_today_points(args: EmptyArgs, context: ToolContext):
        del args
        return await tools.query_today_points(context.user_id, context.request_id)

    # 使用分页参数和服务端身份聚合当前用户的学习概览。
    async def query_learning_overview(args: LearningPageArgs, context: ToolContext):
        return await tools.query_learning_overview(
            args.page_no, args.page_size, context.user_id, context.request_id
        )

    # 注入服务端身份并按指定条数上限查询当前用户待办事项。
    async def query_my_action_items(args: ActionItemsArgs, context: ToolContext):
        return await tools.query_my_action_items(
            args.max_items, context.user_id, context.request_id
        )

    # 以服务端用户身份查询待支付订单，不向模型开放用户标识参数。
    async def query_pending_orders(args: EmptyArgs, context: ToolContext):
        del args
        return await tools.query_pending_orders(context.user_id, context.request_id)

    # 以服务端用户身份查询临期优惠券，不接受额外查询参数。
    async def query_expiring_coupons(args: EmptyArgs, context: ToolContext):
        del args
        return await tools.query_expiring_coupons(context.user_id, context.request_id)

    return ToolRegistry(
        [
            ToolSpec(
                "search_courses",
                "按关键词搜索当前用户可见的已上架课程",
                RiskLevel.READ_ONLY,
                frozenset({"recommend", "consult", "buy"}),
                SearchCoursesArgs,
                search_courses,
            ),
            ToolSpec(
                "query_course",
                "根据课程 ID 查询课程详情",
                RiskLevel.READ_ONLY,
                frozenset({"recommend", "consult", "buy"}),
                CourseIdArgs,
                query_course,
            ),
            ToolSpec(
                "query_learning_progress",
                "查询当前登录用户在指定课程的学习进度",
                RiskLevel.READ_ONLY,
                frozenset({"consult"}),
                CourseIdArgs,
                query_learning_progress,
            ),
            ToolSpec(
                "query_my_lessons",
                "分页查询当前登录用户的课表、学习状态和有效期，无需课程 ID",
                RiskLevel.READ_ONLY,
                frozenset({"consult"}),
                LearningPageArgs,
                query_my_lessons,
            ),
            ToolSpec(
                "query_current_lesson",
                "查询当前登录用户最近正在学习的课程和最近学习小节，无需课程 ID",
                RiskLevel.READ_ONLY,
                frozenset({"consult"}),
                EmptyArgs,
                query_current_lesson,
            ),
            ToolSpec(
                "query_learning_plans",
                "分页查询当前登录用户本周学习计划和完成情况，无需课程 ID",
                RiskLevel.READ_ONLY,
                frozenset({"consult"}),
                LearningPageArgs,
                query_learning_plans,
            ),
            ToolSpec(
                "query_today_points",
                "查询当前登录用户今日积分来源和上限，无需课程 ID",
                RiskLevel.READ_ONLY,
                frozenset({"consult"}),
                EmptyArgs,
                query_today_points,
            ),
            ToolSpec(
                "query_learning_overview",
                "一次查询当前登录用户的学习概览，包含课表、最近课程、本周计划、今日积分和风险提醒，无需课程 ID",
                RiskLevel.READ_ONLY,
                frozenset({"consult"}),
                LearningPageArgs,
                query_learning_overview,
            ),
            ToolSpec(
                "query_my_action_items",
                "查询当前登录用户今天最应处理的 3 至 5 条学习、订单、优惠券和积分待办；每条结果均带真实数据来源，无需业务 ID",
                RiskLevel.READ_ONLY,
                frozenset({"consult"}),
                ActionItemsArgs,
                query_my_action_items,
            ),
            ToolSpec(
                "query_pending_orders",
                "查询当前登录用户状态为待支付的订单，无需订单 ID",
                RiskLevel.READ_ONLY,
                frozenset({"consult", "buy"}),
                EmptyArgs,
                query_pending_orders,
            ),
            ToolSpec(
                "query_expiring_coupons",
                "查询当前登录用户七天内到期的未使用优惠券，无需优惠券 ID",
                RiskLevel.READ_ONLY,
                frozenset({"consult", "buy"}),
                EmptyArgs,
                query_expiring_coupons,
            ),
            ToolSpec(
                "pre_place_order",
                "试算课程价格和优惠并生成订单预览，不会创建订单",
                RiskLevel.PREVIEW,
                frozenset({"buy"}),
                PrePlaceOrderArgs,
                pre_place_order,
            ),
        ]
    )
