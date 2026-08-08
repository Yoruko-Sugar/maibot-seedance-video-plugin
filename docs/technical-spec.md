# MaiBot Seedance 视频生成插件技术功能文档

> 文档状态：开发前技术方案草案 1.0  
> 编写日期：2026-08-08  
> 暂定插件名：Seedance 视频工坊  
> 暂定仓库目录：`plugins/maibot-seedance-video-plugin`  
> 暂定插件 ID：`maibot-community.seedance-video-plugin`  
> 暂定指令前缀：`/视频`  
> 供应商模型：`doubao-seedance-2.5`

## 1. 文档目标

本文档定义一个独立 MaiBot 插件，通过 API Mart 的 `doubao-seedance-2.5` 接口，在群聊或私聊中提供文生视频、图生视频、首尾帧视频、多模态参考、视频编辑和视频延长能力，并负责自然语言触发、提示词优化、异步任务恢复、历史记录和平台视频发送。

方案遵循以下原则：

1. 不修改 MaiBot 主程序，全部功能在独立插件仓库内实现。
2. 同时提供明确指令和自然语言 Tool 两种入口。
3. 只有用户明确要求生成、编辑或延长视频时才允许触发付费任务；普通讨论不得误触发。
4. 提交后立即返回本地任务状态，完整生成由后台任务跟踪，避免 30 秒 `cap.call` RPC 超时。
5. 供应商任务、请求参数和结果均持久化，MaiBot 或插件重启后可以恢复跟踪。
6. 提示词优化必须保留用户的核心创作意图、人物身份、对白、参考素材对应关系和禁止项。
7. 平台发送结果必须以实际视频或文件为准，不得把 `[video]`、`[file]` 占位文本当成发送成功。
8. API Key 不进入日志、数据库任务快照、聊天消息或异常文本。

## 2. API Mart 接口事实与约束

### 2.1 核心端点

| 功能 | 方法与端点 | 说明 |
|---|---|---|
| 创建视频任务 | `POST /v1/videos/generations` | 异步提交，成功后返回 `task_id` |
| 查询任务 | `GET /v1/tasks/{task_id}?language=zh` | 查询状态、进度、错误与结果 |

认证方式：

```http
Authorization: Bearer YOUR_API_KEY
Content-Type: application/json
```

创建成功的主要响应结构：

```json
{
  "code": 200,
  "data": [
    {
      "status": "submitted",
      "task_id": "task_01KMCGF6BQGN3X28H3KSR50X5T"
    }
  ]
}
```

查询任务可能返回以下状态：

- `pending`：排队中。
- `processing`：处理中。
- `completed`：生成完成。
- `failed`：生成失败。
- `cancelled`：任务已取消。

任务成功后读取 `data.result.videos[]`，主要视频地址为 `result.videos[0].url`。当 `return_last_frame=true` 时还应解析供应商返回的尾帧图片。结果地址已由 API Mart 转存，文档标注为长期有效，但插件仍应保存完整结果元数据并支持重新发送。

### 2.2 通用生成参数

| 参数 | 类型 | 默认值 | 约束与用途 |
|---|---:|---:|---|
| `model` | string | — | 必填，固定为 `doubao-seedance-2.5` |
| `prompt` | string | — | 必填；可使用 `@图片1`、`@视频1`、`@音频1` 引用对应数组中的素材 |
| `resolution` | string | `720p` | 仅允许 `480p`、`720p` |
| `size` | string | `adaptive` | `16:9`、`4:3`、`1:1`、`3:4`、`9:16`、`21:9`、`adaptive` |
| `duration` | integer | `5` | `4`–`30` 秒；`-1` 表示自动时长 |
| `generate_audio` | boolean | `true` | 是否生成声音轨道；别名字段为 `audio` |
| `watermark` | boolean | `false` | 是否添加“AI 生成”水印 |
| `seed` | integer | — | 随机种子；相同值只保证结果相近，不保证一致 |
| `output_format` | string | `mp4` | `mp4` 或 `mov`；编辑和延长推荐 `mov` |
| `return_last_frame` | boolean | `false` | 是否额外返回尾帧，供连续生成使用 |
| `tools` | array | — | 当前支持 `[{"type": "web_search"}]` |

重要限制：Seedance 2.5 不支持 `1080p`、`2k` 或 `4k`。插件配置页和命令解析器不得提供这些无效选项。

### 2.3 参考素材

| 参数 | 数量与时长 | 格式与限制 |
|---|---|---|
| `image_urls` | 最多 30 张 | jpeg/png/webp/bmp/tiff/gif/heic/heif；单张小于 30MB；边长 300–6000px；宽高比 0.4–2.5 |
| `image_with_roles` | 参考图总计最多 30 张 | `first_frame`、`last_frame`、`reference_image`；首帧和尾帧各最多 1 张 |
| `video_urls` | 最多 10 个，总时长不超过 30 秒 | mp4/mov；H.264/H.265 + AAC/MP3；单段 2–30 秒；480p/720p；24–60fps；单个不超过 200MB |
| `audio_urls` | 最多 10 段，总时长不超过 30 秒 | wav/mp3；单段 2–30 秒；单个不超过 15MB |

