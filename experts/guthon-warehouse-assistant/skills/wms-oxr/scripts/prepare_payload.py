"""Prepare local JSON arguments for wms.oxr. This script makes no network requests."""

import argparse
import base64
import io
import json
import os
import sys
from pathlib import Path


MAX_FILE_BYTES = 10 * 1024 * 1024
TIFF_HEADERS = (b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+")
HEADERS = {
    ".pdf": b"%PDF-",
    ".png": b"\x89PNG\r\n\x1a\n",
    ".jpg": b"\xff\xd8\xff",
    ".jpeg": b"\xff\xd8\xff",
    ".bmp": b"BM",
    ".tif": TIFF_HEADERS,
    ".tiff": TIFF_HEADERS,
    ".webp": b"RIFF",
}


def read_attachment(source):
    """Reject mismatched signatures before encoding. Does not validate page count."""
    suffix = source.suffix.lower()
    if suffix not in HEADERS:
        raise ValueError("仅支持 PDF、PNG、JPEG、BMP、TIFF 和 WebP。")
    with source.open("rb") as stream:
        data = stream.read(MAX_FILE_BYTES + 1)
    if not data:
        raise ValueError("附件为空。")
    if len(data) > MAX_FILE_BYTES:
        raise ValueError("附件超过 10 MB。请提供更小的文件。")
    if not data.startswith(HEADERS[suffix]) or (suffix == ".webp" and data[8:12] != b"WEBP"):
        raise ValueError("附件文件头与扩展名不符。请核对文件格式。")
    return data


def compact_image(source, limit):
    try:
        from PIL import Image, ImageOps
    except ImportError:
        raise ValueError("图片超过参数上限。需要 Pillow 才能转码，也可换用更小的清晰图片。") from None

    with Image.open(source) as original:
        if getattr(original, "n_frames", 1) > 1:
            raise ValueError("多帧图片超过参数上限。请提供更小的原格式文件，以保留所有帧。")
        image = ImageOps.exif_transpose(original).convert("RGBA")
        rgb = Image.new("RGB", image.size, "white")
        rgb.paste(image, mask=image.getchannel("A"))
        for quality in (90, 80, 70):
            with io.BytesIO() as buffer:
                rgb.save(buffer, format="JPEG", quality=quality, subsampling=0, optimize=True)
                if buffer.tell() <= limit:
                    return buffer.getvalue()
    raise ValueError("同尺寸彩色 JPEG 仍超过参数上限。请提供更小且清晰的文件。")


def write_payload(output, payload):
    # Use a private directory on Windows, where permissions follow the parent ACL.
    stream = open(output, "x", encoding="utf-8", opener=lambda path, flags: os.open(path, flags, 0o600))
    try:
        with stream:
            json.dump(payload, stream, ensure_ascii=False)
    except BaseException:
        output.unlink(missing_ok=True)
        raise


def prepare(source, output, max_base64_chars):
    limit = MAX_FILE_BYTES
    if max_base64_chars is not None:
        if max_base64_chars < 4:
            raise ValueError("--max-base64-chars 必须至少为 4。")
        limit = min(limit, (max_base64_chars // 4) * 3)

    data = read_attachment(source)
    original_bytes = len(data)
    converted = original_bytes > limit
    if converted:
        if source.suffix.lower() == ".pdf":
            raise ValueError("PDF 超过参数上限。请提供更小的 PDF。")
        data = compact_image(io.BytesIO(data), limit)
    file_name = source.with_suffix(".jpg").name if converted else source.name
    encoded = base64.b64encode(data).decode("ascii")
    write_payload(output, {"file": encoded, "fileName": file_name})
    return {
        "original_bytes": original_bytes,
        "prepared_bytes": len(data),
        "base64_chars": len(encoded),
        "converted_to_jpeg": converted,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("attachment", type=Path)
    parser.add_argument("output_json", type=Path)
    parser.add_argument("--max-base64-chars", type=int, help="客户端允许的 Base64 字符上限")
    args = parser.parse_args()
    try:
        metrics = prepare(args.attachment, args.output_json, args.max_base64_chars)
    except FileExistsError:
        print("输出文件已存在。请使用新路径。", file=sys.stderr)
        return 1
    except OSError:
        print("无法读取附件、处理图片或写入参数。请检查文件和目录权限。", file=sys.stderr)
        return 1
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 1
    print(json.dumps(metrics))
    return 0


if __name__ == "__main__":
    sys.exit(main())
