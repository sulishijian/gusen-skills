"""Build a standalone WorkBuddy expert from a reviewed public commit and local skills."""
import argparse
import io
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import unquote, urlsplit
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

HERE = Path(__file__).resolve().parent


def copy_public(repo, package, lock):
    names = lock["skills"]
    if not (re.fullmatch(r"[0-9a-f]{40}", lock["commit"]) and names and len(names) == len(set(names))
            and all(re.fullmatch(r"wms-[a-z0-9-]+", name) for name in names)):
        raise ValueError("须指定完整提交及不重复的公共 Skill 名称")
    sources = [f"skills/wms/{name}" for name in names]
    archive = subprocess.check_output(["git", "-C", str(repo), "archive", "--format=zip",
                                       lock["commit"], "--", *sources])
    with ZipFile(io.BytesIO(archive)) as upstream:
        for entry in upstream.infolist():
            if entry.is_dir():
                continue
            parts = Path(entry.filename).parts
            if (len(parts) < 4 or parts[:2] != ("skills", "wms")
                    or parts[2] not in lock["skills"] or ".." in parts):
                raise ValueError(f"公共 Skill 路径无效 {entry.filename}")
            dest = package.joinpath("skills", *parts[2:])
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(upstream.read(entry))


def check_links(package):
    for md in package.rglob("*.md"):
        for ref in re.findall(r"\[[^\]]+\]\(([^)]+)\)", md.read_text(encoding="utf-8")):
            url = urlsplit(ref)
            if url.scheme in ("http", "https"):
                continue
            target = (md.parent / unquote(url.path)).resolve() if url.path else md
            if package not in target.parents or not target.is_file():
                raise ValueError(f"{md.name} 引用缺失或越界 {ref}")
            if url.fragment:
                headings = re.findall(r"^#+ (.+)$", target.read_text(encoding="utf-8"), re.M)
                if unquote(url.fragment) not in {h.lower().replace(" ", "-") for h in headings}:
                    raise ValueError(f"{md.name} 引用章节缺失 {ref}")


def validate(package, manifest):
    name = manifest["agentName"]
    if not (name == manifest["name"] == manifest["plugin"] == package.name
            and manifest["agents"] == [f"./agents/{name}.md"]):
        raise ValueError("专家名称或入口路径不匹配")
    avatar = (package / manifest["avatar"]).resolve()
    if package not in avatar.parents or not avatar.is_file():
        raise ValueError("专家头像缺失")
    first = manifest["quickPrompts"][0]
    if not all(first.get(lang) and first[lang] == manifest["defaultInitPrompt"][lang]
               for lang in ("zh", "en")):
        raise ValueError("默认问题须与首条快捷问题的中英文一致")
    agent = (package / "agents" / f"{name}.md").read_text(encoding="utf-8")
    if "本包版本 " + manifest["version"] + "。" not in agent or "谷小仓 " + manifest["version"] + "”" not in agent:
        raise ValueError("先将专家入口自报的版本与插件清单对齐")
    header = agent.split("\n---\n", 1)[0].splitlines()
    registered = [line[4:] for line in header if line.startswith("  - ")]
    actual = sorted(p.name for p in (package / "skills").iterdir() if p.is_dir())
    if (f"name: {name}" not in header or not actual or sorted(registered) != actual
            or any(f"`{skill}`" not in agent.split("\n---\n", 1)[-1] for skill in actual)
            or sorted(manifest["skills"]) != [f"./skills/{skill}" for skill in actual]):
        raise ValueError("专家清单、入口和 Skill 目录须一一对应")
    for skill in actual:
        body = (package / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")
        if f"name: {skill}" not in body.split("\n---\n", 1)[0].splitlines():
            raise ValueError(f"Skill 名称不匹配 {skill}")
    check_links(package)


def build(repo, expert, output):
    lock = json.loads((HERE / "public-skills.json").read_text(encoding="utf-8"))
    manifest = json.loads((expert / ".codebuddy-plugin/plugin.json").read_text(encoding="utf-8"))
    if not set(lock["skills"]) <= {Path(s).name for s in manifest["skills"]}:
        raise ValueError("专家清单与公共 Skill 名单不一致")

    def ignore(parent, files):
        excluded = set(lock["skills"]) if Path(parent) == expert / "skills" else set()
        for filename in set(files) - excluded:
            item = Path(parent) / filename
            if item.is_symlink() or item.resolve() != item:
                raise ValueError(f"不能打包链接 {item}")
        return excluded | {f for f in files if f in {".git", "__pycache__"} or f.endswith(".pyc")}

    with tempfile.TemporaryDirectory() as temp:
        package = Path(temp).resolve() / expert.name
        shutil.copytree(expert, package, ignore=ignore)
        copy_public(repo, package, lock)
        validate(package, manifest)
        result = Path(temp) / "built.zip"
        with ZipFile(result, "w", ZIP_DEFLATED) as zipout:
            for file in sorted(package.rglob("*")):
                if file.is_file():
                    if file.suffix.lower() not in {".md", ".json", ".yaml", ".py", ".png"}:
                        raise ValueError(f"请先核实包内文件 {file.name}")
                    entry = ZipInfo(file.relative_to(package.parent).as_posix())
                    entry.create_system = 3
                    entry.external_attr = 0o100644 << 16
                    zipout.writestr(entry, file.read_bytes(), compress_type=ZIP_DEFLATED, compresslevel=9)
        with ZipFile(result) as archive:
            if archive.testzip() is not None:
                raise ValueError("ZIP 校验未通过")
        with result.open("rb") as src, output.open("xb") as dst:
            shutil.copyfileobj(src, dst)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("repo", type=Path, help="含锁定提交的 gusen-skills Git 仓库")
    cli.add_argument("expert", type=Path, help="谷小仓专家源码目录")
    cli.add_argument("output", type=Path, help="新的 ZIP 文件路径")
    args = cli.parse_args()
    build(args.repo.resolve(), args.expert.resolve(), args.output.resolve())
