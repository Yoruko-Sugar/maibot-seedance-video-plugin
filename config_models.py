"""MiniMax H3 视频工坊配置模型。"""

from typing import Any, ClassVar, List, Literal

from maibot_sdk import Field, PluginConfigBase
from pydantic import field_validator


class PluginSectionConfig(PluginConfigBase):
    """插件基础配置。"""

    __ui_label__: ClassVar[str] = "插件"
    __ui_icon__: ClassVar[str] = "video"
    __ui_order__: ClassVar[int] = 0

    enabled: bool = Field(
        default=True,
        description="是否启用 MiniMax H3 视频工坊。",
        json_schema_extra={"label": "启用插件", "order": 1},
    )
    config_version: str = Field(
        default="0.2.2",
        description="配置文件版本。",
        json_schema_extra={"label": "配置版本", "disabled": True, "order": 2},
    )
    allow_private_chat: bool = Field(
        default=True,
        description="是否允许在私聊中生成视频。",
        json_schema_extra={"label": "允许私聊", "order": 3},
    )
    allow_group_chat: bool = Field(
        default=True,
        description="是否允许在群聊中生成视频。",
        json_schema_extra={"label": "允许群聊", "order": 4},
    )


class ApiMartConfig(PluginConfigBase):
    """API Mart 连接和任务轮询配置。"""

    __ui_label__: ClassVar[str] = "API Mart"
    __ui_icon__: ClassVar[str] = "radio"
    __ui_order__: ClassVar[int] = 1

    base_url: str = Field(
        default="https://api.apimart.ai",
        description="API Mart API 根地址。",
        json_schema_extra={"label": "API 地址", "order": 1},
    )
    api_key: str = Field(
        default="",
        description="API Mart Bearer Token。",
        json_schema_extra={
            "label": "API Key",
            "input_type": "password",
            "placeholder": "sk-...",
            "order": 2,
        },
    )
    model: Literal["MiniMax-H3"] = Field(
        default="MiniMax-H3",
        description="固定使用 MiniMax H3。",
        json_schema_extra={"label": "模型标识", "disabled": True, "order": 3},
    )

    @field_validator("model", mode="before")
    @classmethod
    def migrate_legacy_model(cls, value: Any) -> Any:
        """把 0.1.x 保存的 Seedance 模型标识迁移到 MiniMax H3。"""

        if value == "doubao-seedance-2.5":
            return "MiniMax-H3"
        return value
    connect_timeout_seconds: int = Field(
        default=10,
        ge=3,
        le=60,
        description="HTTP 建连超时。",
        json_schema_extra={"label": "建连超时（秒）", "order": 10},
    )
    request_timeout_seconds: int = Field(
        default=30,
        ge=5,
        le=120,
        description="单次提交或查询请求超时。",
        json_schema_extra={"label": "请求超时（秒）", "order": 11},
    )
    generation_timeout_seconds: int = Field(
        default=1800,
        ge=60,
        le=7200,
        description="单个供应商任务最长自动跟踪时间。",
        json_schema_extra={"label": "生成跟踪超时（秒）", "order": 12},
    )
    poll_interval_seconds: int = Field(
        default=6,
        ge=3,
        le=30,
        description="正常任务轮询间隔。",
        json_schema_extra={"label": "轮询间隔（秒）", "order": 13},
    )
    max_poll_errors: int = Field(
        default=5,
        ge=1,
        le=20,
        description="连续查询失败后停止自动跟踪的阈值。",
        json_schema_extra={"label": "查询失败阈值", "order": 14},
    )
    completed_result_grace_seconds: int = Field(
        default=120,
        ge=15,
        le=600,
        description="任务 completed 但视频结果尚未同步时继续等待的时间。",
        json_schema_extra={"label": "完成结果宽限（秒）", "order": 15},
    )