Seedance 2.5 支持纯音频参考，不要求同时提供图片或视频。普通 URL 和已审核的 `asset://...` 私域素材均可使用。

### 2.4 任务类型与硬约束

供应商会根据素材组合和提示词语义判断任务类型。插件必须在提交前完成本地校验，避免任务提交成功后才异步失败。

| 任务类型 | 判定方式 | 必须满足的约束 |
|---|---|---|
| 文生视频 | 仅有文本 | 无额外约束 |
| 参考生视频 | 有参考素材，提示词为普通生成描述 | 无额外约束 |
| 视频编辑 | 有参考视频，提示词含增加、删除、修改、替换等编辑意图 | `size=adaptive`、`duration=-1`；待编辑视频 4–30 秒 |
| 视频延长 | 有参考视频，提示词含向前/向后延长、延续、续写等意图 | `size=adaptive` |
| 首帧/首尾帧 | 使用 `first_frame` 或 `last_frame` | `size=adaptive` |

如果同时存在视频或音频参考，`first_frame` 和 `last_frame` 会被供应商转为普通 `reference_image`。插件应在提交前提示这一语义变化，不能让用户误以为仍是严格的首尾帧控制。

### 2.5 计费相关行为

- 按输出秒数和分辨率档计费。
- 有参考视频时，输入视频总时长也参与计费。
- `duration=-1` 会先按 30 秒上限预扣，再按实际产出结算。
- 未指定时长按 5 秒生成和计费。
- 文档说明任务失败或内容审核拦截会全额退款，只有成功出片才收费。

插件不自行计算或承诺具体价格；配置页和提交确认只展示时长、分辨率、是否含参考视频等计费影响因素。

## 3. 产品范围

### 3.1 P0：首个可用版本

P0 实现以下能力，所有核心操作同时支持指令和自然语言：

1. 文生视频。
2. 单图或多图参考生视频。
3. 单首帧、首尾帧视频。
4. 使用已完成视频或返回尾帧继续生成下一段。
5. 引用现有视频向前或向后延长。
6. 基础视频编辑，例如增加、删除、修改或替换画面元素。
7. 自然语言语义识别 Tool，覆盖生成、参考、续做、延长、编辑、状态查询和结果重发。
8. 自然语言视频提示词优化和结构化参数提取。
9. 对“刚才的视频”“上一段”“这个视频”等上下文指代进行安全解析。
10. 异步任务提交、轮询、进度查询、历史记录和结果重发。
11. 插件重载或 MaiBot 重启后的未完成任务恢复。
12. MP4/MOV 视频结果发送，发送失败可重试且不得误报成功。
13. 权限、冷却、并发和每日额度控制。
14. 面向其他插件的非阻塞公开 API。
15. 完整中文日志、错误分类、单元测试和 Mock 集成测试。

### 3.2 P1：多模态与视频再创作

P1 增加更复杂的多模态和连续创作能力：

1. 多图、多视频、多音频组合参考。
2. 纯音频参考生视频。
3. 多个历史任务跨段衔接和连续镜头管理。
4. 联网搜索增强。
5. 引用群内图片、视频、语音或文件作为输入素材。
6. 素材别名和常用参考素材预设。
7. 更复杂的多素材编辑、角色一致性和音画同步控制。

引用群聊素材时，只有取得供应商可访问的 HTTPS URL 或 `asset://` ID 后才能提交。若平台只提供本地文件、Base64 或受登录保护的临时地址，插件不得假装已上传成功；需要后续接入对象存储或 API Mart 私域素材上传接口。

### 3.3 P2：连续创作与生产工具

P2 增加：

1. 分镜脚本生成和多镜头批量任务。
2. 上一段尾帧自动衔接下一段。
3. 角色、场景、镜头和声音参考预设。
4. 视频收藏、标签、项目和系列管理。
5. 私域素材上传、审核状态和 `asset://` 管理。
6. 多任务队列优先级、管理员暂停和恢复。
7. 批量下载或合并转发结果清单。

### 3.4 明确不做

- P0 不修改 MaiBot 主程序。
- 不在聊天指令中显示 API Key、供应商完整响应或内部堆栈。
- 不把普通视频讨论、转发视频或“不要生成”等否定表达识别为生成请求。
- 不对供应商 POST 做无条件自动重试；未确认提交是否成功时不能重复扣费。
- 不承诺供应商任务取消。当前给定文档没有取消任务端点。
- 不把文本链接或 `[video]`/`[file]` 占位符计为视频发送成功。
- 不在 P0 自建对象存储或视频转码服务。

## 4. 用户交互设计

### 4.1 基础指令

