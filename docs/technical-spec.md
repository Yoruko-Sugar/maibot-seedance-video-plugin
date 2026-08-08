# MiniMax H3 视频工坊技术功能文档

## 1. 目标

插件通过 API Mart `MiniMax-H3` 接口为 MaiBot 提供视频生成能力，并保持命令、自然语言 Tool、异步任务、历史记录和发送链路统一。

供应商文档：[MiniMax H3 视频生成](https://docs.apimart.ai/cn/api-reference/videos/minimax-h3/generation)

本版本不实现 `MiniMax-H3-Regeneration` 2K 升级，也不模拟供应商未提供的视频编辑和时间延长能力。

## 2. 能力范围

| 业务动作 | API 模式 | 说明 |
| --- | --- | --- |
| 文生视频 | T2V | 仅传提示词，使用明确宽高比 |
| 图片动起来 | I2V | 单张图片作为 `first_frame` |
| 首帧生成 | I2V | 显式指定 `first_frame` |
| 首尾帧生成 | I2V | 显式指定 `first_frame`、`last_frame` |
| 多模态参考 | R2V | 参考图片、视频和音频 |
| 视频续作 | I2V | 从上一段视频提取最后一帧，作为下一段首帧 |
| 状态、历史、重发 | 本地能力 | 复用 SQLite 任务和投递记录 |

## 3. API 请求

提交接口：`POST /v1/videos/generations`

基础字段：

```json
{
  "model": "MiniMax-H3",
  "prompt": "完整视频提示词",
  "duration": 5,
  "resolution": "768P",
  "aspect_ratio": "16:9",
  "watermark": false
}
```

约束：

- `duration`：4～15 秒。
- `resolution`：`768P`、`2K`。
- `aspect_ratio`：`21:9`、`16:9`、`4:3`、`1:1`、`3:4`、`9:16` 或参考模式下的 `adaptive`。
- 文生视频的 `adaptive` 在序列化时规范为 `16:9`。
- 首帧或尾帧生成不发送 `aspect_ratio`，比例由图片决定。
- 图片最多 9 张，视频最多 3 个，音频最多 3 段。
- 参考音频必须搭配参考图片或视频。
- `first_frame`、`last_frame` 不能与参考图、参考视频或参考音频混用。

已移除的 Seedance 专属参数：

- `generate_audio`
- `output_format`
- `return_last_frame`
- `web_search`
- `seed`
- `extend_direction`

## 4. 图片角色

插件使用 `image_with_roles` 明确图片语义：

```json
{
  "image_with_roles": [
    {"url": "https://example.com/first.png", "role": "first_frame"},
    {"url": "https://example.com/last.png", "role": "last_frame"}
  ]
}
```

普通 `image_urls` 始终表示 `reference_image`，不能根据图片数量推断首尾帧。

## 5. 尾帧续作

续作来源按以下顺序解析：

1. 当前请求显式提供的一张首帧图片。
2. 当前请求显式提供或引用的一段来源视频。
3. 指定本地任务 ID 的第一个视频结果。
4. 当前用户在当前聊天最近完成的视频结果。

如果任务结果已有 `last_frame_url`，直接使用。否则：

1. 限量下载来源视频。
2. 在独立临时目录运行配置的 FFmpeg。
3. 从视频最后一秒开始解码，持续覆盖同一 PNG，最终保留最后解码帧。
4. 上传 PNG 到 API Mart 图片上传接口。
5. 清除来源视频引用，绑定为新请求的 `first_frame`。

临时目录在成功或失败后自动清理。FFmpeg 不存在、超时、返回非零退出码或未产生图片时必须完整暴露错误，不得自动改用参考视频生成。

## 6. 自然语言工具边界

Tool 动作：

- `generate`
- `animate_image`
- `reference_generate`
- `continue_video`
- `get_status`
- `resend_result`
- `show_history`
- `show_help`

工具提示词必须按最终产物区分媒体类型：静态图不调用视频工具，独立歌曲或音效不调用视频工具。`animate_image` 只能绑定一张首帧图片；`reference_generate` 使用参考素材语义；`continue_video` 使用尾帧接力语义。

## 7. 提示词优化

提示词优化只允许改变 `prompt` 和 `summary`，不得改变操作、时长、比例、分辨率、水印和素材角色。中文、英文、日文模板保持规则一致。

续作提示词必须强调人物、环境、光线、镜头位置、运镜和动作连续。参考生成提示词应指出每项素材用于视觉、动作还是声音特征。

## 8. 异步任务

提交成功后保存供应商任务 ID，并立即返回本地任务 ID。后台轮询 `/v1/tasks/{task_id}`，支持 `submitted`、`pending`、`processing`、`completed`、`failed`、`cancelled`。

当状态已完成但 `result.videos[]` 尚未同步时，在配置宽限时间内继续查询。重启时恢复尚未终止的本地任务。

## 9. 配置默认值

- 模型：`MiniMax-H3`，只读。
- 时长：5 秒。
- 比例：`16:9`。
- 分辨率：`768P`。
- 水印：关闭。
- FFmpeg：默认使用 `imageio-ffmpeg` 依赖自带的可执行文件，可配置自定义路径。
- 续作来源视频上限：100 MiB。
- 尾帧提取超时：120 秒。

配置版本为 `0.2.2`。加载 0.1.x 配置时，旧模型标识会迁移为 `MiniMax-H3`，`480p/720p` 会迁移为 `768P`。

视频结果默认使用 `send.custom("video", {"url": video_url})` 发送为 QQ 原生视频。配置可独立选择原生视频或普通文件消息，以及 URL 或 Base64 传输方式；MOV 默认按普通文件处理。

## 10. 数据兼容

插件 ID、SQLite 文件名和仓库目录保持不变，确保 Seedance 版本创建的历史任务仍能查询和重发。新任务的 `request_json` 使用 H3 字段；旧记录只作为历史结果读取，不重新提交。

## 11. 验证

- 单元测试覆盖 H3 请求序列化、参数限制、素材互斥、音频搭配和尾帧续作。
- HTTP 客户端测试确认模型标识及异步任务解析。
- 运行 Ruff、Compileall 和完整 Pytest。
- 实际部署后进行文生、同消息附图、引用图片、首尾帧、参考音视频和无供应商尾帧续作的 QQ 冒烟测试。
