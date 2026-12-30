"""Build a QwenWork standard kit from the very same reviewed WorkBuddy distribution."""
import argparse
import importlib.util
import json
import re
import tempfile
from hashlib import sha256
from pathlib import Path, PurePosixPath
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
NAME = "guthon-warehouse-assistant"
EXPERT = REPO / "experts" / NAME
ENTRY = "guxiaocang"
SUMMARY = "谷小仓，帮仓储员工查库存和单据、核对提单、统计出入库、追踪业务、做单和审批。可按员工提供的台账核号、统计和对账。"
HEADER = f"""---
name: {ENTRY}
description: {SUMMARY} 员工问谷神仓储有没有连接、要求接入本项目或不知道该怎么操作时使用。
---
"""
ADMIN_FILES = ("connector_install.py", "trusted_backend.py", "test_connector_install.py",
               "test_trusted_backend.py", "bindings.example.json")
spec = importlib.util.spec_from_file_location("workbuddy_build", HERE.parent / "build.py")
wb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wb)


def read(path):
    return path.read_text(encoding="utf-8").replace("\r\n", "\n")


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as dest:
        dest.write(data.encode("utf-8") if isinstance(data, str) else data)


def add_guard(doc, guard):
    meta, sep, body = doc.partition("\n---\n")
    if not meta.startswith("---\n") or not sep:
        raise ValueError("技能入口缺少元数据")
    return meta + sep + "\n" + guard.strip() + "\n\n" + body.lstrip()


def adapt(path, doc):
    """Only change host-specific instructions, never business selectors or permissions."""
    if path == "skills/wms-person-profile/references/connector.md":
        anchor = "- 系统只读核号"
        if anchor not in doc:
            raise ValueError("请核对画像接入规则的分界")
        doc = ("# 谷神仓储项目接入\n\n见[千问办公项目接入](qwenwork-connection.md)。"
               "连接由企业按项目发布，授权交给员工本人。只核员工提供的表无需连接。\n\n"
               + doc[doc.index(anchor):])
    if path == "skills/wms-document-ocr/references/source-document.md":
        split = "## 批量与增量"
        if split not in doc:
            raise ValueError("请核对原单附件范围")
        doc = ("# 原单识别\n\n只取本次宿主授权的员工指定附件，缺文件或无法访问时请补传。"
               "禁止扫描目录、历史、网盘或使用聊天中的本地路径。\n\n" + doc[doc.index(split):])
        doc = doc.replace("另存结果，保留原件与旧核对表。", "不要自动另存、覆盖或转发。")
        doc = doc.replace("同目录、同任务范围且", "本次明确授权的同任务附件中，")
    doc = doc.replace("目录、批量与增量", "附件、批量与增量")
    doc = doc.replace("本机绝对路径", "宿主提供的本次授权附件绝对路径")
    doc = doc.replace("在本机处理一份", "在宿主授权环境处理一份")
    doc = doc.replace("或确无连接但已有独立获准台账时", "或确无连接、未限定只查系统且已独立授权核表时")
    doc = doc.replace("项目未接入且已有独立台账时", "项目未接入、未限定只查系统且已独立授权核表时")
    doc = doc.replace("“支持审核吗”只查能力。", "泛问“支持审核吗”只讲通常条件。明确询问本项目能否审核才只查能力。")
    doc = re.sub(r"\[WorkBuddy 自定义连接器(?:说明)?\]\(https://www\.workbuddy\.cn/[^)]+\)",
                 "[千问办公企业连接器](https://docs.qwenwork.cn/enterprise/standard/agent/connectors)", doc)
    doc = doc.replace("[WorkBuddy 项目接入]", "[千问办公项目接入]")
    doc = doc.replace("gme-pickup.md", "stock-pickup.md").replace("warehouse-order-flows.md#gme",
                                                               "warehouse-order-flows.md#选货示例")
    doc = doc.replace("## GME\n", "## 选货示例\n").replace("在当前 GME 项目", "在示例项目")
    doc = doc.replace("在本项目示例中", "在下列示例中").replace("现有客户提单为", "示例客户提单为")
    doc = doc.replace("文件任务只读一次技能用法，按实际解释器",
                      "文件任务只读一次技能用法。无脚本运行权限时仅核完整可读的授权静态文本，读不全请补获准的列。有权限才按实际解释器")
    if re.search(r"(?i)workbuddy|codebuddy|DesktopDirectory|GetFolderPath|\bgme\b|\.mcp\.json|[a-z]:[\\/]Users[\\/]", doc):
        raise ValueError(f"需人工核对平台或项目专属内容 {path}")
    return doc