| 指令 | 功能 |
|---|---|
| `/视频` | 以聊天记录形式发送完整帮助 |
| `/视频 帮助` | 以聊天记录形式发送完整帮助 |
| `/视频 状态 [任务ID]` | 查看最近任务或指定任务状态 |
| `/视频 队列` | 查看当前聊天的活动任务 |
| `/视频 历史 [页码]` | 查看当前聊天的视频历史 |
| `/视频 结果 <任务ID>` | 查看任务参数和结果信息 |
| `/视频 重发 <任务ID>` | 重新发送已完成视频 |

本地任务 ID 使用便于聊天输入的短格式，例如 `vid_7K3M9P2A`。供应商 `task_id` 只进入数据库和控制台日志，不作为主要用户标识。

### 4.2 P0 核心指令

```text
/视频 生成 <描述>
/视频 图生 <描述>                 # 需引用一条图片消息，或在末尾提供图片 URL
/视频 首帧 <描述>                 # 引用一张图片
/视频 首尾帧 <描述>               # 引用含两张图片的消息，或提供两个 URL
/视频 续作 [任务ID] <描述>         # 默认使用同一聊天中当前用户最近完成的视频
/视频 延长 <向前|向后> <描述>     # 引用视频或提供任务 ID
/视频 编辑 <描述>                 # 引用待编辑视频或提供任务 ID
```

通用可选参数：

```text
--时长 4..30|自动
--比例 16:9|4:3|1:1|3:4|9:16|21:9|自适应
--分辨率 480p|720p
--声音 开|关
--水印 开|关
--格式 mp4|mov
--种子 <整数>
--返回尾帧 开|关
--优化 开|关
```

示例：

```text
/视频 生成 雨夜东京街头，一只橘猫穿过霓虹倒影，低机位跟拍，电影感 --时长 8 --比例 9:16
/视频 图生 让图中人物自然转身看向镜头，头发随风摆动 --时长 5
/视频 首尾帧 从白天平滑过渡到夜晚，城市灯光逐渐亮起 --时长 8
/视频 续作 接着上一段继续跟随橘猫进入巷子，镜头不要切换 --时长 8
/视频 延长 向后 让镜头继续上升，最终露出整座城市
/视频 编辑 删除画面右侧的路人，保留主角动作和原有声音
```

### 4.3 P1 高级多模态指令

```text
/视频 参考 <描述>                 # 引用图片、视频、音频或文件
/视频 联网 <描述>                 # 启用 web_search
```

插件负责把引用消息中的素材按稳定顺序编号，并在优化后的供应商提示词中生成 `@图片N`、`@视频N`、`@音频N`。用户无需手工记忆数组编号。

### 4.4 自然语言触发

自然语言不是指令的简化别名，而是完整的一等入口。建议注册一个统一的 `video_workbench` Tool，由 `action` 字段选择操作，避免为每种表达创建相互竞争的多个 Tool。

| `action` | 自然语言意图 | 是否产生新付费任务 |
|---|---|---|
| `generate` | 做一个视频、生成一段视频 | 是 |
| `animate_image` | 让这张图动起来、把引用图片做成视频 | 是 |
| `reference_generate` | 参考这些图片/视频/声音做视频 | 是 |
| `continue_video` | 接着上一段继续做、续做刚才的视频 | 是 |
| `extend_video` | 把这个视频向前或向后延长 | 是 |
| `edit_video` | 删除、增加、修改或替换视频内容 | 是 |
| `get_status` | 刚才的视频好了吗、生成到哪了 | 否 |
| `resend_result` | 把刚才的视频再发一次 | 否 |
| `show_history` | 看看我之前做的视频 | 否 |
| `show_help` | 视频插件怎么用 | 否 |

Tool 的核心输入结构：

```json
{
  "action": "continue_video",
  "user_request": "接着刚才的视频继续做，镜头跟随主角走进车站",
  "source_job_id": null,
  "source_message_id": null,
  "direction": "auto",
  "optimize_prompt": true,
  "triggering_message_id": "..."
}
```

`source_job_id` 允许为空。为空且用户使用“刚才”“上一段”“这个”等指代时，由插件在当前聊天流中解析来源，不允许让 LLM 猜测任务 ID。

以下表达应触发 Tool：

```text
帮我生成一段 9:16 的短视频：一只猫在雨夜霓虹街道奔跑
把我引用的图片做成五秒视频，让人物回头微笑
用这段视频和音乐做参考，生成一个节奏一致的开场
把引用视频里的路人删掉，其他内容保持不变
把这段视频向后续写十秒，镜头继续跟随主角
接着刚才那段继续做，人物走进车站后回头看镜头
上一段太短了，往后再延长八秒
刚才的视频生成好了吗
把上一段视频再发一下
```

以下表达不得触发：

```text
Seedance 2.5 好用吗
这个视频像 AI 生成的吗
不要生成视频
刚才有人让我生成视频
如果做成视频应该挺好看
```

Tool 描述必须强调“明确、当前、由发言人提出的操作请求”。付费操作必须是明确的生成、续做、延长或编辑意图；状态、历史、帮助和重发属于只读/发送操作，不创建供应商任务。每个 Tool 调用携带 `triggering_message_id`，数据库对其建立唯一约束，防止规划器重复调用造成重复扣费或重复发送。

