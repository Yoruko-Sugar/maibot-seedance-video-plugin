"""为 MiniMax H3 尾帧续作提取并上传上一段视频的最后一帧。"""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
import asyncio

import imageio_ffmpeg

from .apimart_client import ApiMartClient


class LastFrameExtractor:
    """使用 FFmpeg 解码视频末尾并上传最后一帧。"""

    def __init__(self, plugin: Any, client: ApiMartClient) -> None:
        self.plugin = plugin
        self.client = client

    async def extract_and_upload(self, video_url: str) -> str:
        """下载供应商视频、提取最后一帧并返回 API Mart 图片 URL。"""

        config = self.plugin.config.generation
        self.plugin.ctx.logger.info("续作视频缺少供应商尾帧，开始本地提取：url=%s", video_url)
        video_bytes, _ = await self.client.download(
            video_url,
            max_bytes=int(config.continuation_video_max_bytes),
            timeout_seconds=float(self.plugin.config.delivery.download_timeout_seconds),
        )
        with TemporaryDirectory(prefix="maibot-h3-frame-") as directory:
            input_path = Path(directory) / "source.mp4"
            output_path = Path(directory) / "last-frame.png"
            await asyncio.to_thread(input_path.write_bytes, video_bytes)
            await self._run_ffmpeg(input_path, output_path)
            if not output_path.is_file() or output_path.stat().st_size == 0:
                raise RuntimeError("FFmpeg 未生成有效的尾帧图片")
            image_bytes = await asyncio.to_thread(output_path.read_bytes)
        url = await self.client.upload_image(image_bytes, filename="last-frame.png", content_type="image/png")
        self.plugin.ctx.logger.info("上一段视频尾帧已提取并上传：bytes=%s", len(image_bytes))
        return url

    async def _run_ffmpeg(self, input_path: Path, output_path: Path) -> None:
        executable = str(self.plugin.config.generation.ffmpeg_executable).strip() or imageio_ffmpeg.get_ffmpeg_exe()
        try:
            process = await asyncio.create_subprocess_exec(
                executable,
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-sseof",
                "-1",
                "-i",
                str(input_path),
                "-an",
                "-vsync",
                "0",
                "-update",
                "1",
                str(output_path),
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
            )
        except FileNotFoundError as exc:
            raise RuntimeError("未找到 FFmpeg 可执行文件；请重新安装插件依赖或填写自定义 FFmpeg 路径") from exc
        try:
            _, stderr = await asyncio.wait_for(
                process.communicate(),
                timeout=float(self.plugin.config.generation.frame_extraction_timeout_seconds),
            )
        except TimeoutError as exc:
            process.kill()
            await process.communicate()
            raise RuntimeError("FFmpeg 提取视频尾帧超时") from exc
        if process.returncode != 0:
            detail = stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"FFmpeg 提取视频尾帧失败：{detail or f'退出码 {process.returncode}'}")