def generate(source, target):
    guard, connection = read(HERE / "guard.md"), read(HERE / "connection.md")
    with ZipFile(source) as archive:
        def load(name):
            return archive.read(f"{NAME}/{name}").decode("utf-8").replace("\r\n", "\n")
        original = json.loads(load(".codebuddy-plugin/plugin.json"))
        manifest = {"name": NAME, "version": original["version"], "description": SUMMARY}
        write(target / ".qwen-plugin/plugin.json", json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
        write(target / "README.md", read(HERE / "listing.md"))
        body = load(f"agents/{NAME}.md").split("\n---\n", 1)[1]
        entry = target / "skills" / ENTRY
        write(entry / "SKILL.md", add_guard(HEADER + adapt("entry", body), guard))
        write(entry / "references/qwenwork-connection.md", connection)
        for item in archive.namelist():
            if not item.startswith(f"{NAME}/skills/"):
                continue
            rel = item[len(NAME) + 1:]
            path = PurePosixPath(rel)
            if ".." in path.parts or "\\" in rel or ":" in rel:
                raise ValueError(rel)
            if rel.endswith("/agents/openai.yaml"):
                continue
            if path.suffix == ".md":
                content = adapt(rel, load(rel))
                if path.name == "SKILL.md":
                    content = add_guard(content, guard)
                    write(target / path.parent / "references/qwenwork-connection.md", connection)
                write(target / rel.replace("gme-pickup.md", "stock-pickup.md"), content)
            elif path.suffix == ".py" or rel == "skills/wms-business-review/references/material-terms.json":
                write(target / rel, archive.read(item))
            else:
                raise ValueError(f"未核实的技能文件 {rel}")

    expected = {Path(x).name for x in original["skills"]} | {ENTRY}
    actual = {p.parent.name for p in (target / "skills").glob("*/SKILL.md")}
    if expected != actual:
        raise ValueError("套件技能清单不完整")
    for name in actual:
        md = read(target / "skills" / name / "SKILL.md")
        if f"name: {name}" not in md.split("\n---\n", 1)[0].splitlines():
            raise ValueError(f"入口与文件夹不符 {name}")
    wb.check_links(target)
    return manifest


def zip_tree(folder, dest):
    with ZipFile(dest, "x") as archive:
        for file in sorted(folder.rglob("*")):
            if file.is_file():
                info = ZipInfo(file.relative_to(folder).as_posix())
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                archive.writestr(info, file.read_bytes(), compress_type=ZIP_DEFLATED, compresslevel=9)
    with ZipFile(dest) as archive:
        if archive.testzip() is not None:
            raise ValueError(f"ZIP 校验失败 {dest}")


def build(output):
    with tempfile.TemporaryDirectory() as td:
        temp = Path(td).resolve()
        core, package, admin = temp / "wb.zip", temp / "kit", temp / "admin"
        wb.build(REPO, EXPERT, core)
        manifest = generate(core, package)
        prefix = f"{NAME}-qwenwork-{manifest['version']}"
        kit = temp / (prefix + ".zip")
        zip_tree(package, kit)
        for filename in ADMIN_FILES:
            write(admin / filename, read(HERE / "admin" / filename))
        guide = admin / "管理员接入指南.md"
        write(guide, read(HERE / "admin-guide.md").replace("{{KIT}}", kit.name))
        wb.check_links(admin)
        admin_zip = temp / (prefix + "-admin.zip")
        zip_tree(admin, admin_zip)
        # Keep operational material strictly outside the employee kit.
        outputs = [kit, admin_zip, guide]
        output.mkdir(parents=True, exist_ok=True)
        checks = "SHA256SUMS.txt"
        if any((output / f.name).exists() for f in outputs) or (output / checks).exists():
            raise FileExistsError("请选择新的输出目录")
        for file in outputs:
            write(output / file.name, file.read_bytes())
        write(output / checks, "".join(f"{sha256(p.read_bytes()).hexdigest()}  {p.name}\n" for p in outputs))
        return [output / f.name for f in outputs]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    for result in build(parser.parse_args().output.resolve()):
        print(result)
