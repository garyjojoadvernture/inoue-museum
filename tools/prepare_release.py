#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
生成发布版本（release/）：站点代码 + 图片。

两种模式：
  --target local  （默认）图片随站点一起放进 release/images/（走 GitHub Pages）
  --target r2             图片不放进 release，代码里的图片路径替换为 R2 绝对 URL

本地原图 images/ 与 images-opt/ 都保持不变。

用法：
    python3 tools/prepare_release.py                      # 本地模式，压缩图随站点
    python3 tools/prepare_release.py --target r2          # R2 模式，路径指向 img.inouemuseum.com
    python3 tools/prepare_release.py --target r2 --r2-domain https://img.example.com
    python3 tools/prepare_release.py --source orig        # 用原图（对比/回退用）
    RELEASE_DIR=/path/to/out python3 tools/prepare_release.py
"""
import os
import sys
import re
import shutil
import argparse

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RELEASE = os.environ.get("RELEASE_DIR", os.path.join(PROJECT, "release"))
SRC_IMAGES = os.path.join(PROJECT, "images")
OPT_IMAGES = os.path.join(PROJECT, "images-opt")
DEFAULT_R2_DOMAIN = "https://img.inouemuseum.com"

SKIP_FILES = {".DS_Store", "Thumbs.db"}
SKIP_EXT = {".pyc"}
TEXT_EXT = {".html", ".js", ".css", ".json", ".htm"}


def skip_dir(name):
    return (name in {"images", "images-opt", "tools", ".git", ".vscode", ".claude", "__pycache__"}
            or name.startswith("release"))


def copy_tree(src, dst, skip_top_images=False):
    count = 0
    for root, dirs, files in os.walk(src):
        rel_root = os.path.relpath(root, src)
        dirs[:] = [d for d in dirs if not skip_dir(d)]
        if skip_top_images and rel_root == "." and "images" in dirs:
            dirs.remove("images")
        for f in files:
            if f in SKIP_FILES or os.path.splitext(f)[1] in SKIP_EXT:
                continue
            s = os.path.join(root, f)
            rel = os.path.relpath(s, src)
            d = os.path.join(dst, rel)
            os.makedirs(os.path.dirname(d), exist_ok=True)
            shutil.copy2(s, d)
            count += 1
    return count


# 匹配各种相对路径前缀 + images/：../../../images/  ../../images/  ../images/  ./images/  images/
# 保留 images/ 本身（只替换前缀），与 R2 上的 key（images/goods/...）保持一致
IMG_PATH_RE = re.compile(r'(?:\.\./)*(images/)')

# 页面里的 encodePath 原本按 '/' 切分逐段编码，本地相对路径没问题；
# 但 R2 绝对路径 https://... 的 'https:' 会被 encodeURIComponent 破坏成 'https%3A'。
# 这里替换成一个能识别完整 URL、只编码路径段的兼容版本。
OLD_ENCODE = """function encodePath(path) {
            return path.split('/').map(function(s) {
                return encodeURIComponent(s.normalize ? s.normalize('NFC') : s);
            }).join('/');
        }"""

NEW_ENCODE = """function encodePath(path) {
            var m = path.match(/^(https?:\\/\\/[^/]+)(\\/.*)$/);
            var prefix = '', rest = path;
            if (m) { prefix = m[1]; rest = m[2]; }
            var encoded = rest.split('/').map(function(s) {
                return encodeURIComponent(s.normalize ? s.normalize('NFC') : s);
            }).join('/');
            return prefix + encoded;
        }"""


def patch_encode_path():
    """R2 模式：把 encodePath 替换成兼容完整 URL 的版本，修复图片 404。"""
    changed = 0
    for root, dirs, files in os.walk(RELEASE):
        for f in files:
            if os.path.splitext(f)[1].lower() not in TEXT_EXT:
                continue
            p = os.path.join(root, f)
            try:
                with open(p, encoding="utf-8") as fh:
                    text = fh.read()
            except (UnicodeDecodeError, IsADirectoryError):
                continue
            if OLD_ENCODE in text:
                new = text.replace(OLD_ENCODE, NEW_ENCODE)
                with open(p, "w", encoding="utf-8") as fh:
                    fh.write(new)
                changed += 1
    return changed


def rewrite_paths_in_release(domain):
    """R2 模式：把发布版所有文本文件中的相对图片路径替换为 R2 绝对 URL。
    例如 ../../../images/goods/x.jpg -> https://img.inouemuseum.com/images/goods/x.jpg
    images/ 保留（R2 上的对象 key 就是 images/goods/...）。

    幂等设计：
      - 源文件可能已是绝对 URL（根目录本身即线上版），此时跳过，避免双重域名；
      - 已是双重域名的（历史遗留），归一化为单域名。
    返回被改写的文件数。"""
    base = domain.rstrip("/") + "/"
    import re as _re
    double_re = _re.compile(r'https?://[^/]+/(https?://[^/]+/images/)')
    changed = 0
    for root, dirs, files in os.walk(RELEASE):
        for f in files:
            ext = os.path.splitext(f)[1].lower()
            if ext not in TEXT_EXT:
                continue
            p = os.path.join(root, f)
            try:
                with open(p, encoding="utf-8") as fh:
                    text = fh.read()
            except (UnicodeDecodeError, IsADirectoryError):
                continue
            original = text
            # 1) 先归一化历史遗留的双重域名
            text = double_re.sub(lambda m: m.group(1), text)
            # 2) 只替换"纯相对"的 images/：前面不能紧邻 :// 或域名
            #    用负向后行断言排除已是绝对 URL 的情况
            text = _re.sub(r'(?<!://)(?<!img\.inouemuseum\.com/)((?:\.\./)*(images/))',
                           lambda m: base + m.group(2), text)
            if text != original:
                with open(p, "w", encoding="utf-8") as fh:
                    fh.write(text)
                changed += 1
    return changed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", choices=["opt", "orig"], default="opt")
    ap.add_argument("--target", choices=["local", "r2"], default="local")
    ap.add_argument("--r2-domain", default=DEFAULT_R2_DOMAIN, help="R2 图片域名（--target r2 时生效）")
    args = ap.parse_args()

    image_src = OPT_IMAGES if args.source == "opt" else SRC_IMAGES
    if args.target == "local" and not os.path.isdir(image_src):
        print(f"错误：源图片目录不存在 {image_src}")
        sys.exit(1)
    if os.path.exists(RELEASE) and os.listdir(RELEASE):
        print(f"错误：输出目录非空，请先移走：{RELEASE}")
        sys.exit(1)

    os.makedirs(RELEASE, exist_ok=True)
    n_site = copy_tree(PROJECT, RELEASE, skip_top_images=True)

    if args.target == "local":
        n_img = copy_tree(image_src, os.path.join(RELEASE, "images"))
    else:
        n_img = 0  # R2 模式不复制图片

    total = 0
    for r, d, fs in os.walk(RELEASE):
        for f in fs:
            total += os.path.getsize(os.path.join(r, f))

    print(f"发布版已生成: {RELEASE}")
    print(f"  目标模式: {'R2（图片走 ' + args.r2_domain + '）' if args.target == 'r2' else '本地（图片随站点）'}")
    print(f"  站点文件: {n_site} 个")
    if args.target == "local":
        print(f"  图片文件: {n_img} 个（来源: {'压缩图 images-opt' if args.source=='opt' else '原图 images'}）")
    else:
        n_rewrite = rewrite_paths_in_release(args.r2_domain)
        n_patch = patch_encode_path()
        print(f"  图片文件: 0 个（全部走 R2）")
        print(f"  路径改写: {n_rewrite} 个文本文件已指向 R2 域名")
        print(f"  encodePath 补丁: {n_patch} 个文件（修复绝对 URL 编码）")
    print(f"  总体积:   {total/1024/1024:.1f} MB")


if __name__ == "__main__":
    main()
