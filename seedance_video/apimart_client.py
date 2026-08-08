"""API Mart Seedance 2.5 HTTP 客户端。"""

from __future__ import annotations

from typing import Any, Dict, Iterable, Optional
import json

import httpx

from .errors import (
    ApiMartAuthenticationError,
    ApiMartError,
    ApiMartInvalidRequestError,
    ApiMartPaymentRequiredError,
    ApiMartPermissionError,
    ApiMartProtocolError,
    ApiMartRateLimitError,
    ApiMartServerError,
    ApiMartSubmitUnknownError,
)
from .models import GenerationRequest, TaskSnapshot, VENDOR_IN_PROGRESS_STATUSES, VENDOR_TERMINAL_STATUSES, VideoResult


class ApiMartClient:
    """封装视频提交、任务查询和结果下载。"""

    def __init__(self, config: Any, *, transport: Optional[httpx.AsyncBaseTransport] = None) -> None:
        self.config = config
        base_url = str(config.base_url).rstrip("/")
        if not base_url.startswith("https://") and transport is None:
            raise ValueError("API Mart 根地址必须使用 HTTPS")
        timeout = httpx.Timeout(
            timeout=float(config.request_timeout_seconds),
            connect=float(config.connect_timeout_seconds),
        )
        self._client = httpx.AsyncClient(base_url=base_url, timeout=timeout, transport=transport)

    async def close(self) -> None:
        await self._client.aclose()

    async def submit(self, request: GenerationRequest) -> str:
        """提交生成请求并返回供应商任务 ID。"""

        payload = request.to_payload(model=str(self.config.model))
        try:
            response = await self._client.post(
                "/v1/videos/generations",
                json=payload,
                headers=self._headers(),
            )
        except (httpx.ConnectError, httpx.ReadTimeout, httpx.WriteError, httpx.RemoteProtocolError) as exc:
            raise ApiMartSubmitUnknownError(
                "提交视频任务时连接中断，无法确认供应商是否已创建任务",
                error_type="submit_unknown",
            ) from exc
        data = self._decode_response(response)
        rows = data.get("data")
        if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
            raise ApiMartProtocolError("提交响应缺少 data[0]", error_type="protocol_error")
        task_id = str(rows[0].get("task_id") or "").strip()
        if not task_id:
            raise ApiMartProtocolError("提交响应缺少 task_id", error_type="protocol_error")
        return task_id

    async def upload_image(self, content: bytes, *, filename: str, content_type: str) -> str:
        """上传聊天图片并返回可用于视频生成的临时 HTTPS URL。"""

        try:
            response = await self._client.post(
                "/v1/uploads/images",
                files={"file": (filename, content, content_type)},
                headers=self._auth_headers(),
            )
        except (httpx.ConnectError, httpx.ReadTimeout, httpx.WriteError, httpx.RemoteProtocolError) as exc:
            raise ApiMartServerError("上传视频参考图片时网络异常", error_type="network_error") from exc
        payload = self._decode_response(response)
        data = payload.get("data", payload)
        if not isinstance(data, dict):
            raise ApiMartProtocolError("图片上传响应不是对象", error_type="protocol_error")
        url = str(data.get("url") or "").strip()
        if not url.startswith("https://"):
            raise ApiMartProtocolError("图片上传响应缺少 HTTPS URL", error_type="protocol_error")
        return url

    async def get_task(self, task_id: str) -> TaskSnapshot:
        """查询并规范化供应商任务快照。"""

        try:
            response = await self._client.get(
                f"/v1/tasks/{task_id}",
                params={"language": "zh"},
                headers=self._headers(),
            )
        except (httpx.ConnectError, httpx.ReadTimeout, httpx.RemoteProtocolError) as exc:
            raise ApiMartServerError("查询视频任务时网络异常", error_type="network_error") from exc
        payload = self._decode_response(response)
        task_data = payload.get("data", payload)
        if not isinstance(task_data, dict):
            raise ApiMartProtocolError("任务响应 data 不是对象", error_type="protocol_error")
        status = str(task_data.get("status") or "").strip().lower()
        if status == "submitted":
            status = "pending"
        allowed = VENDOR_IN_PROGRESS_STATUSES | VENDOR_TERMINAL_STATUSES
        if status not in allowed:
            raise ApiMartProtocolError(f"未知供应商任务状态：{status or '<empty>'}", error_type="protocol_error")
        progress = _safe_int(task_data.get("progress"), 0)
        error_message = self._extract_task_error(task_data)
        videos = self._extract_videos(task_data)
        return TaskSnapshot(
            status=status,
            progress=max(0, min(100, progress)),
            videos=videos,
            error_message=error_message,
            response_shape=self._describe_shape(task_data),
            raw_data=task_data,
        )

    async def download(self, url: str, *, max_bytes: int, timeout_seconds: float) -> tuple[bytes, str]:
        """限量下载视频或尾帧，不携带供应商认证头。"""

        if not url.startswith("https://"):
            raise ValueError("下载地址必须使用 HTTPS")
        chunks = bytearray()
        timeout = httpx.Timeout(timeout_seconds)
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True, max_redirects=5) as client:
            async with client.stream("GET", url) as response:
                response.raise_for_status()
                content_length = _safe_int(response.headers.get("content-length"), 0)
                if content_length > max_bytes:
                    raise ValueError(f"结果文件超过发送上限：{content_length} > {max_bytes}")
                async for chunk in response.aiter_bytes():
                    chunks.extend(chunk)
                    if len(chunks) > max_bytes:
                        raise ValueError(f"结果文件超过发送上限：{max_bytes}")
                return bytes(chunks), response.headers.get("content-type", "")

    def _headers(self) -> Dict[str, str]:
        return {**self._auth_headers(), "Content-Type": "application/json"}

    def _auth_headers(self) -> Dict[str, str]:
        api_key = str(self.config.api_key).strip()
        if not api_key:
            raise ApiMartAuthenticationError("API Mart API Key 未配置", error_type="authentication_error")
        return {"Authorization": f"Bearer {api_key}"}

    def _decode_response(self, response: httpx.Response) -> Dict[str, Any]:
        retry_after = response.headers.get("retry-after")
        try:
            payload = response.json()
        except json.JSONDecodeError as exc:
            if response.status_code >= 400:
                self._raise_http_error(response.status_code, {}, retry_after)
            raise ApiMartProtocolError("API Mart 返回了非 JSON 响应", error_type="protocol_error") from exc
        if not isinstance(payload, dict):
            raise ApiMartProtocolError("API Mart 响应不是 JSON 对象", error_type="protocol_error")
        if response.status_code >= 400:
            self._raise_http_error(response.status_code, payload, retry_after)
        code = payload.get("code")
        if isinstance(code, int) and code >= 400:
            self._raise_http_error(code, payload, retry_after)
        return payload

    def _raise_http_error(self, status_code: int, payload: Dict[str, Any], retry_after_raw: Optional[str]) -> None:
        error = payload.get("error")
        error_data = error if isinstance(error, dict) else {}
        message = str(error_data.get("message") or payload.get("message") or f"API Mart 请求失败（HTTP {status_code}）")
        error_type = str(error_data.get("type") or "")
        error_classes = {
            400: ApiMartInvalidRequestError,
            401: ApiMartAuthenticationError,
            402: ApiMartPaymentRequiredError,
            403: ApiMartPermissionError,
        }
        if status_code == 429:
            retry_after: Optional[float] = None
            if retry_after_raw:
                try:
                    retry_after = float(retry_after_raw)
                except ValueError:
                    retry_after = None
            raise ApiMartRateLimitError(message, retry_after=retry_after)
        if status_code >= 500:
            raise ApiMartServerError(message, status_code=status_code, error_type=error_type or "server_error")
        error_class = error_classes.get(status_code, ApiMartError)
        raise error_class(message, status_code=status_code, error_type=error_type)

    @staticmethod
    def _extract_task_error(task_data: Dict[str, Any]) -> str:
        error = task_data.get("error")
        if isinstance(error, dict):
            return str(error.get("message") or error.get("detail") or error.get("code") or "")
        if error:
            return str(error)
        return str(task_data.get("error_message") or task_data.get("fail_reason") or "")

    @staticmethod
    def _extract_videos(task_data: Dict[str, Any]) -> list[VideoResult]:
        result = task_data.get("result")
        if not isinstance(result, dict):
            return []
        candidates = result.get("videos")
        if not isinstance(candidates, list):
            return []
        videos: list[VideoResult] = []
        for item in candidates:
            if isinstance(item, str):
                item = {"url": item}
            if not isinstance(item, dict):
                raise ApiMartProtocolError("result.videos[] 不是对象或 URL", error_type="protocol_error")
            videos.extend(ApiMartClient._parse_video_item(item))
        return videos

    @staticmethod
    def _parse_video_item(item: Dict[str, Any]) -> Iterable[VideoResult]:
        raw_url = item.get("url")
        if isinstance(raw_url, list) and len(raw_url) > 1:
            for value in raw_url:
                if value:
                    copy = dict(item)
                    copy["url"] = value
                    yield VideoResult.from_item(copy)
            return
        yield VideoResult.from_item(item)

    @staticmethod
    def _describe_shape(data: Dict[str, Any]) -> str:
        result = data.get("result")
        result_keys = sorted(result.keys()) if isinstance(result, dict) else []
        return f"data={sorted(data.keys())};result={result_keys}"


def _safe_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default