class PromptOptimizerConfig(PluginConfigBase):
    """自然语言 Tool 与提示词优化配置。"""

    __ui_label__: ClassVar[str] = "语义与提示词"
    __ui_icon__: ClassVar[str] = "brain"
    __ui_order__: ClassVar[int] = 2

    semantic_tool_enabled: bool = Field(
        default=True,
        description="是否注册自然语言视频工作台 Tool。",
        json_schema_extra={"label": "启用自然语言触发", "order": 1},
    )
    prompt_optimizer_enabled: bool = Field(
        default=True,
        description="是否使用 MaiBot 模型优化并结构化视频参数。",
        json_schema_extra={"label": "启用提示词优化", "order": 2},
    )
    llm_task_name: str = Field(
        default="utils",
        description="提示词优化使用的 MaiBot 模型任务。",
        json_schema_extra={
            "label": "提示词优化模型",
            "hint": "填写 MaiBot 当前模型任务名称，例如 utils。",
            "order": 3,
        },
    )
    temperature: float = Field(
        default=0.3,
        ge=0.0,
        le=1.0,
        description="结构化参数提取温度。",
        json_schema_extra={"label": "优化温度", "step": 0.1, "order": 4},
    )
    max_tokens: int = Field(
        default=4096,
        ge=512,
        le=16384,
        description="提示词优化最大 Token。",
        json_schema_extra={"label": "最大 Token", "order": 5},
    )
    llm_timeout_seconds: int = Field(
        default=90,
        ge=30,
        le=600,
        description="提示词优化模型 RPC 最大等待时间。",
        json_schema_extra={"label": "模型超时（秒）", "order": 6},
    )
    failure_mode: Literal["abort", "raw_prompt"] = Field(
        default="abort",
        description="优化失败时中止，或仅对纯文生视频使用原始提示词。",
        json_schema_extra={"label": "优化失败处理", "ui_type": "select", "order": 7},
    )
    optimize_command_prompts: bool = Field(
        default=True,
        description="指令入口是否也执行提示词优化。",
        json_schema_extra={"label": "优化指令提示词", "order": 8},
    )


class GenerationConfig(PluginConfigBase):
    """默认视频生成参数。"""

    __ui_label__: ClassVar[str] = "生成参数"
    __ui_icon__: ClassVar[str] = "sliders"
    __ui_order__: ClassVar[int] = 3

    duration: int = Field(
        default=5,
        ge=4,
        le=15,
        description="MiniMax H3 默认输出时长。",
        json_schema_extra={"label": "默认时长（秒）", "order": 1},
    )
    size: Literal["adaptive", "16:9", "4:3", "1:1", "3:4", "9:16", "21:9"] = Field(
        default="16:9",
        description="默认视频宽高比；首尾帧生成时由图片决定。",
        json_schema_extra={"label": "默认比例", "ui_type": "select", "order": 2},
    )
    resolution: Literal["768P", "2K"] = Field(
        default="768P",
        description="MiniMax H3 支持 768P 和 2K，默认 768P 以降低试错成本。",
        json_schema_extra={"label": "默认分辨率", "ui_type": "select", "order": 3},
    )

    @field_validator("resolution", mode="before")
    @classmethod
    def migrate_legacy_resolution(cls, value: Any) -> Any:
        """将 Seedance 分辨率和 H3 的小写写法规范化。"""

        normalized = str(value).strip()
        if normalized.lower() in {"480p", "720p", "768p"}:
            return "768P"
        if normalized.lower() == "2k":
            return "2K"
        return value
    watermark: bool = Field(
        default=False,
        description="是否默认添加 AI 生成水印。",
        json_schema_extra={"label": "默认添加水印", "order": 4},
    )
    ffmpeg_executable: str = Field(
        default="",
        description="可选的 FFmpeg 绝对路径；留空时使用插件依赖自带的 FFmpeg。",
        json_schema_extra={"label": "自定义 FFmpeg 路径", "order": 5},
    )
    continuation_video_max_bytes: int = Field(
        default=100 * 1024 * 1024,
        ge=1024 * 1024,
        le=500 * 1024 * 1024,
        description="续作提取尾帧时允许下载的上一段视频最大字节数。",
        json_schema_extra={"label": "续作视频大小上限", "order": 6},
    )
    frame_extraction_timeout_seconds: int = Field(
        default=120,
        ge=10,
        le=600,
        description="FFmpeg 提取视频最后一帧的最长执行时间。",
        json_schema_extra={"label": "尾帧提取超时（秒）", "order": 7},
    )


class PermissionConfig(PluginConfigBase):
    """权限配置。"""

    __ui_label__: ClassVar[str] = "权限"
    __ui_icon__: ClassVar[str] = "shield"
    __ui_order__: ClassVar[int] = 4

    access_mode: Literal["public", "admin_only", "whitelist"] = Field(
        default="public",
        description="插件访问模式。",
        json_schema_extra={"label": "访问模式", "ui_type": "select", "order": 1},
    )
    global_admin_ids: List[str] = Field(
        default_factory=list,
        description="可执行管理操作且不受普通用户额度限制的用户 ID。",
        json_schema_extra={"label": "全局管理员", "item_type": "text", "order": 2},
    )
    user_whitelist: List[str] = Field(
        default_factory=list,
        description="白名单模式下允许使用的用户 ID。",
        json_schema_extra={"label": "用户白名单", "item_type": "text", "order": 3},
    )
    group_whitelist: List[str] = Field(
        default_factory=list,
        description="非空时只允许这些群使用。",
        json_schema_extra={"label": "群白名单", "item_type": "text", "order": 4},
    )