### 4.5 上下文指代与“续做视频”

“续做”是 P0 核心能力，按以下规则解析：

1. 用户明确提供本地任务 ID 时使用该任务。
2. 用户引用视频消息时使用被引用视频对应的任务；如果不是插件产物，则作为外部参考视频。
3. 用户说“刚才的视频”“上一段”时，在同一聊天流中查找该用户最近完成且有结果的视频任务。
4. 用户说“这个视频”时优先读取当前引用消息，不能仅凭聊天历史猜测。
5. 同时存在多个合理候选或来源不是当前用户可访问的任务时，先要求用户明确引用或给出任务 ID，不提交付费请求。

续做包含两种实现语义：

- `continue_from_last_frame`：使用上一任务保存的尾帧作为新任务首帧，适合生成独立的下一段视频。
- `extend_video`：把上一结果作为参考视频交给供应商向前或向后延长，适合延长同一视频。

用户只说“接着做”时，默认优先使用已保存尾帧生成下一段；若没有尾帧，则使用上一视频做向后延长。提交回执中必须明确显示最终采用的是“尾帧续作”还是“向后延长”。

### 4.6 用户回执

任务提交成功后只发送一条简洁回执：

```text
🎬 视频任务已提交
内容：雨夜东京街头的橘猫低机位跟拍
规格：8 秒｜720p｜9:16｜有声
```

不在普通回执中显示供应商任务 ID。生成完成后只发送一条结果说明和一个实际视频消息：

```text
✅ 视频生成完成
内容：雨夜东京街头的橘猫低机位跟拍
规格：8 秒｜720p｜9:16｜MP4
```

如有尾帧，可按配置在视频后发送尾帧图片。中间轮询进度默认只打印到控制台，不刷群；用户执行 `/视频 状态` 时再主动查询。

## 5. 自然语言提示词优化

### 5.1 优化目标

优化器把用户输入和引用素材摘要转换为严格 JSON，补充视频生成常用维度：

- 主体与外观。
- 动作及其时间顺序。
- 场景、光线、天气和氛围。
- 景别、机位、镜头运动和焦点变化。
- 画面风格、材质和色彩。
- 声音、环境音、对白和音乐意图。
- 参考素材用途和编号。
- 不允许改变的内容。
- 任务类型、时长、比例、分辨率和格式。

优化器不能凭空添加用户未要求的人物身份、商标、对白、暴力内容或新的参考素材。

### 5.2 结构化输出

建议的内部 Schema：

```json
{
  "operation": "text_to_video",
  "summary": "雨夜东京街头的橘猫低机位跟拍",
  "prompt": "一只橘猫……低机位稳定跟拍……雨声与远处城市环境音",
  "duration": 8,
  "size": "9:16",
  "resolution": "720p",
  "generate_audio": true,
  "watermark": false,
  "output_format": "mp4",
  "seed": null,
  "return_last_frame": false,
  "web_search": false,
  "image_roles": [],
  "preserve": [],
  "negative_constraints": []
}
```

`operation` 允许值：

- `text_to_video`
- `reference_to_video`
- `first_frame`
- `first_last_frame`
- `continue_from_last_frame`
- `edit_video`
- `extend_video`

### 5.3 参数优先级

参数优先级从高到低：

1. 用户在指令中显式传入的参数。
2. 用户自然语言中的明确要求。
3. 任务类型的强制约束。
4. 插件配置默认值。
5. 优化模型的建议值。

任务类型硬约束不是静默覆盖项。若用户要求“编辑视频、16:9、8 秒”，插件应明确提示编辑任务必须使用 `adaptive` 和 `-1`，不能悄悄改掉后直接扣费。

### 5.4 优化失败策略

默认配置为 `abort`：模型超时、空响应、非法 JSON、未知字段或参数越界时中止提交，并给用户一条简洁提示；控制台打印完整异常。

可选 `raw_prompt` 模式只适用于纯文生视频，且仍要执行本地 Schema 校验。涉及引用素材编号、编辑、延长或首尾帧时禁止降级为原始提示词，因为错误的引用语义可能导致付费产物与用户意图严重偏离。

## 6. 素材解析与安全

### 6.1 素材来源优先级

1. 被引用消息中的媒体组件。
2. 当前消息附件。
3. 命令中显式提供的 HTTPS URL 或 `asset://` ID。
4. 已保存任务的结果视频或尾帧。
5. 插件素材预设。

素材按照消息内出现顺序稳定编号。去重时使用规范化 URL 或内容哈希，不按文件名去重。

### 6.2 提交前校验

插件至少校验：

- URL 方案仅允许 HTTPS 和 `asset://`。
- 图片、视频、音频数量上限。
- 已知的文件扩展名和 MIME 类型。
- 能从元数据取得时，校验文件大小、分辨率、时长和帧率。
- 首帧、尾帧角色唯一。
- `@图片N`、`@视频N`、`@音频N` 下标不越界。
- 编辑和延长任务必须至少有一个视频输入。

