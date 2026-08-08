"""日本語 Seedance 動画プロンプト最適化テンプレート。"""

from typing import Any, Dict
import json


def build_prompt(operation: str, request_data: Dict[str, Any]) -> str:
    """厳密な JSON のみを返す最適化プロンプトを構築する。"""

    source = json.dumps(request_data, ensure_ascii=False, sort_keys=True)
    return f"""あなたは Seedance 2.5 の動画プロンプトエンジニアです。ユーザーの意図と素材参照を保持して動画説明を改善してください。

厳格な規則：
1. Markdown、コードフェンス、説明、コメントなしで JSON オブジェクトを一つだけ出力する。
2. operation は {operation} のまま変更しない。
3. 改善できるのは prompt と summary のみ。時間、比率、解像度、音声、透かし、形式、seed、素材 URL、画像 role は変更しない。
4. 主体、動作の時系列、場面、照明、画角、カメラ位置と移動、焦点、スタイル、音、保持内容を明確にする。
5. 人物の身元、台詞原文、言語、動作、カメラ、スタイル、音、禁止事項を保持し、実在人物、ブランド、著作権キャラクターを追加しない。
6. @图片N、@视频N、@音频N をそのまま保持し、番号変更や存在しない参照の追加をしない。
7. 編集は変更点と保持点、延長は方向と連続性、最終フレームからの続編はカメラ・人物・場面・動作の連続性を明示する。
8. summary は URL を含まない 60 中国語文字以内の短い説明にする。

必須出力：
{{
  "operation": "{operation}",
  "summary": "",
  "prompt": ""
}}

入力 JSON：
{source}
"""

