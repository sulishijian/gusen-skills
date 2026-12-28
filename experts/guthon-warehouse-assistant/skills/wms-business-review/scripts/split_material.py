"""Split a short unlabelled goods description. Python standard library only."""
import argparse
import json
import re
from itertools import islice
from pathlib import Path

FIELDS = ("品名", "材质", "规格", "产地候选")
NUMBER = r"[0-9]+(?:\.[0-9]+)?"
SPEC = re.compile(rf"(?:[ΦφØ]\s*)?{NUMBER}(?:\s*(?:[xX×*＊✕])\s*(?:{NUMBER}|[CL])){{1,3}}(?:\s*mm)?", re.I)
SEPARATOR = re.compile(r"[\s,，;；|｜、]+")
IDENTIFIER = re.compile(r"(?:卷号|炉号|捆包号|批号)\s*[:：]?\s*[A-Za-z0-9]+(?:[-/][A-Za-z0-9]+)*")
FULLWIDTH = str.maketrans({chr(i): chr(i-0xFEE0) for i in range(0xFF01, 0xFF5F)})


class MaterialIndex:
    """Immutable-in-use snapshot of one project's vocabulary."""
    def __init__(self, terms):
        self.root = {}
        for field in FIELDS:
            if field == "规格":
                continue
            for word in terms.get(field, ()):
                if not isinstance(word, str) or not word.strip():
                    continue
                node = self.root
                for char in word.translate(FULLWIDTH).casefold():
                    node = node.setdefault(char, {})
                node.setdefault(None, {})[field, len(word)] = None

    def matches(self, text, pos):
        node = self.root
        for i in range(pos, len(text)):
            for char in text[i].casefold():
                node = node.get(char)
                if node is None:
                    return
            if None in node:
                yield from ((field, i + 1) for field, n in node[None] if n == i + 1 - pos)


def compile_terms(terms):
    return terms if isinstance(terms, MaterialIndex) else MaterialIndex(terms)


def readings(original, terms):
    """Yield all complete readings, including ambiguous identifier/spec boundaries."""
    if len(original) > 256 or not original.strip():
        return
    text = original.translate(FULLWIDTH)
    if SEPARATOR.fullmatch(text):
        return
    index = compile_terms(terms)
    dead = set()

    def visit(start, used):
        gap = SEPARATOR.match(text, start)
        pos = gap.end() if gap else start
        if pos == len(text):
            yield ()
            return
        if (pos, used) in dead:
            return
        # 尺寸或卷号的尾部可能连着牌号。先试长读法，保留能解释整行的短边界。
        options = []
        for field, pattern in (("标识", IDENTIFIER), ("规格", SPEC)):
            match = pattern.match(text, pos)
            if match:
                options.extend((field, end) for end in range(match.end(), pos, -1)
                               if pattern.fullmatch(text, pos, end))
        options.extend(sorted(index.matches(text, pos), key=lambda item: -item[1]))
        found = False
        for field, end in options:
            bit = 0 if field == "标识" else 1 << FIELDS.index(field)
            if not used & bit:
                for tail in visit(end, used | bit):
                    found = True
                    yield ((field, original[pos:end]),) + tail
        if not found:
            dead.add((pos, used))

    for parts in visit(0, 0):
        row = {k: v for k, v in parts if k != "标识"}
        ids = [v for k, v in parts if k == "标识"]
        if ids:
            row["标识"] = ids
        yield row


def clarification(options):
    if len(options) == 2:
        a, b = options
        for x, y in zip(a.get("标识", []), b.get("标识", [])):
            if x != y:
                return f"原单上是「{x}」还是「{y}」？"
        for field in ("规格", "材质", "品名", "产地候选"):
            if field in a and field in b and a[field] != b[field]:
                return f"{field.removesuffix('候选')}是「{a[field]}」还是「{b[field]}」？"
        for field in ("材质", "品名", "产地候选"):
            if (field in a) != (field in b):
                return f"「{a.get(field) or b[field]}」是{field.removesuffix('候选')}吗？"
    return "请按原件给有歧义的两段文字加个空格。"


def parse(description, terms):
    output = {"原文": description}
    if not description.strip() or len(description) > 256 or SEPARATOR.fullmatch(description.translate(FULLWIDTH)):
        return dict(output, 状态="按原行核对")
    options = list(islice(readings(description, terms), 3))
    if not options:
        return dict(output, 状态="有未覆盖文字，按手册逐段核对")
    if len(options) > 1:
        return dict(output, 状态="分界待核", 读法示例=options, 确认问题=clarification(options))
    fields = options[0]
    if "规格" in fields:
        spec = fields["规格"].translate(FULLWIDTH).upper()
        sizes = re.findall(NUMBER, spec)
        # 只检查已识别的尺寸，不触碰牌号、卷号、原始精度或全角写法。
        if any(not size.strip("0.") for size in sizes) or re.search(r"[CL]\s*[X×*✕]", spec):
            return dict(output, 状态="规格待核", 读法示例=options,
                        确认问题=f"请核对原件上的规格「{fields['规格']}」。")
    if set(fields) == {"材质"} and fields["材质"].isdigit():
        return dict(output, 状态="孤立数字待核", 读法示例=options)
    return dict(output, 状态="已拆分", 字段=fields)


def parse_many(descriptions, terms):
    index = compile_terms(terms)
    return [parse(text, index) for text in descriptions]


def read_terms(path):
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("词表须为按字段分组的 JSON 对象")
    for field, words in data.items():
        if field not in ("品名", "材质", "产地候选") or not isinstance(words, list) or not all(
                isinstance(w, str) and w.strip() for w in words):
            raise ValueError("请按品名、材质、产地候选分别提供文本数组")
    return data


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    modes = cli.add_mutually_exclusive_group(required=True)
    modes.add_argument("description", nargs="?", help="一行原始物资描述")
    modes.add_argument("--batch", type=Path, help="UTF-8 JSON 字符串数组，保留原行顺序")
    cli.add_argument("--terms", type=Path, help="使用指定的当前项目词表代替内置示例词表")
    args = cli.parse_args()
    path = args.terms or Path(__file__).resolve().parents[1] / "references" / "material-terms.json"
    terms = read_terms(path)
    if args.batch:
        rows = json.loads(args.batch.read_text(encoding="utf-8-sig"))
        if not isinstance(rows, list) or not all(isinstance(row, str) for row in rows):
            cli.error("批量输入须为 JSON 字符串数组")
        result = parse_many(rows, terms)
    else:
        result = parse(args.description, terms)
    print(json.dumps(result, ensure_ascii=False))