远端内容下载需要设置连接超时、总超时和最大字节数。不得自动访问本机、局域网、云元数据地址或非 HTTPS 重定向，避免 SSRF。

### 6.3 临时平台地址

群聊附件 URL 可能短期失效。P0/P1 的提交阶段应尽快让供应商拉取素材，并在任务记录中保存原始消息 ID、原始 URL、获取时间和过期时间（如可得）。插件重启后若任务尚未成功提交且 URL 已失效，应明确要求用户重新引用素材，不自动改用不相关文件。

## 7. 系统架构

```text
Command / Semantic Tool / Public API
                 │
                 ▼
         Request Orchestrator
       ┌─────────┼──────────┐
       ▼         ▼          ▼
 Permission   Media      Prompt
 & Quota      Resolver   Planner
       └─────────┼──────────┘
                 ▼
          Local Validation
                 ▼
          ApiMart Client
                 ▼
       SQLite Job Repository
                 ▼
      Background Task Tracker
                 ▼
          Result Delivery
```

建议模块：

```text
maibot-seedance-video-plugin/
├─ plugin.py
├─ config_models.py
├─ config.toml.example
├─ _manifest.json
├─ seedance_video/
│  ├─ apimart_client.py
│  ├─ commands.py
│  ├─ delivery.py
│  ├─ errors.py
│  ├─ jobs.py
│  ├─ media_resolver.py
│  ├─ models.py
│  ├─ prompt_planner.py
│  ├─ service.py
│  ├─ storage.py
│  └─ prompts/
│     ├─ zh_CN.py
│     ├─ en_US.py
│     └─ ja_JP.py
├─ docs/
│  └─ technical-spec.md
└─ tests/
```

## 8. 任务状态机

```text
created
  ├─ validating ── validation_failed
  └─ submitting
       ├─ submitted ── pending ── processing ── completed ── delivering ── delivered
       │                                      │                └─ delivery_failed
       │                                      └─ result_pending
       ├─ submit_unknown
       └─ submit_failed

任意可查询状态 ── tracking_timeout
供应商终态 ───── failed / cancelled
```

说明：

- `submit_unknown`：POST 请求超时或连接中断，无法判断供应商是否已经创建任务。不得自动重提。
- `result_pending`：供应商先返回 `completed`，但 `result.videos[]` 尚未同步；继续在配置的宽限期内查询。
- `tracking_timeout`：本地停止自动轮询，但供应商任务未必失败；用户可手动恢复查询。
- `delivery_failed`：视频生成成功但发送失败；任务结果必须保留并支持 `/视频 重发`。

## 9. 异步执行与超时设计

1. 指令或 Tool 只完成校验、落库和供应商提交，不等待视频生成完成。
2. 得到供应商 `task_id` 后立刻返回本地任务信息。
3. 后台 tracker 每 4–8 秒查询一次；仅状态变化时打印日志。
4. 单次 HTTP 请求超时建议 30 秒，完整视频跟踪超时建议 30 分钟。
5. 网络查询错误使用有上限的指数退避；任务状态查询可以重试，任务提交不做盲目重试。
6. `completed` 后结果为空时，默认继续查询 120 秒，解决供应商状态和产物最终一致性问题。
7. `on_load` 恢复 `submitted`、`pending`、`processing`、`result_pending`、`tracking_timeout` 中允许恢复的任务。
8. `on_unload` 只停止本地协程，不把供应商任务标记为失败。

## 10. 数据模型

### 10.1 `video_jobs`

建议字段：

- `id`：内部 UUID。
- `short_id`：用户可见的 `vid_...`。
- `vendor_task_id`：供应商任务 ID，可为空。
- `triggering_message_id`：触发消息 ID，唯一去重键。
- `stream_id`、`requester_id`。
- `operation`。
- `status`、`vendor_status`、`progress`。
- `summary`、`optimized_prompt`。
- `request_json`：脱敏后的标准化参数。
- `resolution`、`size`、`duration`、`generate_audio`、`output_format`。
- `delivery_status`、`delivery_attempts`。
- `error_category`、`error_message`。
- `created_at`、`submitted_at`、`completed_at`、`updated_at`。

### 10.2 `video_assets`

- `job_id`。
- `asset_index`。
- `asset_type`：`image`、`video`、`audio`。
- `role`：`reference_image`、`first_frame`、`last_frame`、`reference_video`、`reference_audio`。
- `source_type`：引用消息、直接 URL、任务结果、私域素材。
- `source_message_id`。
- `source_url` 或 `asset_id`。
- `mime_type`、`size_bytes`、`duration_seconds`、`width`、`height`。
- `expires_at`。

### 10.3 `video_results`

