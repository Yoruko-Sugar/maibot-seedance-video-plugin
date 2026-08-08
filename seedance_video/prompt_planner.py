"""使用 MaiBot 模型优化 MiniMax H3 视频提示词。"""

from __future__ import annotations

from dataclasses import asdict, replace
from typing import Any, Dict
import json

from .errors import PromptPlanningError
from .models import GenerationRequest, VideoOperation
from .prompts import build_prompt


class PromptPlanningService:
    """统一处理指令和 Tool 入口的提示词优化。"""

    def __init__(self, plugin: Any) -> None:
        self.plugin = plugin

    async def optimize(self, request: GenerationRequest, *, enabled: bool = True) -> GenerationRequest:
        config = self.plugin.config.prompt_optimizer
        if not enabled or not config.prompt_optimizer_enabled:
            return request
        source = asdict(request)
        source["operation"] = request.operation.value
        prompt = build_prompt(request.operation.value, source)
        self.plugin.ctx.logger.info("开始优化视频提示词：operation=%s", request.operation.value)
        try:
            result = await self.plugin.ctx.llm.generate(
                prompt=prompt,
                model=str(config.llm_task_name),
                temperature=float(config.temperature),
                max_tokens=int(config.max_tokens),
                rpc_timeout_ms=int(config.llm_timeout_seconds) * 1000,
            )
            if not isinstance(result, dict) or not bool(result.get("success")):
                error = result.get("error") if isinstance(result, dict) else "返回格式无效"
                raise PromptPlanningError(str(error or "提示词优化模型返回失败"))
            response = str(result.get("response") or "").strip()
            if not response:
                raise PromptPlanningError("提示词优化模型返回了空内容")
            data = self._parse_json(response)
            optimized = self._apply_result(request, data)
            optimized.validate(max_prompt_chars=int(self.plugin.config.limits.max_prompt_chars))
            self.plugin.ctx.logger.info(
                "视频提示词优化完成：operation=%s model=%s",
                request.operation.value,
                str(result.get("model") or config.llm_task_name),
            )
            return optimized
        except Exception as exc:
            can_use_raw = request.operation == VideoOperation.TEXT_TO_VIDEO and str(config.failure_mode) == "raw_prompt"
            if can_use_raw:
                self.plugin.ctx.logger.warning("视频提示词优化失败，按配置使用原始提示词：%s", exc)
                return request
            if isinstance(exc, PromptPlanningError):
                raise
            raise PromptPlanningError(f"视频提示词优化失败：{exc}") from exc

    @staticmethod
    def _parse_json(response: str) -> Dict[str, Any]:
        normalized = response.strip()
        if normalized.startswith("```"):
            lines = normalized.splitlines()
            if len(lines) >= 3 and lines[-1].strip() == "```":
                normalized = "\n".join(lines[1:-1])
                if normalized.lstrip().startswith("json"):
                    normalized = normalized.lstrip()[4:].lstrip()
        try:
            data = json.loads(normalized)
        except json.JSONDecodeError as exc:
            raise PromptPlanningError("提示词优化模型未返回合法 JSON") from exc
        if not isinstance(data, dict):
            raise PromptPlanningError("提示词优化结果必须是 JSON 对象")
        unknown = set(data) - {"operation", "summary", "prompt"}
        if unknown:
            raise PromptPlanningError(f"提示词优化结果包含未知字段：{', '.join(sorted(unknown))}")
        return data

    @staticmethod
    def _apply_result(request: GenerationRequest, data: Dict[str, Any]) -> GenerationRequest:
        operation = str(data.get("operation") or "")
        if operation != request.operation.value:
            raise PromptPlanningError("提示词优化模型改变了任务类型")
        prompt = str(data.get("prompt") or "").strip()
        summary = str(data.get("summary") or "").strip()
        if not prompt:
            raise PromptPlanningError("提示词优化结果缺少 prompt")
        if len(summary) > 60:
            raise PromptPlanningError("提示词优化 summary 超过 60 个字符")
        return replace(request, prompt=prompt, summary=summary or request.summary)
