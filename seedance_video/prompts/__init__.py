"""视频提示词模板入口。"""

from typing import Any, Dict

from .zh_CN import build_prompt


__all__ = ["build_prompt"]


def request_prompt(operation: str, request_data: Dict[str, Any]) -> str:
    """保留兼容入口。"""

    return build_prompt(operation, request_data)

