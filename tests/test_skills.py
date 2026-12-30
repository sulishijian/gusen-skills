"""Validate installable skill directories and the standalone WorkBuddy package."""

import json
import re
import unittest
from pathlib import Path
from urllib.parse import unquote, urlsplit

import yaml


ROOT = Path(__file__).resolve().parents[1]
EXPERT = ROOT / "experts/guthon-warehouse-assistant"
LIBRARY = sorted(p for p in ROOT.glob("skills/*/*") if p.is_dir())
BUNDLED = sorted(p for p in (EXPERT / "skills").iterdir() if p.is_dir())


def metadata(path):
    header, rest = path.read_text(encoding="utf-8").split("\n---\n", 1)
    if not header.startswith("---\n") or not rest.strip():
        raise ValueError(f"Missing front matter or body in {path}")
    return yaml.safe_load(header)


def bundle_contents(folder):
    """WorkBuddy ships runtime files, with Codex-only card metadata optional."""
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in folder.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
        and path.relative_to(folder).as_posix() != "agents/openai.yaml"
    }


class SkillTests(unittest.TestCase):
    def test_names_and_cards(self):
        self.assertTrue(LIBRARY)
        self.assertEqual(len({p.name for p in LIBRARY}), len(LIBRARY))
        for folder in LIBRARY + BUNDLED:
            with self.subTest(folder=folder):
                info = metadata(folder / "SKILL.md")
                self.assertEqual(info["name"], folder.name)
                self.assertRegex(folder.name, r"^[a-z0-9]+(-[a-z0-9]+)*$")
                self.assertLessEqual(len(folder.name), 64)
                self.assertTrue(info["description"].strip())
                card = folder / "agents/openai.yaml"
                if card.exists():
                    ui = yaml.safe_load(card.read_text(encoding="utf-8"))["interface"]
                    self.assertTrue(ui["display_name"].strip())
                    if "default_prompt" in ui:
                        self.assertIn("$" + folder.name, ui["default_prompt"])

    def test_local_links_and_reachable_references(self):
        for folder in LIBRARY + BUNDLED:
            with self.subTest(folder=folder):
                pending = [folder / "SKILL.md"]
                seen = set()
                while pending:
                    page = pending.pop()
                    if page in seen:
                        continue
                    seen.add(page)
                    for link in re.findall(r"\]\(([^)\s]+)\)", page.read_text(encoding="utf-8")):
                        url = urlsplit(link)
                        if url.scheme in ("http", "https"):
                            continue
                        target = (page.parent / unquote(url.path)).resolve() if url.path else page
                        self.assertIn(folder, target.parents, link)
                        self.assertTrue(target.is_file(), f"{page} -> {link}")
                        if target.suffix == ".md":
                            pending.append(target)
                            if url.fragment:
                                headings = re.findall(r"^#+ (.+)$", target.read_text(encoding="utf-8"), re.M)
                                anchors = {h.lower().replace(" ", "-") for h in headings}
                                self.assertIn(unquote(url.fragment), anchors, link)
                self.assertFalse(set((folder / "references").rglob("*.md")) - seen)

    def test_json_examples(self):
        for folder in LIBRARY + BUNDLED:
            for page in folder.rglob("*.md"):
                with self.subTest(page=page):
                    text = page.read_text(encoding="utf-8")
                    blocks = re.findall(r"```json\n(.*?)\n```", text, re.S)
                    blocks.extend(re.findall(r"`(\{[^`\n]*\})`", text))
                    for block in blocks:
                        args = json.loads(block)
                        for key in ("filters", "request"):
                            if key in args:
                                self.assertIsInstance(json.loads(args[key]), dict)

    def test_report_tool_arguments(self):
        """Only the legacy route accepts an encoded filters string."""
        for entry in (ROOT / "skills/wms/wms-report-query/SKILL.md",
                      EXPERT / "agents/guthon-warehouse-assistant.md",
                      EXPERT / "skills/wms-warehouse-stats/SKILL.md"):
            text = entry.read_text(encoding="utf-8")
            self.assertIn("wms.reportSummary", text)
            examples = re.findall(r"```json\n(.*?)\n```", text, re.S)
            examples.extend(re.findall(r"`(\{[^`\n]*\})`", text))
            legacy, summary = set(), set()
            for block in examples:
                with self.subTest(entry=entry, example=block):
                    args = json.loads(block)
                    self.assertFalse({"params", "parameters"} & args.keys())
                    op = args.get("operation")
                    if op not in ("SEARCH", "ANALYZE", "SUM") and "pageId" not in args:
                        continue
                    self.assertTrue(all(isinstance(v, str) and v.strip() for v in args.values()))
                    self.assertRegex(args.get("pageNo", "1"), r"^[1-9]\d*$")
                    if "filters" in args:
                        self.assertLessEqual(set(args), {"pageId", "operation", "filters", "pageNo", "pageSize"})
                        self.assertIn(int(args.get("pageSize", "50")), range(1, 101))
                        filters = json.loads(args["filters"])
                        self.assertIsInstance(filters, dict)
                        if op == "SEARCH":
                            self.assertEqual(args["pageId"], "SEARCH")
                            self.assertEqual(set(filters), {"keyword", "kind"})
                            self.assertTrue(filters["keyword"].strip())
                        if op == "ANALYZE":
                            self.assertIsInstance(filters["where"], dict)
                            self.assertIsInstance(filters["metrics"], list)
                        legacy.add(op)
                    elif op == "EXISTS":
                        self.assertEqual(set(args), {"operation", "pageId", "metric"})
                        self.assertRegex(args["metric"], r"^age(?:Gt|Gte):(?:0|[1-9][0-9]{0,7})$")
                        summary.add(op)
                    elif op == "SEARCH":
                        self.assertEqual(set(args), {"operation", "keyword", "kind"})
                        summary.add(args["kind"])
                    else:
                        required = {"operation", "startDate", "endDate"}
                        if op == "ANALYZE":
                            required.update(("pageId", "metric"))
                            if "keyword" in args:
                                required.update(("keyword", "warehouseName"))
                                self.assertNotIn("companyCode", args)
                                summary.add("OWNER")
                            self.assertIn(args["metric"], ("bills", "weight", "quantity", "all"))
                        else:
                            self.assertEqual(op, "SUM")
                            required.add("billTypeCode")
                        self.assertEqual(set(args), required)
                        self.assertLessEqual(args["startDate"], args["endDate"])
                        summary.add(op)
            expected = {"BILL", "REPORT", "ANALYZE", "SUM", "OWNER"}
            if entry.name == "guthon-warehouse-assistant.md":
                expected.add("EXISTS")
            self.assertEqual(summary, expected)
            if entry == ROOT / "skills/wms/wms-report-query/SKILL.md":
                self.assertLessEqual({"SEARCH", "ANALYZE"}, legacy)

    def test_report_search_templates_are_flat(self):
        for page in (EXPERT / "agents/guthon-warehouse-assistant.md",
                     EXPERT / "skills/wms-warehouse-stats/SKILL.md",
                     ROOT / "skills/wms/wms-report-query/SKILL.md"):
            body = page.read_text(encoding="utf-8")
            self.assertNotIn("只走 `wms.queryReportByPage`", body)
            tail = body.split("## 报表请求格式", 1)[1]
            self.assertIn("wms.reportSummary", tail)
            self.assertNotIn("filters", tail)
            self.assertNotIn("queryReportByPage", tail)
            self.assertNotIn("普通仓储入库", body)
            self.assertIn("核心业务词", tail)
            self.assertIn("ownerNameKey", tail)
            self.assertIn("appliedFilters.ownerName", tail)
            self.assertNotIn("searchOwners", tail)
            self.assertIn("queryable=true", tail)

    def test_expert_registration(self):
        manifest = json.loads((EXPERT / ".codebuddy-plugin/plugin.json").read_text(encoding="utf-8"))
        self.assertTrue((EXPERT / manifest["avatar"]).is_file())
        self.assertEqual(manifest["defaultInitPrompt"], manifest["quickPrompts"][0])
        self.assertCountEqual([EXPERT / p for p in manifest["skills"]], BUNDLED)
        agent = metadata(EXPERT / manifest["agents"][0])
        self.assertEqual(agent["name"], manifest["agentName"])
        self.assertCountEqual(agent["skills"], [p.name for p in BUNDLED])

    def test_bundled_copies_match_sources(self):
        lock = ROOT / "experts/maintenance/guthon-warehouse-assistant/public-skills.json"
        config = json.loads(lock.read_text(encoding="utf-8"))
        self.assertRegex(config["commit"], r"^[0-9a-f]{40}$")
        public = set(config["skills"])
        self.assertEqual(len(public), len(config["skills"]))
        shared = {s.name for s in BUNDLED if (ROOT / "skills/wms" / s.name).is_dir()}
        self.assertEqual(public, shared)
        for name in public:
            with self.subTest(skill=name):
                source = ROOT / "skills/wms" / name
                bundled = EXPERT / "skills" / name
                self.assertTrue(source.is_dir() and bundled.is_dir())
                original, copy = bundle_contents(source), bundle_contents(bundled)
                self.assertEqual(original.keys(), copy.keys())
                for path in original:
                    self.assertEqual(original[path], copy[path], path)
                card = Path("agents/openai.yaml")
                if (bundled / card).exists():
                    self.assertEqual((source / card).read_bytes(), (bundled / card).read_bytes())


if __name__ == "__main__":
    unittest.main()