- `job_id`、`result_index`。
- `video_url`。
- `last_frame_url`。
- `format`、`mime_type`。
- `duration_seconds`、`width`、`height`、`size_bytes`（供应商返回时保存）。
- `vendor_result_json`：剔除敏感信息后的结果快照。

### 10.4 `delivery_attempts`

- `job_id`、`result_index`。
- `delivery_mode`。
- `success`。
- `platform_message_id`。
- `error_message`。
- `created_at`。

## 11. API 客户端与协议解析

`ApiMartClient` 只负责：

1. 构造认证请求。
2. 提交 `/v1/videos/generations`。
3. 解析 `data[0].task_id`。
4. 查询 `/v1/tasks/{task_id}`。
5. 规范化 `pending`、`processing`、`completed`、`failed` 和 `cancelled`。
6. 解析 `data.result.videos[]` 和尾帧结果。
7. 将 HTTP 与供应商错误转换为明确领域异常。

必须兼容供应商响应有无顶层 `data` 包装，但不能无边界递归搜索任意 `url` 字段。视频只能从经过明确列举和测试的协议路径中提取，避免误把输入素材、封面或日志 URL 当成最终视频。

领域异常建议：

```text
ApiMartAuthenticationError   # 401
ApiMartPaymentRequiredError  # 402
ApiMartPermissionError       # 403
ApiMartInvalidRequestError   # 400
ApiMartRateLimitError        # 429
ApiMartServerError           # 500/502
ApiMartProtocolError         # JSON 或字段结构异常
ApiMartSubmitUnknownError    # POST 结果不可判定
ApiMartTaskFailedError       # 供应商 failed
ApiMartTaskCancelledError    # 供应商 cancelled
```

## 12. 视频结果发送

### 12.1 发送策略

提供以下配置模式：

- `file_url`：通过文件组件发送 URL，适合 MOV 或平台不支持原生视频的情况。
- `file_base64`：下载后用 Base64 文件组件发送，仅适用于大小低于配置上限的结果。

当前 MaiBot 核心没有原生 `VideoComponent`，因此 P0 不修改主程序，正式支持方式为文件组件，推荐默认值为 `file_url`。如未来 SDK 增加原生视频能力，再通过新配置版本加入视频气泡模式。

发送结果必须检查 SDK 的结构化 `success` 返回值。当前 `send.custom` 能力只返回是否被发送链路接受，不返回平台消息 ID，因此插件将下载失败或发送链路拒绝记录为 `delivery_failed`；平台端是否正确渲染文件需要在 QQ/NapCat 冒烟测试中验证。

### 12.2 格式处理

- MP4 和 MOV 均通过 MaiBot 文件组件发送；MP4 通常可由平台直接播放或下载。
- MOV 默认作为文件发送，不在插件内自动转码。
- 文件名从任务摘要生成，并清除路径分隔符、控制字符和 Windows 非法字符。
- 下载结果时不携带 API Key。
- Base64 下载设置最大字节数并流式处理，避免大视频一次性占满内存。
- P0 不依赖 FFmpeg；后续如增加转码，必须做成显式可选能力并限制 CPU、磁盘和并发。

## 13. 配置页设计

### 13.1 插件

- 启用插件。
- 允许群聊。
- 允许私聊。
- 配置版本。

### 13.2 API Mart

- API 根地址，默认 `https://api.apimart.ai`。
- API Key，密码输入框。
- 模型标识，固定 `doubao-seedance-2.5`，只读。
- 单次请求超时。
- 完整任务跟踪超时。
- 轮询间隔。
- 查询连续失败上限。
- 完成结果同步宽限时间。

### 13.3 语义与提示词

- 启用自然语言 Tool。
- 启用提示词优化。
- 提示词优化使用的 MaiBot 模型任务。
- 温度、最大 Token 和 LLM 超时。
- 优化失败处理：`abort` 或 `raw_prompt`。
- 指令入口是否也执行提示词优化。

模型配置项复用 MaiBot 当前可用的模型任务选择机制，不维护一份容易过期的硬编码模型清单。下拉框的“默认/自动”值必须使用非空哨兵值，例如 `auto`，避免 Radix Select 的空字符串报错。

### 13.4 默认生成参数

- 默认时长：5 秒。
- 默认比例：`adaptive`。
- 默认分辨率：`720p`。
- 默认生成声音：开启。
- 默认水印：关闭。
- 默认格式：`mp4`。
- 默认返回尾帧：开启，保证自然语言“接着做上一段”可以直接使用尾帧续作。
- 默认联网搜索：关闭。

### 13.5 权限与额度

- 访问模式：所有人、仅全局管理员、白名单。
- 全局管理员用户 ID。
- 用户白名单。
- 群白名单。
- 全局并发任务数。
- 单聊天流活动任务上限。
- 用户冷却秒数。
- 每用户每日任务上限。
- 最大提示词字符数。

### 13.6 发送

- 视频发送模式：`file_url`、`file_base64`。
- MOV 强制使用文件发送。
- 是否发送完成报告。
- 是否发送尾帧。
- Base64 最大字节数。
- 下载超时。
- 历史和帮助的聊天记录分段长度。

