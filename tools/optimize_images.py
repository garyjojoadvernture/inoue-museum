#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
井上博物馆图片压缩工具
=====================
把 project/images/ 下的图片压缩，输出到 project/images-opt/（镜像原目录结构，文件名不变）。

策略：
- JPEG/JPEG 原图：保持 .jpg 扩展名（不转 WebP，避免改代码引用），长边限制 + 质量压缩
- PNG：保持 .png（有透明通道的保留），做调色板/无损压缩
- 同时为每张图生成一份缩略图到 images-opt/_thumb/（长边 400px），供列表页未来切换

用法：
    python3 tools/optimize_images.py               # 全量压缩
    python3 tools/optimize_images.py --incremental # 增量：只压缩新增/改动的图
    python3 tools/optimize_images.py --dry-run     # 只看预估，不写文件
    python3 tools/optimize_images.py --limit-jpg 1600 --quality 80

输出：
    images-opt/<原相对路径>            压缩后的图（同名同扩展名）
    images-opt/_thumb/<原相对路径>     缩略图（同名）
    tools/optimize-report.json         压缩报告（逐文件前后体积）
"""
import os
import sys
import json
import argparse
from PIL import Image, ImageOps

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(PROJECT, "images")
DST = os.path.join(PROJECT, "images-opt")
THUMB = os.path.join(DST, "_thumb")
REPORT = os.path.join(PROJECT, "tools", "optimize-report.json")

IMG_EXT = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}

def process(src_path, dst_path, thumb_path, max_side, quality, thumb_side):
    """压缩单张图，返回 (原始字节, 压缩字节, 缩略图字节)"""
    orig = os.path.getsize(src_path)
    with Image.open(src_path) as im:
        im = ImageOps.exif_transpose(im)  # 修正 iPhone 拍摄方向
        has_alpha = im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info)
        fmt = im.format

        def save(img, path, q):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            ext = os.path.splitext(path)[1].lower()
            if ext in (".jpg", ".jpeg"):
                if img.mode in ("RGBA", "LA", "P"):
                    img = img.convert("RGB")
                img.save(path, "JPEG", quality=q, optimize=True, progressive=True, subsampling=2)
            elif ext == ".png":
                img.save(path, "PNG", optimize=True)
            elif ext == ".webp":
                img.save(path, "WEBP", quality=q, method=6)

        # 主图：限制长边
        main = im.copy()
        if max(main.size) > max_side:
            main.thumbnail((max_side, max_side), Image.LANCZOS)
        save(main, dst_path, quality)

        # 若压缩后反而更大，直接复制原图（保证不劣化）
        if os.path.getsize(dst_path) >= orig:
            import shutil
            shutil.copy2(src_path, dst_path)

        # 缩略图
        t = im.copy()
        if max(t.size) > thumb_side:
            t.thumbnail((thumb_side, thumb_side), Image.LANCZOS)
        save(t, thumb_path, min(quality, 72))

    return orig, os.path.getsize(dst_path), os.path.getsize(thumb_path)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--max-side", type=int, default=1600)
    ap.add_argument("--quality", type=int, default=80)
    ap.add_argument("--thumb-side", type=int, default=400)
    ap.add_argument("--limit", type=int, default=0, help="只处理前 N 张（测试用）")
    ap.add_argument("--incremental", action="store_true", help="增量：跳过已压缩且未变化的图")
    args = ap.parse_args()

    files = []
    for root, dirs, names in os.walk(SRC):
        for n in names:
            if n.lower().startswith("."):
                continue
            if os.path.splitext(n)[1].lower() in IMG_EXT:
                files.append(os.path.join(root, n))
    files.sort()
    if args.limit:
        files = files[:args.limit]

    print(f"发现 {len(files)} 张图片" + ("（dry-run，不写文件）" if args.dry_run else ""))

    total_orig = total_main = total_thumb = 0
    records = []
    errors = []
    skipped = 0
    for i, src in enumerate(files, 1):
        rel = os.path.relpath(src, SRC)
        dst = os.path.join(DST, rel)
        tmb = os.path.join(THUMB, rel)
        # 增量：目标主图和缩略图都存在，且目标不早于源文件的修改时间 → 跳过
        if args.incremental and not args.dry_run:
            if os.path.isfile(dst) and os.path.isfile(tmb):
                src_mtime = os.path.getmtime(src)
                if os.path.getmtime(dst) >= src_mtime and os.path.getmtime(tmb) >= src_mtime:
                    skipped += 1
                    o = os.path.getsize(src)
                    m = os.path.getsize(dst)
                    t = os.path.getsize(tmb)
                    total_orig += o
                    total_main += m
                    total_thumb += t
                    # 记录仍写入报告（复用已有体积）
                    records.append({"path": rel, "orig": o, "main": m, "thumb": t,
                                    "skipped": True})
                    continue
        try:
            if args.dry_run:
                o = os.path.getsize(src)
                with Image.open(src) as im:
                    w, h = im.size
                # 粗估：长边缩放到 max_side 后面积比 × 质量系数
                scale = min(1.0, args.max_side / max(w, h))
                est = o * scale * scale * 0.55
                tot_main, tot_thumb = est, est * 0.12
            else:
                o, tot_main, tot_thumb = process(src, dst, tmb, args.max_side, args.quality, args.thumb_side)
            total_orig += o
            total_main += tot_main
            total_thumb += tot_thumb
            records.append({"path": rel, "orig": o, "main": round(tot_main), "thumb": round(tot_thumb)})
        except Exception as e:
            errors.append({"path": rel, "error": str(e)})
        if i % 200 == 0 or i == len(files):
            print(f"  处理 {i}/{len(files)} ...")

    print()
    if args.incremental:
        print(f"增量模式:   跳过 {skipped} 张未变化，实际处理 {len(files)-skipped-len(errors)} 张")
    print(f"原始体积:   {total_orig/1024/1024:.1f} MB")
    print(f"压缩后主图: {total_main/1024/1024:.1f} MB  ({total_main/total_orig*100:.1f}%)")
    print(f"缩略图:     {total_thumb/1024/1024:.1f} MB")
    print(f"合计:       {(total_main+total_thumb)/1024/1024:.1f} MB  ({(total_main+total_thumb)/total_orig*100:.1f}%)")
    if errors:
        print(f"失败: {len(errors)} 张")
        for e in errors[:10]:
            print(f"  {e['path']}: {e['error']}")

    if not args.dry_run:
        with open(REPORT, "w", encoding="utf-8") as f:
            json.dump({"summary": {
                "files": len(files), "orig": total_orig,
                "main": total_main, "thumb": total_thumb,
                "max_side": args.max_side, "quality": args.quality
            }, "errors": errors, "records": records}, f, ensure_ascii=False, indent=2)
        print(f"报告已写入: {REPORT}")

if __name__ == "__main__":
    main()
