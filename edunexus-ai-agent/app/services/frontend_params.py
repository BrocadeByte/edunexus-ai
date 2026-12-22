from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any


MAX_COURSE_CARDS = 5
MAX_ORDER_COURSES = 10


def frontend_tool_params(params: dict[str, Any] | None) -> dict[str, Any]:
    """Convert internal tool results to the contract used by the deployed portal."""
    if not params:
        return {}

    if "pre_place_order" in params:
        order = _pre_place_order(_tool_data(params.get("pre_place_order")))
        return {"prePlaceOrder": order} if order is not None else {}

    recognized_tool_result = False
    course_ids: list[Any] = []

    if "search_courses" in params:
        recognized_tool_result = True
        data = _tool_data(params.get("search_courses"))
        courses = data.get("list") if isinstance(data, dict) else None
        if isinstance(courses, list):
            course_ids.extend(
                course.get("id")
                for course in courses
                if isinstance(course, dict)
            )

    if "query_course" in params:
        recognized_tool_result = True
        data = _tool_data(params.get("query_course"))
        if isinstance(data, dict):
            course_ids.append(data.get("id"))

    # These results have no card contract in the deployed portal.
    non_card_tools = {
        "query_learning_progress",
        "query_my_lessons",
        "query_current_lesson",
        "query_learning_plans",
        "query_today_points",
        "query_learning_overview",
        "query_my_action_items",
        "query_pending_orders",
        "query_expiring_coupons",
        "query_orders",
        "query_order",
        "query_coupons",
        "query_coupon",
    }
    if non_card_tools.intersection(params):
        recognized_tool_result = True

    if recognized_tool_result:
        result: dict[str, Any] = {}
        for course_id in course_ids:
            normalized = _positive_integer_id(course_id)
            if normalized is not None and len(result) < MAX_COURSE_CARDS:
                result[f"courseInfo_{normalized}"] = {"id": normalized}
        return result

    if "prePlaceOrder" in params:
        order = _public_pre_place_order(params.get("prePlaceOrder"))
        return {"prePlaceOrder": order} if order is not None else {}

    result: dict[str, Any] = {}
    for key, value in params.items():
        if not key.startswith("courseInfo_") or not isinstance(value, dict):
            continue
        normalized = _positive_integer_id(value.get("id"))
        if normalized is None or key != f"courseInfo_{normalized}":
            continue
        result[key] = {"id": normalized}
        if len(result) == MAX_COURSE_CARDS:
            break
    return result


# 拆出工具结果的 data 包装层，同时兼容未包装的数据。
def _tool_data(value: Any) -> Any:
    if isinstance(value, dict) and "data" in value:
        return value["data"]
    return value


# 将正整数及其字符串形式规范化为字符串标识，拒绝布尔值和无效标识。
def _positive_integer_id(value: Any) -> str | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return str(value) if value > 0 else None
    if isinstance(value, str) and value.isdigit() and int(value) > 0:
        return str(int(value))
    return None


# 校验原始订单预览并转换为现有门户卡片字段，使用单券优惠并将金额从分换算为元。
def _pre_place_order(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None

    order_id = _positive_integer_id(value.get("orderId"))
    courses = value.get("courses")
    if order_id is None or not isinstance(courses, list):
        return None

    course_ids: list[str] = []
    for course in courses:
        course_id = _positive_integer_id(course.get("id")) if isinstance(course, dict) else None
        if course_id is not None and course_id not in course_ids:
            course_ids.append(course_id)
        if len(course_ids) == MAX_ORDER_COURSES:
            break
    if not course_ids:
        return None

    total_amount = _fen_to_yuan(value.get("totalAmount"))
    if total_amount is None:
        return None

    discounts = value.get("discounts")
    discount = _single_coupon_discount(discounts)
    discount_amount = _fen_to_yuan(discount.get("discountAmount")) if isinstance(discount, dict) else 0.0
    if discount_amount is None or discount_amount < 0 or discount_amount > total_amount:
        return None

    coupon_id = None
    coupon_name = ""
    if isinstance(discount, dict):
        ids = discount.get("ids")
        if isinstance(ids, list) and ids:
            coupon_id = _positive_integer_id(ids[0])
        rules = discount.get("rules")
        if isinstance(rules, list):
            valid_rules = [rule for rule in rules if isinstance(rule, str) and rule.strip()]
            if len(valid_rules) >= 2:
                coupon_name = f"叠加{len(valid_rules)}券：【优惠{discount_amount:.2f}元】"
            elif valid_rules:
                coupon_name = f"单券：【{valid_rules[0]}】"

    pay_amount = float(
        (Decimal(str(total_amount)) - Decimal(str(discount_amount))).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
    )
    return {
        "count": len(course_ids),
        "totalAmount": total_amount,
        "discountAmount": discount_amount,
        "couponName": coupon_name,
        "payAmount": pay_amount,
        "courseIds": course_ids,
        "orderId": order_id,
        "couponId": coupon_id,
    }


# 按返回顺序选择首个仅含一个有效优惠券标识的方案。
def _single_coupon_discount(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, list):
        return None
    for discount in value:
        if not isinstance(discount, dict):
            continue
        ids = discount.get("ids")
        if not isinstance(ids, list) or len(ids) != 1:
            continue
        if _positive_integer_id(ids[0]) is not None:
            return discount
    return None


# 校验并规范化已公开的订单预览卡片，检查课程标识、优惠券及金额关系。
def _public_pre_place_order(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None

    order_id = _positive_integer_id(value.get("orderId"))
    raw_course_ids = value.get("courseIds")
    if order_id is None or not isinstance(raw_course_ids, list):
        return None

    course_ids: list[str] = []
    for value_id in raw_course_ids:
        course_id = _positive_integer_id(value_id)
        if course_id is not None and course_id not in course_ids:
            course_ids.append(course_id)
        if len(course_ids) == MAX_ORDER_COURSES:
            break
    if not course_ids:
        return None

    total_amount = _yuan_amount(value.get("totalAmount"))
    discount_amount = _yuan_amount(value.get("discountAmount"))
    pay_amount = _yuan_amount(value.get("payAmount"))
    if None in {total_amount, discount_amount, pay_amount}:
        return None
    assert total_amount is not None
    assert discount_amount is not None
    assert pay_amount is not None
    expected_pay_amount = float(
        (Decimal(str(total_amount)) - Decimal(str(discount_amount))).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
    )
    if discount_amount > total_amount or pay_amount != expected_pay_amount:
        return None

    coupon_id = value.get("couponId")
    normalized_coupon_id = None if coupon_id is None else _positive_integer_id(coupon_id)
    if coupon_id is not None and normalized_coupon_id is None:
        return None
    coupon_name = value.get("couponName")
    if coupon_name is not None and not isinstance(coupon_name, str):
        return None
    return {
        "count": len(course_ids),
        "totalAmount": total_amount,
        "discountAmount": discount_amount,
        "couponName": coupon_name or "",
        "payAmount": pay_amount,
        "courseIds": course_ids,
        "orderId": order_id,
        "couponId": normalized_coupon_id,
    }


# 将有效且非负的分金额换算为元，按四舍五入保留两位小数。
def _fen_to_yuan(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal, str)):
        return None
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    if not amount.is_finite() or amount < 0:
        return None
    return float((amount / Decimal(100)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


# 校验元金额为有限非负数，并按四舍五入规范为两位小数。
def _yuan_amount(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal, str)):
        return None
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    if not amount.is_finite() or amount < 0:
        return None
    return float(amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