## 14. 权限、并发与重复提交

1. 普通用户受访问模式、群白名单、冷却和每日额度限制。
2. 全局管理员可以查询所有任务并绕过普通用户额度，但仍受供应商和全局安全并发限制。
3. 每个聊天流默认只允许一个活动视频任务，避免刷屏和集中扣费。
4. 全局使用 `asyncio.Semaphore` 限制提交、查询和下载并发。
5. 相同用户、相同消息、相同标准化参数只能创建一个任务。
6. 短时间内重复提交相同参数时提示已有活动任务，不自动再次扣费。
7. 管理员操作只认全局管理员列表，不引入群管理员映射。

## 15. 日志与用户错误提示

用户侧失败消息保持简短，不发送内部错误编号、不提示“联系管理员查日志”，也不发送堆栈。例如：

```text
❌ 视频任务提交失败：API Mart 账户余额不足。
❌ 视频生成失败：参考视频不符合时长或分辨率要求。
❌ 视频已生成，但发送失败。可稍后使用 /视频 重发 vid_7K3M9P2A。
```

控制台必须记录完整上下文和堆栈。关键日志：

```text
开始解析视频生成请求
开始优化视频提示词
视频参数校验完成
开始提交视频任务
供应商视频任务已创建
开始跟踪视频任务
视频任务状态更新
视频任务完成但结果尚未同步
视频结果已保存
开始发送视频结果
视频结果发送完成
视频任务失败或停止跟踪
```

日志上下文至少包含本地任务 ID、供应商任务 ID、操作类型、聊天流 ID、发起人 ID 和状态；不记录 API Key、完整引用 URL 查询参数、完整提示词或用户媒体内容。

## 16. 面向其他插件的公开 API

公开 API 全部采用非阻塞语义。

### 16.1 `video.generate`

请求：

```json
{
  "stream_id": "...",
  "requester_id": "...",
  "prompt": "雨夜东京街头，一只橘猫穿过霓虹倒影",
  "duration": 8,
  "size": "9:16",
  "resolution": "720p",
  "generate_audio": true,
  "optimize_prompt": true,
  "auto_send": true
}
```

响应：

```json
{
  "job_id": "vid_7K3M9P2A",
  "vendor_task_id": "task_01ABC...",
  "status": "submitted"
}
```

### 16.2 `video.reference.generate`

接受 `image_urls`、`image_with_roles`、`video_urls`、`audio_urls` 与生成参数。

### 16.3 `video.continue`

根据 `source_job_id` 使用返回尾帧生成下一段，或根据 `mode=extend` 使用结果视频执行向前/向后延长。提交后立即返回新的本地任务 ID。

### 16.4 `video.edit`

根据 `source_job_id` 或显式 `video_urls` 提交视频编辑任务。本地强制校验 `size=adaptive` 和 `duration=-1`。

### 16.5 `video.task.get`

根据本地 `job_id` 或供应商任务 ID 返回状态、进度、错误和结果，不发送聊天消息。

### 16.6 `video.result.send`

根据 `job_id` 和目标 `stream_id` 发送已保存结果，不重新生成。

`auto_send` 默认 `false`，避免调用方未明确指定聊天目标时产生外部消息。公开 API 不允许调用方通过一次 `cap.call` 阻塞等待完整视频生成。

## 17. Manifest 能力与依赖

预计需要的 MaiBot 能力：

```json
[
  "llm.generate",
  "llm.get_available_models",
  "message.get_by_id",
  "send.custom",
  "send.forward",
  "send.image",
  "send.text"
]
```

说明：

- `message.get_by_id` 用于读取引用消息及媒体组件。
- `llm.generate` 用于语义参数提取和提示词优化。
- `llm.get_available_models` 用于模型任务配置项。
- `send.custom` 用于视频与文件组件。
- `send.image` 用于发送返回尾帧。
- `send.forward` 用于帮助、历史和长结果清单。

插件位于 `plugins` 下的独立 Git 仓库，不修改 MaiBot 根目录 `.gitignore`。依赖同时维护在 `pyproject.toml` 与 `requirements.txt` 中。

## 18. 测试方案

### 18.1 单元测试

- 指令解析和所有通用参数。
- 自然语言 Tool 覆盖生成、图生、参考、续做、延长、编辑、状态、历史、帮助和重发。
- 自然语言 Tool 的否定、讨论、引用他人请求和重复调用边界。
- “刚才的视频”“上一段”“这个视频”的来源解析、权限检查、歧义中止和跨用户隔离。
- 续作时优先尾帧、无尾帧时改用向后延长，并在回执中显示实际模式。
- 提示词优化的严格 JSON、字段白名单和参数优先级。
- 文生、参考生、编辑、延长和首尾帧任务类型识别。
- 编辑、延长和首尾帧硬约束校验。
- 素材数量、类型、时长、大小、分辨率和引用下标校验。
- API 提交响应的 `task_id` 解析。
- `pending`、`processing`、`completed`、`failed`、`cancelled` 状态解析。
- `completed` 后结果延迟同步。
- `result.videos[]` 和尾帧字段解析。
- 400、401、402、403、429、500、502 错误映射。
- API Key 和 URL 查询参数脱敏。
- 数据库状态转换、唯一约束、冷却和额度。
- 文件名清洗、MIME 推断和发送结果校验。

