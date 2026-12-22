import re
from dataclasses import dataclass, field
from typing import Any


EXPLICIT_COURSE_ID_PATTERN = re.compile(
    r"(?:课程|course)\s*(?:id|ID|编号)?\s*[#：:]?\s*(\d+)", re.IGNORECASE
)


def positive_course_id(value: Any) -> str | None:
    """Normalize one positive course ID without accepting booleans or decimals."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int) and value > 0:
        return str(value)
    if isinstance(value, str) and value.isdigit() and int(value) > 0:
        return str(int(value))
    return None


def explicit_course_ids(text: str) -> set[str]:
    """Read only IDs explicitly labelled as courses in the current objective."""
    return {str(int(value)) for value in EXPLICIT_COURSE_ID_PATTERN.findall(text)}


def tool_course_ids(tool_name: str, data: Any) -> set[str]:
    """Extract course IDs only from course-shaped fields, never nested teacher IDs."""
    candidates: list[Any] = []
    if tool_name == "query_course" and isinstance(data, dict):
        candidates = [data.get("id")]
    elif tool_name == "search_courses" and isinstance(data, dict):
        values = data.get("list")
        if isinstance(values, list):
            candidates = [
                item.get("id") for item in values if isinstance(item, dict)
            ]
    return {
        normalized
        for candidate in candidates
        if (normalized := positive_course_id(candidate)) is not None
    }


@dataclass
class CourseSelectionGuard:
    """Track course identities grounded by successful course tools in one task."""

    explicit_ids: set[str] = field(default_factory=set)
    trusted_ids: set[str] = field(default_factory=set)
    unique_search_ids: set[str] = field(default_factory=set)
    ambiguous_search: bool = False

    # 从工具结果累计可信课程标识，并记录搜索结果是否存在多个候选课程。
    def observe(self, tool_name: str, data: Any) -> None:
        found_ids = tool_course_ids(tool_name, data)
        if tool_name == "search_courses":
            if len(found_ids) == 1:
                self.unique_search_ids = found_ids
                self.trusted_ids.update(found_ids)
            elif len(found_ids) > 1:
                self.ambiguous_search = True
            return
        if tool_name == "query_course" and found_ids <= (
            self.explicit_ids | self.unique_search_ids | self.trusted_ids
        ):
            self.trusted_ids.update(found_ids)

    # 检查预览课程集合是否已获可信依据支持；存在歧义或未选中课程时拒绝授权。
    def authorizes(self, preview_ids: set[str]) -> bool:
        if not preview_ids or self.ambiguous_search:
            return False
        if preview_ids == self.trusted_ids:
            return True
        return (
            bool(self.explicit_ids)
            and preview_ids == self.explicit_ids
            and preview_ids <= self.trusted_ids
        )
