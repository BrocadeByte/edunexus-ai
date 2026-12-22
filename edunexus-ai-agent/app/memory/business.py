"""提取与摘要并列保存的课程状态：已展示的课程 ID、来源和用户明确选择。

这些状态由成功回答的公开参数生成，不靠摘要模型猜测，也不保存价格等实时业务值。
"""
import copy
import re
from datetime import datetime

from app.graph.course_selection import explicit_course_ids, positive_course_id


def resolve_reference(question: str, state: dict) -> dict:
    """结合当前问题和已保存课程状态解析指代；不能确定具体课程时返回 ambiguous。"""
    batches = state.get("display_batches", [])
    explicit = explicit_course_ids(question)
    if len(explicit) == 1:
        course_id = next(iter(explicit))
        known = any(course_id in batch["course_ids"] for batch in batches)
        return {"course_id": course_id, "explicit_selection": known and
                bool(re.search(r"选择|选|买|就要|预览", question))}
    ordinal = re.search(r"第([一二三四五12345])(?:门|个课程|款课程)", question)
    if ordinal:
        if not batches or (len(batches) > 1 and not re.search(r"最近|刚才|最新|最后", question)):
            return {"ambiguous": True}
        if not batches[-1].get("display_order_verified", False):
            # 前端按详情请求完成顺序显示卡片，后端无法确认真实视觉顺序，不能猜“第二门”。
            return {"ambiguous": True, "reason": "client_display_order_unknown"}
        index = "一二三四五".find(ordinal[1]) if not ordinal[1].isdigit() else int(ordinal[1]) - 1
        ids = batches[-1]["course_ids"]
        if index >= len(ids):
            return {"ambiguous": True}
        return {"course_id": ids[index], "source_message_id": batches[-1].get("message_id"),
                "explicit_selection": bool(re.search(r"选择|选|买|就要|预览", question))}
    if re.search(r"这门|那门|选中的", question) and state.get("selected_course_id"):
        return {"course_id": state["selected_course_id"],
                "explicit_selection": bool(re.search(r"买|预览|选择", question))}
    return {}


def prepare_business_state(old: dict, public_params: dict, question: str) -> dict:
    """从成功回答参数准备新的课程状态，先标记 pending，助手消息入库后再补来源编号。"""
    state = copy.deepcopy(old)
    selection = resolve_reference(question, old)
    if selection.get("explicit_selection") and selection.get("course_id"):
        state["selected_course_id"] = selection["course_id"]
        state["selection_source"] = {"pending": True}
    preview_ids = public_params.get("prePlaceOrder", {}).get("courseIds", [])
    if not selection.get("ambiguous") and len(preview_ids) == 1 and re.search(r"买|购买|预览", question):
        # 只有成功通过工具约束的单课程预览结果，才会带出这里使用的公开参数。
        course_id = positive_course_id(preview_ids[0])
        if course_id:
            state["selected_course_id"] = course_id
            state["selection_source"] = {"pending": True}
    # 按服务端发送卡片的顺序提取 ID，并存成数组，避免 MySQL JSON 对象键顺序变化。
    # 这个发送顺序不等于前端实际展示顺序，因此仍标记 display_order_verified=False。
    ids = []
    for key, value in public_params.items():
        if key.startswith("courseInfo_") and isinstance(value, dict):
            course_id = positive_course_id(value.get("id"))
            if course_id and course_id not in ids:
                ids.append(course_id)
    if ids:
        batches = state.get("display_batches", [])
        state["display_batches"] = (batches + [{"course_ids": ids, "pending": True,
            "display_order_verified": False}])[-3:]
    return state


def finalize_business_state(state: dict, message_id: int, sequence: int) -> dict:
    """助手原文写入后，把待定来源替换成真实消息主键、序号和更新时间。"""
    state = copy.deepcopy(state)
    for item in [*state.get("display_batches", []), state.get("selection_source", {})]:
        if item.pop("pending", False):
            item.update(message_id=message_id, sequence=sequence,
                        updated_at=datetime.now().isoformat())
    return state
