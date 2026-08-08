from pathlib import Path
import ast


def _constant(name: str) -> object:
    tree = ast.parse(Path("plugin.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == name for target in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError(f"找不到常量 {name}")


def test_video_tool_declares_cross_media_boundaries() -> None:
    tool_description = str(_constant("TOOL_DESCRIPTION"))
    assert "【唯一产物】动态视频文件" in tool_description
    assert "专辑封面" in tool_description
    assert "独立歌曲" in tool_description
    assert "默认一条消息只调用一个付费媒体生成工具" in tool_description
    assert "未说明最终媒介" in tool_description


def test_video_tool_only_exposes_h3_supported_generation_actions() -> None:
    tool_parameters = _constant("TOOL_PARAMETERS")
    assert isinstance(tool_parameters, dict)
    assert "generate_audio" not in tool_parameters
    assert "output_format" not in tool_parameters
    assert "extend_video" not in tool_parameters["action"]["enum"]
    assert "edit_video" not in tool_parameters["action"]["enum"]
    assert tool_parameters["resolution"]["enum"] == ["768P", "2K"]
