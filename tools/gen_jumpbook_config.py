#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""扫描 jumpbook 图片目录，生成 jumpbook-config.js（路径相对脚本计算，可移植）"""
import os
import re
import json

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.join(PROJECT, "images", "goods", "slamdunk", "jumpbook")
OUT = os.path.join(PROJECT, "goods", "slamdunk", "jumpbook", "jumpbook-config.js")

CATEGORY_TITLES = {
    "Cover":      {"zh": "封面", "en": "Cover", "ja": "表紙"},
    "All-Star":   {"zh": "全明星", "en": "All-Star", "ja": "オールスター"},
    "Artists":    {"zh": "画家特辑", "en": "Artists", "ja": "アーティスト"},
    "ShortStory": {"zh": "短篇", "en": "Short Stories", "ja": "短編"},
    "Poster":     {"zh": "海报", "en": "Poster", "ja": "ポスター"},
}
CAT_ORDER = ["Cover", "All-Star", "Artists", "ShortStory", "Poster"]
IMG_EXT = (".jpg", ".jpeg", ".png", ".webp")


def natural_key(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r'(\d+)', s)]


def make_label(dirname):
    s = dirname
    s = re.sub(r'^\d+-', '', s)
    m_date = re.search(r'(\d{4})(\d{2})(\d{2})', s)
    parts = []
    if m_date:
        parts.append(f"{m_date.group(1)}.{m_date.group(2)}.{m_date.group(3)}")
        rest = s[m_date.end():]
    else:
        rest = s
    m_no = re.match(r'NO?\.?\s*(\d+(?:-\d+)?)', rest, re.I)
    if m_no:
        parts.append(f"No.{m_no.group(1)}")
        rest = rest[m_no.end():]
    rest = rest.strip(" -_")
    if rest:
        parts.append(rest)
    return " ".join(parts) if parts else dirname


def generate(image_path="../../../images/goods/slamdunk/jumpbook/"):
    categories = []
    total = 0
    for cat in CAT_ORDER:
        cat_dir = os.path.join(ROOT, cat)
        if not os.path.isdir(cat_dir):
            continue
        issues = []
        for issue in sorted(os.listdir(cat_dir), key=natural_key):
            ip = os.path.join(cat_dir, issue)
            if not os.path.isdir(ip):
                continue
            files = sorted([f for f in os.listdir(ip)
                            if os.path.isfile(os.path.join(ip, f)) and f.lower().endswith(IMG_EXT)],
                           key=natural_key)
            if not files:
                continue
            issues.append({
                "dir": f"{cat}/{issue}",
                "label": make_label(issue),
                "cover": files[0],
                "files": files,
                "zoomin": cat == "Cover",
            })
            total += len(files)
        categories.append({
            "key": cat,
            "title": CATEGORY_TITLES.get(cat, {"zh": cat, "en": cat, "ja": cat}),
            "issues": issues,
        })
    config = {"imagePath": image_path, "categories": categories}
    header = """/**
 * SLAM DUNK JUMP 杂志收藏配置（自动生成，请勿手动编辑）
 * 由 tools/gen_jumpbook_config.py 扫描图片目录生成
 * 重新生成：python3 tools/gen_jumpbook_config.py
 * imagePath 会被发布脚本按目标（本地/R2）自动改写
 */
const JUMPBOOK_CONFIG = """
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(header)
        f.write(json.dumps(config, ensure_ascii=False, indent=2))
        f.write(";\n")
    print(f"已生成: {OUT}")
    for c in categories:
        print(f"  {c['key']}: {len(c['issues'])} 期, {sum(len(i['files']) for i in c['issues'])} 张")
    print(f"图片总数: {total}")


if __name__ == "__main__":
    generate()