class LimitConfig(PluginConfigBase):
    """并发、冷却和额度配置。"""

    __ui_label__: ClassVar[str] = "限制"
    __ui_icon__: ClassVar[str] = "gauge"
    __ui_order__: ClassVar[int] = 5

    max_concurrent_jobs: int = Field(
        default=2,
        ge=1,
        le=10,
        description="同时跟踪的最大视频任务数。",
        json_schema_extra={"label": "全局并发任务", "order": 1},
    )
    max_active_jobs_per_stream: int = Field(
        default=1,
        ge=1,
        le=5,
        description="单聊天流活动任务上限。",
        json_schema_extra={"label": "单聊天流任务", "order": 2},
    )
    user_cooldown_seconds: int = Field(
        default=60,
        ge=0,
        le=3600,
        description="同一用户提交冷却时间。",
        json_schema_extra={"label": "用户冷却（秒）", "order": 3},
    )
    daily_jobs_per_user: int = Field(
        default=5,
        ge=0,
        le=1000,
        description="每用户每日任务上限，0 表示不限。",
        json_schema_extra={"label": "每日任务额度", "order": 4},
    )
    max_prompt_chars: int = Field(
        default=4000,
        ge=100,
        le=20000,
        description="视频提示词最大字符数。",
        json_schema_extra={"label": "提示词长度", "order": 5},
    )


class DeliveryConfig(PluginConfigBase):
    """视频结果发送配置。"""

    __ui_label__: ClassVar[str] = "发送"
    __ui_icon__: ClassVar[str] = "send"
    __ui_order__: ClassVar[int] = 6

    message_type: Literal["video", "file"] = Field(
        default="video",
        description="使用 QQ 原生视频消息或普通文件消息发送结果。",
        json_schema_extra={"label": "消息类型", "ui_type": "select", "order": 1},
    )
    transfer_mode: Literal["url", "base64"] = Field(
        default="url",
        description="由平台读取视频 URL，或由插件下载后以 Base64 发送。",
        json_schema_extra={"label": "传输方式", "ui_type": "select", "order": 2},
    )
    mov_as_file: bool = Field(
        default=True,
        description="MOV 结果始终作为文件发送。",
        json_schema_extra={"label": "MOV 作为文件", "order": 3},
    )
    send_report: bool = Field(
        default=True,
        description="发送视频前是否发送一条完成报告。",
        json_schema_extra={"label": "发送完成报告", "order": 4},
    )
    send_last_frame: bool = Field(
        default=False,
        description="生成完成后是否发送供应商返回的尾帧。",
        json_schema_extra={"label": "发送尾帧", "order": 5},
    )
    base64_max_bytes: int = Field(
        default=50 * 1024 * 1024,
        ge=1024,
        le=500 * 1024 * 1024,
        description="Base64 视频或文件发送允许的最大字节数。",
        json_schema_extra={"label": "Base64 大小上限", "order": 6},
    )
    download_timeout_seconds: int = Field(
        default=180,
        ge=10,
        le=900,
        description="下载视频或尾帧的超时时间。",
        json_schema_extra={"label": "下载超时（秒）", "order": 7},
    )
    forward_segment_chars: int = Field(
        default=1800,
        ge=200,
        le=5000,
        description="帮助和历史聊天记录的单节点长度。",
        json_schema_extra={"label": "聊天记录分段长度", "order": 8},
    )


class SeedanceVideoPluginConfig(PluginConfigBase):
    """插件完整配置。"""

    plugin: PluginSectionConfig = Field(default_factory=PluginSectionConfig)
    apimart: ApiMartConfig = Field(default_factory=ApiMartConfig)
    prompt_optimizer: PromptOptimizerConfig = Field(default_factory=PromptOptimizerConfig)
    generation: GenerationConfig = Field(default_factory=GenerationConfig)
    permissions: PermissionConfig = Field(default_factory=PermissionConfig)
    limits: LimitConfig = Field(default_factory=LimitConfig)
    delivery: DeliveryConfig = Field(default_factory=DeliveryConfig)
