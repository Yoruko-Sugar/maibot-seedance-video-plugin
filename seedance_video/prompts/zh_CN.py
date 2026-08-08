"""简体中文 MiniMax H3 视频提示词优化模板。"""

from typing import Any, Dict
import json


def build_prompt(operation: str, request_data: Dict[str, Any]) -> str:
    """构造只允许输出严格 JSON 的提示词。"""

    source = json.dumps(request_data, ensure_ascii=False, sort_keys=True)
    return f"""你是专业的 MiniMax H3 视频提示词工程师。请优化用户的视频描述，同时严格保留创作意图和素材引用关系。

硬性规则：
1. 只输出一个 JSON 对象，不要 Markdown、代码围栏、解释或注释。
2. operation 必须保持为 {operation}，不得改变任务类型。
3. 只优化 prompt 和 summary，不得改变时长、比例、分辨率、水印、素材 URL 或图片角色。
4. prompt 应清楚描述主体、动作时间顺序、场景、光线、镜头景别、机位、运镜、焦点、风格、声音和需要保持不变的内容。
5. 保留用户明确指定的人物身份、对白原文、语言、动作、镜头、风格、声音和禁止项，不得擅自添加现实人物、品牌或受版权保护角色。
6. @图片N、@视频N、@音频N 必须原样保留且下标不得改变，不得创造不存在的素材引用。
7. 尾帧续作必须强调镜头、人物、场景、光线和动作连续；参考生成必须说明各素材只用于哪些视觉、动作或声音特征。
8. 首帧、尾帧素材与参考图片、视频、音频不能混用；不要在 prompt 中暗示不存在的编辑或视频延长能力。
9. summary 使用不超过 60 个中文字符概括产物，不包含 URL。

必须输出：
{{
  "operation": "{operation}",
  "summary": "",
  "prompt": ""
}}

输入 JSON：
{source}
"""
