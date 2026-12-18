# -*- coding: utf-8 -*-
"""P0-1：Skill 配置兼容 WorkBuddy（frontmatter / 许可证 / 脚本语法）。"""
import ast
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
from helpers import SCRIPTS  # noqa: E402


class SkillConfigTest(unittest.TestCase):
    def setUp(self):
        self.md = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        m = re.match(r"^---\n(.*?)\n---", self.md, re.DOTALL)
        self.assertIsNotNone(m, "SKILL.md 缺少 YAML frontmatter")
        self.frontmatter = m.group(1)

    def test_frontmatter_single_line_description_no_angle_brackets(self):
        import yaml
        data = yaml.safe_load(self.frontmatter)
        self.assertEqual(data["name"], "k12-kb")
        self.assertIsInstance(data["description"], str)
        self.assertGreater(len(data["description"]), 20)
        self.assertNotIn("<", data["description"])
        self.assertNotIn(">", data["description"])
        self.assertTrue(data.get("agent_created") is True)
        self.assertEqual(data.get("license"), "MIT")
        # 复刻 WorkBuddy 内置 quick_validate.py 的检查口径（description 首行不得含 < >）
        desc_first = re.search(r"description:\s*(.+)", self.frontmatter).group(1).strip()
        self.assertNotIn("<", desc_first)
        self.assertNotIn(">", desc_first)
        self.assertRegex(data["name"], r"^[a-z0-9-]+$")
        self.assertTrue(self.md.startswith("---\n"))

    def test_workbuddy_builtin_validator_if_present(self):
        base = Path.home() / ".workbuddy" / "plugins" / "cache" / "workbuddy-builtin" / "skill-skill-creator"
        cands = sorted(base.glob("*/scripts/quick_validate.py")) if base.exists() else []
        if not cands:
            self.skipTest("本机未找到 WorkBuddy 内置 quick_validate.py")
        r = subprocess.run([sys.executable, "-B", str(cands[-1]), str(ROOT)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_license_preserved(self):
        lic = (ROOT / "LICENSE").read_text(encoding="utf-8")
        self.assertIn("MIT License", lic)
        self.assertIn("Copyright (c) 2026 Yuna", lic)
        self.assertIn("Permission is hereby granted", lic)

    def test_all_scripts_compile(self):
        for py in sorted(SCRIPTS.glob("*.py")):
            ast.parse(py.read_text(encoding="utf-8"), filename=str(py))
        self.assertGreaterEqual(len(list(SCRIPTS.glob("*.py"))), 9)

    def test_no_legacy_browser_injection_script(self):
        self.assertFalse((SCRIPTS / "fetch_in_page.js").exists(),
                         "登录态注入脚本按审计结论已移除（D 类）")
        self.assertTrue((ROOT / "references" / "sources.md").exists())


if __name__ == "__main__":
    unittest.main()
