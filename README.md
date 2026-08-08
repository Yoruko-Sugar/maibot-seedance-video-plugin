# MaiBot Seedance 视频工坊

基于 [API Mart Seedance 2.5](https://docs.apimart.ai/cn/api-reference/videos/doubao-seedance-2-5/generation) 的 MaiBot 视频生成插件。

## 功能

- 文生视频、图生视频、多模态参考生成。
- 支持读取当前消息或引用消息中的图片，并自动上传为 API Mart 临时参考素材。
- 首帧、首尾帧视频。
- 使用上一任务尾帧续作；没有尾帧时自动改为向后延长。
- 视频向前或向后延长。
- 视频元素增加、删除、修改和替换。
- 自然语言触发生成、续作、延长、编辑、状态查询、历史和重发。
- 使用 MaiBot 模型优化结构化视频提示词。
- 异步任务轮询、结果最终一致性等待和重启恢复。
- MP4/MOV 视频发送和发送失败重试。
- 全局管理员、白名单、群白名单、冷却、并发和每日额度。

## 安装

将本仓库放入 MaiBot 的 `plugins/maibot-seedance-video-plugin` 目录，安装依赖后重启 MaiBot：

```bash
pip install -r requirements.txt
```

首次加载后在插件配置页填写 API Mart API Key。也可以复制 `config.toml.example` 为 `config.toml` 后编辑：

```toml
[apimart]
api_key = "YOUR_API_KEY"
```

若自然语言 Tool 返回“视频插件未就绪：未配置 API Mart API Key”，说明 Tool 已加载，但供应商运行时尚未启动。请在插件配置页保存 API Key；配置热更新会自动重新初始化，无需重新安装插件。

插件数据保存在 MaiBot 分配的 `data/plugins/maibot-community.seedance-video-plugin/` 中，不写入插件源码目录。

## 指令

```text
/视频
/视频 帮助
/视频 生成 <描述>
/视频 图生 <描述>
/视频 首帧 <描述>
/视频 首尾帧 <描述>
/视频 参考 <描述>
/视频 续作 [任务ID] <描述>
/视频 延长 <向前|向后> [任务ID] <描述>
/视频 编辑 [任务ID] <描述>
/视频 状态 [任务ID]
/视频 历史 [页码]
/视频 结果 <任务ID>
/视频 重发 <任务ID>
```

通用生成参数：

```text
--时长 4..30|自动
--比例 16:9|4:3|1:1|3:4|9:16|21:9|自适应
--分辨率 480p|720p
--声音 开|关
--水印 开|关
--格式 mp4|mov
--种子 <整数>
--优化 开|关
```

## 自然语言示例

```text
帮我做一段雨夜猫咪穿过霓虹街道的视频，竖屏八秒
让引用的图片动起来，人物回头看向镜头
用这张图和这段音乐做参考生成一个开场
接着刚才的视频继续做，主角走进车站
把上一段向后延长八秒，保持镜头运动连续
删掉这个视频右侧的路人，其他内容保持不变
刚才的视频生成好了吗
把上一段视频再发一下
```

自然语言入口只在用户明确提出当前操作请求时触发。普通讨论、评价、假设、否定请求或转述他人要求不会创建付费任务。

## Seedance 2.5 约束

- 时长：4–30 秒，或 `-1` 自动时长。
- 分辨率：仅 480p、720p。
- 比例：16:9、4:3、1:1、3:4、9:16、21:9、adaptive。
- 输出：MP4、MOV。
- 最多 30 张图片、10 个视频、10 段音频。
- 视频编辑强制使用 `size=adaptive`、`duration=-1`。
- 视频延长和首尾帧任务强制使用 `size=adaptive`。

## 异步任务

插件不会在一次 Command、Tool 或公开 API 调用中等待完整视频生成。提交取得任务 ID 后，后台协程负责轮询，并在完成后自动发送结果。这可以避免视频生成超过 30 秒时触发 MaiBot `cap.call` 超时。

若 API Mart 先返回 `completed`、但 `result.videos[]` 尚未同步，插件会在配置的宽限时间内继续查询。MaiBot 重启后会恢复尚未完成的供应商任务。

## 视频发送

配置支持：

- `file_url`：URL 文件组件。
- `file_base64`：下载后作为 Base64 文件发送。

当前 MaiBot 主程序没有原生视频组件，因此插件不修改主程序，统一通过文件组件发送 MP4/MOV。插件会检查发送链路的结构化成功结果；平台最终是否正确渲染文件需通过实际 QQ/NapCat 冒烟测试确认。MOV 默认作为文件发送。

## 开发

```bash
python -m pytest -q
python -m ruff check .
python -m compileall -q .
```

完整设计见 [技术功能文档](docs/technical-spec.md)。

## 许可证

AGPL-3.0-or-later
