"""Exercise the distributed archives, without a tenant, a running client or any business data."""
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
QW = ROOT / "experts/maintenance/guthon-warehouse-assistant/qwenwork"
spec = importlib.util.spec_from_file_location("build_qwenwork", QW / "build_qwenwork.py")
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


class StandardKit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name).resolve()
        cls.kit, cls.admin, cls.guide = builder.build(cls.root / "out")
        cls.package = cls.root / "employee"
        cls.server = cls.root / "service"
        for bundle, dest in [(cls.kit, cls.package), (cls.admin, cls.server)]:
            with ZipFile(bundle) as z:
                names = z.namelist()
                if len(names) != len(set(n.casefold() for n in names)) or any(
                    ".." in Path(n).parts or ":" in n or "\\" in n or n.startswith("/") for n in names
                ):
                    raise AssertionError("Unsafe archive")
                z.extractall(dest)

    def test_format_and_roles(self):
        self.assertEqual({f.name for f in self.package.iterdir()}, {"README.md", "skills", ".qwen-plugin"})
        manifest = json.loads(builder.read(self.package / ".qwen-plugin/plugin.json"))
        original = json.loads(builder.read(builder.EXPERT / ".codebuddy-plugin/plugin.json"))
        self.assertEqual(manifest["name"], original["name"])
        self.assertEqual(manifest["version"], original["version"])
        self.assertIn(self.kit.name, builder.read(self.guide))
        self.assertEqual(builder.read(self.guide), builder.read(self.server / self.guide.name))
        builder.wb.check_links(self.package)
        for path in self.package.rglob("*"):
            self.assertNotIn(path.name, set(builder.ADMIN_FILES) | {".mcp.json", "__pycache__"})
            if path.suffix in (".md", ".json"):
                self.assertNotRegex(builder.read(path), r"(?i)workbuddy|\.mcp\.json|\bgme\b|DesktopDirectory|GetFolderPath|openapi\.qwenwork\.cn")
        for name in ("guxiaocang", "wms-batch-query", "wms-work-planning", "wms-stock-query",
                     "wms-warehouse-stats", "wms-table-query"):
            self.assertIn("只查系统", builder.read(self.package / "skills" / name / "SKILL.md"))
        ocr = self.package / "skills/wms-document-ocr/references/source-document.md"
        self.assertIn("禁止扫描目录", builder.read(ocr))

    def test_shared_sources_and_no_bypass_by_direct_entry(self):
        core = self.root / "source.zip"
        builder.wb.build(ROOT, builder.EXPERT, core)
        lock = json.loads(builder.read(QW.parent / "public-skills.json"))
        actual = {p.parent.name for p in (self.package / "skills").glob("*/SKILL.md")}
        with ZipFile(core) as z:
            entries = {p.split("/")[2] for p in z.namelist() if p.endswith("/SKILL.md")}
            self.assertEqual(actual, entries | {builder.ENTRY})
            self.assertTrue(set(lock["skills"]) <= entries)
            for path in z.namelist():
                if "/skills/" not in path or path.endswith("agents/openai.yaml"):
                    continue
                rel = path.split("/", 1)[1].replace("gme-pickup.md", "stock-pickup.md")
                item = self.package / rel
                self.assertTrue(item.is_file(), rel)
                if item.suffix in {".py", ".json"}:
                    self.assertEqual(item.read_bytes(), z.read(path), rel)
                if item.name == "SKILL.md":
                    self.assertEqual(builder.read(item).split("\n---\n")[0],
                                     z.read(path).decode().replace("\r\n", "\n").split("\n---\n")[0])
        for name in actual:
            base = self.package / "skills" / name
            doc = builder.read(base / "SKILL.md")
            self.assertIn(f"\nname: {name}\n", doc)
            self.assertRegex(doc, r"(?m)^description: .+")
            self.assertIn(builder.read(QW / "guard.md").strip(), doc)
            self.assertIn("只查状态绝不安装", doc)
            self.assertIn("重连后旧确认失效", doc)
            self.assertIn("不查、不装、不读", doc)
            self.assertEqual(builder.read(base / "references/qwenwork-connection.md"),
                             builder.read(QW / "connection.md"))

    def test_reproducible_and_no_clobber(self):
        other = builder.build(self.root / "rebuild")
        for pair in zip((self.kit, self.admin, self.guide), other):
            self.assertEqual(pair[0].read_bytes(), pair[1].read_bytes())
        with self.assertRaises(FileExistsError):
            builder.build(self.kit.parent)

    def test_server_bundle(self):
        proc = subprocess.run([sys.executable, "-B", "-X", "utf8", "-m", "unittest", "discover", "-v"],
                              cwd=self.server, capture_output=True, encoding="utf8", timeout=50)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("test_connector_install", proc.stderr)
        self.assertIn("test_trusted_backend", proc.stderr)

    def table(self, options, allowed, whole=True):
        data = {
            "access": {"basis": "employee_table", "wholeTable": whole, "allowed": allowed},
            "source": {"tsv": "仓库\t单据类型\t业务日期\t本单号\t行号\t数量\t数量单位\t重量\t重量单位\n"
                       "甲库\t入库预报\t2026-03-02\t0001\t01\t1\t件\t0.2\t吨\n"
                       "甲库\t入库预报\t2026-03-02\t0001\t02\t1\t件\t200\t千克\n"
                       "甲库\t入库预报\t2026-03-02\t0001\t02\t1\t件\t200\t千克\n"
                       "乙库\t入库预报\t2026-03-11\t0002\t01\t1\t件\t3500\t千克"},
            "options": options,
        }
        proc = subprocess.run([sys.executable, "-B", "-X", "utf8", "scripts/table_query.py"],
                              cwd=self.package / "skills/wms-table-query", input=json.dumps(data),
                              capture_output=True, encoding="utf8", timeout=15)
        self.assertIn(proc.returncode, (0, 2), proc.stderr)
        return json.loads(proc.stdout)

    def test_table_without_wms_counts_distinct_and_respects_units(self):
        got = self.table({"action": "stats", "filters": {"warehouse": "甲库", "billType": "入库预报"},
                          "start": "2026-03-01", "end": "2026-03-31", "metrics": ["bills", "quantity", "weight"],
                          "daily": True, "summaryOnly": True}, ["stats", "daily"])
        self.assertFalse(got["systemVerified"])
        self.assertEqual(got["current"]["totals"], {"bills": 1, "quantity": {"件": "2"}, "weight": {"吨": "0.4"}})

    def test_batch_order_and_deny_unapproved_table(self):
        query = {"action": "lookup", "codes": ["0001", "0002", "0001"], "ordered": True,
                 "filters": {"warehouse": "甲库"}}
        got = self.table(query, ["lookup"])
        self.assertEqual(got["ordered"], [[1, "0001", "表内有"], [2, "0002", "表内未见"], [3, "0001", "表内有", 1]])
        self.assertFalse(got["systemVerified"])
        for refused in (self.table(query, ["lookup"], False), self.table(query, ["stats"])):
            self.assertEqual(set(refused), {"error"})
            self.assertNotIn("0001", refused["error"])
