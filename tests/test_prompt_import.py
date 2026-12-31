from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from pro.prompt_import import extract_prompt_text  # noqa: E402


class PromptImportTests(unittest.TestCase):
    def test_rikka_skill_markdown(self):
        text = "---\nname: reviewer\ndescription: review code\n---\n你是代码审查员。"
        prompt, name = extract_prompt_text(text)
        self.assertEqual(name, "reviewer")
        self.assertEqual(prompt, "你是代码审查员。")

    def test_kelivo_assistant_json(self):
        data = {
            "assistants": [
                {"name": "Kelivo 助手", "systemPrompt": "只输出最终答案。"}
            ]
        }
        prompt, name = extract_prompt_text(json.dumps(data, ensure_ascii=False))
        self.assertEqual(prompt, "只输出最终答案。")
        self.assertEqual(name, "Kelivo 助手")

    def test_rikka_character_card(self):
        data = {
            "spec": "chara_card_v2",
            "data": {
                "name": "角色",
                "description": "设定",
                "personality": "冷静",
            },
        }
        prompt, name = extract_prompt_text(json.dumps(data, ensure_ascii=False))
        self.assertIn("## 描述", prompt)
        self.assertIn("设定", prompt)
        self.assertEqual(name, "角色")

    def test_plain_prompt(self):
        prompt, _ = extract_prompt_text("直接注入我")
        self.assertEqual(prompt, "直接注入我")

    def test_plain_markdown(self):
        text = "# 角色\n\n你是测试助手。\n\n## 规则\n- 简洁"
        prompt, name = extract_prompt_text(text, "角色.md")
        self.assertIn("你是测试助手", prompt)
        self.assertIn("## 规则", prompt)
        self.assertEqual(name, "角色.md")


if __name__ == "__main__":
    unittest.main()
