from __future__ import annotations

from types import SimpleNamespace

import pytest

from seedance_video.errors import PromptPlanningError
from seedance_video.models import GenerationRequest, VideoOperation
from seedance_video.prompt_planner import PromptPlanningService


class Logger:
    def info(self, *args: object, **kwargs: object) -> None:
        return None

    def warning(self, *args: object, **kwargs: object) -> None:
        return None


class LLM:
    def __init__(self, response: str) -> None:
        self.response = response

    async def generate(self, **kwargs: object) -> dict[str, object]:
        return {"success": True, "response": self.response, "model": "utils-model"}


def plugin(response: str, failure_mode: str = "abort") -> SimpleNamespace:
    return SimpleNamespace(
        config=SimpleNamespace(
            prompt_optimizer=SimpleNamespace(
                prompt_optimizer_enabled=True,
                llm_task_name="utils",
                temperature=0.3,
                max_tokens=4096,
                llm_timeout_seconds=90,
                failure_mode=failure_mode,
            ),
            limits=SimpleNamespace(max_prompt_chars=4000),
        ),
        ctx=SimpleNamespace(llm=LLM(response), logger=Logger()),
    )


@pytest.mark.asyncio
async def test_planner_only_changes_prompt_and_summary() -> None:
    request = GenerationRequest(prompt="猫跑", duration=8, size="9:16")
    planner = PromptPlanningService(
        plugin('{"operation":"text_to_video","summary":"雨夜猫咪","prompt":"一只橘猫在雨夜奔跑，低机位跟拍"}')
    )

    result = await planner.optimize(request)

    assert result.prompt.startswith("一只橘猫")
    assert result.summary == "雨夜猫咪"
    assert result.duration == 8
    assert result.size == "9:16"


@pytest.mark.asyncio
async def test_planner_cannot_change_operation() -> None:
    request = GenerationRequest(prompt="继续", operation=VideoOperation.CONTINUE_FROM_LAST_FRAME)
    planner = PromptPlanningService(
        plugin('{"operation":"text_to_video","summary":"错误","prompt":"错误"}')
    )

    with pytest.raises(PromptPlanningError, match="改变了任务类型"):
        await planner.optimize(request)


@pytest.mark.asyncio
async def test_raw_prompt_fallback_is_for_text_to_video_only() -> None:
    text_request = GenerationRequest(prompt="猫跑")
    text_planner = PromptPlanningService(plugin("not json", failure_mode="raw_prompt"))
    assert await text_planner.optimize(text_request) == text_request

    continuation = GenerationRequest(prompt="继续", operation=VideoOperation.CONTINUE_FROM_LAST_FRAME)
    continuation_planner = PromptPlanningService(plugin("not json", failure_mode="raw_prompt"))
    with pytest.raises(PromptPlanningError):
        await continuation_planner.optimize(continuation)

