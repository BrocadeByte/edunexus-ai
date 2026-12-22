from app.services.frontend_params import frontend_tool_params


# 验证课程搜索结果只保留有效且唯一的字符串标识，并限制卡片数量。
def test_course_search_keeps_unique_valid_string_ids_and_limits_cards() -> None:
    courses = [
        {"id": 7},
        {"id": "7"},
        {"id": "0008"},
        {"id": None},
        {"id": True},
        {"id": "undefined"},
        {"id": -1},
        {"id": 9},
        {"id": 10},
        {"id": 11},
        {"id": 12},
    ]

    result = frontend_tool_params({"search_courses": {"data": {"list": courses}}})

    assert result == {
        "courseInfo_7": {"id": "7"},
        "courseInfo_8": {"id": "8"},
        "courseInfo_9": {"id": "9"},
        "courseInfo_10": {"id": "10"},
        "courseInfo_11": {"id": "11"},
    }


# 验证课程详情仅输出一张有效卡片，无效标识不输出卡片。
def test_course_detail_returns_exactly_one_valid_card() -> None:
    assert frontend_tool_params({"query_course": {"data": {"id": 7}}}) == {
        "courseInfo_7": {"id": "7"}
    }
    assert frontend_tool_params({"query_course": {"data": {"id": "undefined"}}}) == {}


# 验证非课程卡片类工具的结果不会直接暴露为前端卡片参数。
def test_non_card_queries_do_not_expose_tool_results() -> None:
    for tool_name in (
        "query_learning_progress",
        "query_learning_overview",
        "query_my_action_items",
        "query_pending_orders",
        "query_expiring_coupons",
        "query_orders",
        "query_order",
        "query_coupons",
        "query_coupon",
    ):
        assert frontend_tool_params({tool_name: {"data": {"id": 7}}}) == {}


# 验证未知平铺参数和无效课程标识不会产生错误的课程请求。
def test_unknown_flat_params_cannot_create_undefined_course_requests() -> None:
    assert frontend_tool_params({"agent": "recommend", "courseId": 7}) == {}
    assert frontend_tool_params({"courseInfo_undefined": {"id": "undefined"}}) == {}


# 验证已公开的课程卡片仍会校验并规范化标识类型。
def test_already_public_course_params_are_validated_and_normalized() -> None:
    assert frontend_tool_params({"courseInfo_7": {"id": 7}}) == {
        "courseInfo_7": {"id": "7"}
    }


# 验证订单预览字段、金额单位和字符串标识符合旧门户卡片协议。
def test_pre_place_order_uses_legacy_portal_contract() -> None:
    result = frontend_tool_params(
        {
            "pre_place_order": {
                "data": {
                    "orderId": 2081030436796014593,
                    "totalAmount": 19900,
                    "discounts": [
                        {
                            "ids": [123],
                            "rules": ["满100减20"],
                            "discountAmount": 2000,
                        }
                    ],
                    "courses": [{"id": 7}, {"id": "8"}],
                },
                "confirmation": {"confirmationToken": "internal-only"},
            }
        }
    )

    assert result == {
        "prePlaceOrder": {
            "count": 2,
            "totalAmount": 199.0,
            "discountAmount": 20.0,
            "couponName": "单券：【满100减20】",
            "payAmount": 179.0,
            "courseIds": ["7", "8"],
            "orderId": "2081030436796014593",
            "couponId": "123",
        }
    }
    order = result["prePlaceOrder"]
    assert all(
        isinstance(order[field], float)
        for field in ("totalAmount", "discountAmount", "payAmount")
    )


# 验证旧订单卡片选择单券优惠方案并正确计算实付金额。
def test_pre_place_order_uses_single_coupon_solution_for_legacy_card() -> None:
    result = frontend_tool_params(
        {
            "pre_place_order": {
                "data": {
                    "orderId": 99,
                    "totalAmount": 20_000,
                    "discounts": [
                        {
                            "ids": [301, 302],
                            "rules": ["满100减20", "折上折"],
                            "discountAmount": 3_000,
                        },
                        {
                            "ids": [301],
                            "rules": ["满100减20"],
                            "discountAmount": 2_000,
                        },
                    ],
                    "courses": [{"id": 7}],
                }
            }
        }
    )

    assert result["prePlaceOrder"]["discountAmount"] == 20.0
    assert result["prePlaceOrder"]["payAmount"] == 180.0
    assert result["prePlaceOrder"]["couponId"] == "301"


# 验证只有叠加券方案时旧卡片不采用不支持的组合优惠。
def test_pre_place_order_ignores_combo_only_coupon_solution() -> None:
    result = frontend_tool_params(
        {
            "pre_place_order": {
                "data": {
                    "orderId": 99,
                    "totalAmount": 20_000,
                    "discounts": [
                        {
                            "ids": [301, 302],
                            "rules": ["满100减20", "折上折"],
                            "discountAmount": 3_000,
                        }
                    ],
                    "courses": [{"id": 7}],
                }
            }
        }
    )

    assert result["prePlaceOrder"]["discountAmount"] == 0.0
    assert result["prePlaceOrder"]["payAmount"] == 200.0
    assert result["prePlaceOrder"]["couponId"] is None


# 验证同时存在订单预览与课程卡片时只输出订单预览。
def test_pre_place_order_takes_precedence_over_course_cards() -> None:
    result = frontend_tool_params(
        {
            "search_courses": {"data": {"list": [{"id": 7}]}},
            "pre_place_order": {
                "data": {
                    "orderId": 99,
                    "totalAmount": 1000,
                    "discounts": [],
                    "courses": [{"id": 7}],
                }
            },
        }
    )

    assert set(result) == {"prePlaceOrder"}


# 验证课程标识无效的订单预览不会输出给前端。
def test_invalid_pre_place_order_is_not_exposed() -> None:
    assert frontend_tool_params(
        {
            "pre_place_order": {
                "data": {
                    "orderId": 99,
                    "totalAmount": 1000,
                    "discounts": [],
                    "courses": [{"id": "undefined"}],
                }
            }
        }
    ) == {}


# 验证已公开的订单预览再次转换时保持字段一致并规范化标识。
def test_already_public_pre_place_order_is_idempotent() -> None:
    public = {
        "prePlaceOrder": {
            "count": 1,
            "totalAmount": 10.0,
            "discountAmount": 0.0,
            "couponName": "",
            "payAmount": 10.0,
            "courseIds": [7],
            "orderId": 99,
            "couponId": None,
        }
    }

    assert frontend_tool_params(public) == {
        "prePlaceOrder": {
            **public["prePlaceOrder"],
            "courseIds": ["7"],
            "orderId": "99",
        }
    }
