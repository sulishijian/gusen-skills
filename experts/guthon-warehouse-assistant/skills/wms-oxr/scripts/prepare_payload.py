"""Build wms.oxr arguments offline."""

import argparse
import base64
import io
import json
import os
import sys
from pathlib import Path


MAX_FILE_BYTES = 10 * 1024 * 1024
BLOCK = 3 * 65536  # Only the final Base64 block may need padding.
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


def compact_image(source, limit):
    try:
        from PIL import Image, ImageOps
    except ImportError:
        raise ValueError("图片超过参数上限。需要 Pillow 才能转码，也可换用更小的清晰图片。") from None

    try:
        image = Image.open(source)
    except Image.DecompressionBombError:
        raise ValueError("图片解码尺寸过大，请提供较小的清晰图片。") from None
    with image as original:
        if getattr(original, "n_frames", 1) > 1:
            raise ValueError("多帧图片超过参数上限。请提供更小的原格式文件，以保留所有帧。")
        rgb = ImageOps.exif_transpose(original)
        if rgb.mode != "RGB" or "transparency" in rgb.info:
            rgba = rgb.convert("RGBA")
            rgb = Image.new("RGB", rgba.size, "white")
            rgb.paste(rgba, mask=rgba.getchannel("A"))
        for quality in (90, 80, 70):
            with io.BytesIO() as buffer:
                rgb.save(buffer, format="JPEG", quality=quality, subsampling=0, optimize=True)
                if buffer.tell() <= limit:
                    return buffer.getvalue()
    raise ValueError("同尺寸彩色 JPEG 仍超过参数上限。请提供更小且清晰的文件。")


def read_block(source, remaining, limit=MAX_FILE_BYTES):
    count = min(remaining, limit)
    data = source.read(count)
    if len(data) != count or (count == remaining and source.read(1)):
        raise ValueError("附件大小已变化，请重新选择文件。")
    return data


def write_payload(output, source, size, name):
    # Windows inherits the private parent ACL. Never clean up a pre-existing file.
    stream = open(output, "xb", opener=lambda path, flags: os.open(path, flags, 0o600))
    try:
        with stream:
            stream.write(b'{"file": "')
            for remaining in range(size, 0, -BLOCK):
                stream.write(base64.b64encode(read_block(source, remaining, BLOCK)))
            stream.write(b'", "fileName": ' + json.dumps(name, ensure_ascii=False).encode() + b'}')
    except BaseException:
        output.unlink(missing_ok=True)
        raise


def prepare(source, output, max_base64_chars):
    if max_base64_chars is not None and max_base64_chars < 4:
        raise ValueError("--max-base64-chars 必须至少为 4。")
    suffix = source.suffix.lower()
    if suffix not in HEADERS:
        raise ValueError("仅支持 PDF、PNG、JPEG、BMP、TIFF 和 WebP。")
    with source.open("rb") as stream:
        size = os.fstat(stream.fileno()).st_size
        if not size:
            raise ValueError("附件为空。")
        if size > MAX_FILE_BYTES:
            raise ValueError("附件超过 10 MB。请提供更小的文件。")
        head = stream.peek(12)
        if not head.startswith(HEADERS[suffix]) or (suffix == ".webp" and head[8:12] != b"WEBP"):
            raise ValueError("附件文件头与扩展名不符。请核对文件格式。")
        limit = max_base64_chars // 4 * 3 if max_base64_chars else MAX_FILE_BYTES
        if size > limit:
            if suffix == ".pdf":
                raise ValueError("PDF 超过参数上限。请提供更小的 PDF。")
            jpeg = compact_image(io.BytesIO(read_block(stream, size)), limit)
            prepared = len(jpeg)
            write_payload(output, io.BytesIO(jpeg), prepared, source.with_suffix(".jpg").name)
        else:
            prepared = size
            write_payload(output, stream, size, source.name)
    return {
        "original_bytes": size,
        "prepared_bytes": prepared,
        "base64_chars": (prepared + 2) // 3 * 4,
        "converted_to_jpeg": size > limit,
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