### 18.2 异步与恢复测试

- `submitted → pending → processing → completed → delivered`。
- 多次查询网络错误后恢复。
- POST 超时进入 `submit_unknown`，且不自动重提。
- 完成后 `videos[]` 为空，在宽限期内继续查询并最终成功。
- 跟踪总超时进入 `tracking_timeout`。
- 插件重启后恢复活动任务。
- `on_unload` 不把供应商任务误标为失败。
- 生成成功但发送失败后可以重发。

### 18.3 集成测试

- 使用 Mock HTTP Server，不在 CI 中调用真实付费 API。
- 验证命令和 Tool 在供应商生成超过 30 秒时不会产生 RPC 超时。
- 验证 QQ/NapCat 中实际出现可播放视频或可下载文件，不是占位文本。
- 验证 MP4 URL 文件、MOV URL 文件和 Base64 文件模式。
- 验证引用消息中的图片、视频和音频映射顺序。
- 使用真实 API Mart 低成本任务做手工冒烟测试，确认当前实际结果 JSON 和发送组件行为。

## 19. P0 验收标准

P0 完成必须同时满足：

1. 文生视频、图生视频、首帧、首尾帧、续作、延长和基础编辑可用。
2. 自然语言入口覆盖生成、图生、参考、续作、延长、编辑、状态查询、历史和重发；普通讨论和否定请求不触发付费操作。
3. 提示词优化输出通过严格 Schema 校验，用户核心要求和素材对应关系不丢失。
4. 提交快速返回，完整生成超过 30 秒不会触发 `cap.call` 超时。
5. 任务在重启后继续查询并发送结果。
6. `processing` 等合法状态不会被当成协议错误。
7. `completed` 但结果暂未同步时会继续等待，不会立即判定失败。
8. MP4/MOV 在 QQ 中实际发送成功，不显示为 `[video]` 或 `[file]` 占位文本。
9. 生成成功与发送成功分开记录；发送失败不丢结果并支持重发。
10. 401、402、429、参数错误、审核失败、查询超时和发送失败可准确区分。
11. 用户失败消息简洁，完整错误只在控制台日志中打印。
12. API Key 不出现在日志、数据库任务参数和用户提示中。
13. 并发、冷却、额度、重复 Tool 防护和全局管理员权限有效。
14. `ruff`、编译检查、单元测试和 Mock 集成测试全部通过。

## 20. 推荐开发顺序

1. 创建独立插件仓库、Manifest、配置模型和测试框架。
2. 实现领域模型、参数 Schema 和任务类型硬约束。
3. 实现 `ApiMartClient`、错误分类和协议解析测试。
4. 实现 SQLite Repository 与任务状态机。
5. 实现后台 tracker、最终一致性等待、重启恢复和并发控制。
6. 实现文生视频、图生视频、首尾帧、尾帧续作、延长和基础编辑业务流程。
7. 实现统一自然语言 Tool、上下文任务解析、消息级去重和触发边界测试。
8. 实现结构化提示词优化器与中/英/日 Prompt 模板。
9. 实现 MP4/MOV 发送、发送状态核验和结果重发。
10. 实现指令、权限、额度、历史和帮助。
11. 实现非阻塞公开 API。
12. 完成 Mock 集成测试和真实 QQ/NapCat 发送冒烟测试。
13. P1 再加入复杂视频/音频多模态参考、跨段连续镜头和素材预设。

## 21. 推荐默认产品选择

为减少首次开发前的决策成本，建议默认采用：

1. 中文名：`Seedance 视频工坊`。
2. 指令前缀：`/视频`。
3. P0 默认开放给所有群员，但启用 60 秒用户冷却、每人每日 5 个任务、每聊天流 1 个活动任务。
4. 默认规格：5 秒、720p、自适应比例、有声、无水印、MP4，并返回尾帧以支持快速续作。
5. 默认启用自然语言 Tool 和提示词优化。
6. 默认只在任务提交和完成时发消息，轮询进度不刷群。
7. 默认发送模式：`file_url`；当前 MaiBot 没有原生视频组件，不在插件中伪造视频气泡。
8. 默认优化失败策略：`abort`。

## 22. 参考资料

- [API Mart：doubao-seedance-2.5 视频生成](https://docs.apimart.ai/cn/api-reference/videos/doubao-seedance-2-5/generation)
- [API Mart：获取任务状态](https://docs.apimart.ai/cn/api-reference/tasks/status)
- [MaiBot Plugin SDK 开发指南](https://github.com/Mai-with-u/maibot-plugin-sdk/blob/main/docs/guide.md)
