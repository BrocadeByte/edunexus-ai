from typing import Any

from app.services.frontend_params import frontend_tool_params


ORDER_PREVIEW_NOTICE = "点击现有立即下单按钮后才会创建订单。"


def render_order_preview_markdown(result: dict[str, Any]) -> str:
    """Render preview prose from the same public amounts used by the portal card."""
    params = frontend_tool_params({"pre_place_order": {"data": result}})
    order = params.get("prePlaceOrder")
    if not isinstance(order, dict):
        return f"订单预览已生成。\n\n{ORDER_PREVIEW_NOTICE}"

    lines = [
        "订单预览已生成：",
        f"- 订单号：{order['orderId']}",
        f"- 总金额：¥{order['totalAmount']:.2f}",
        f"- 优惠金额：¥{order['discountAmount']:.2f}",
        f"- 实付金额：¥{order['payAmount']:.2f}",
    ]
    courses = result.get("courses")
    if isinstance(courses, list):
        names = [
            course.get("name")
            for course in courses
            if isinstance(course, dict)
            and isinstance(course.get("name"), str)
            and course["name"].strip()
        ]
        if names:
            lines.append(f"- 课程：{'、'.join(names)}")
    lines.extend(("", ORDER_PREVIEW_NOTICE))
    return "\n".join(lines)
