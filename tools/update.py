#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
井上博物馆 · 一键增量更新
=========================
新增图片后，只需一条命令完成全流程：
  1. 增量压缩（images/ 里新增/改动的图 → images-opt/）
  2. 重新生成 jumpbook 等扫描型配置
  3. 增量上传图片到 R2（只传变化的）
  4. 生成线上版 release/（图片路径指向 R2）

用法：
    python3 tools/update.py              # 全流程（压缩→配置→上传→发布）
    python3 tools/update.py --no-upload  # 跳过上传（只想生成发布版）
    python3 tools/update.py --check      # 只检查 R2 连通性
    python3 tools/update.py --env-file /path/to/.r2.env
"""
import os
import sys
import argparse
import subprocess

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(PROJECT, "tools")


def run(script, extra_args=None, env=None):
    cmd = [sys.executable, os.path.join(TOOLS, script)] + (extra_args or [])
    print(f"\n{'='*60}\n▶ 运行 {script} {' '.join(extra_args or [])}\n{'='*60}")
    r = subprocess.run(cmd, cwd=PROJECT, env=env)
    if r.returncode != 0:
        print(f"\n❌ {script} 执行失败（退出码 {r.returncode}），流程中止。")
        sys.exit(r.returncode)


def check_release_empty():
    release = os.path.join(PROJECT, "release")
    if os.path.isdir(release) and os.listdir(release):
        print(f"提示：release/ 非空，prepare_release 会报错。")
        print(f"请先移走：{release}")
        sys.exit(1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-upload", action="store_true", help="跳过 R2 上传")
    ap.add_argument("--check", action="store_true", help="只检查 R2 连通性")
    ap.add_argument("--env-file", default=os.path.join(TOOLS, ".r2.env"))
    args = ap.parse_args()

    env = os.environ.copy()
    env["R2_ENV_FILE"] = args.env_file

    if args.check:
        run("sync_to_r2.py", ["--check", "--env-file", args.env_file], env)
        return

    # 1. 增量压缩
    run("optimize_images.py", ["--incremental"], env)
    # 2. 生成扫描型配置
    run("gen_jumpbook_config.py", [], env)
    # 3. 增量上传到 R2
    if not args.no_upload:
        run("sync_to_r2.py", ["--env-file", args.env_file], env)
    # 4. 生成线上版（R2 模式）
    check_release_empty()
    run("prepare_release.py", ["--target", "r2"], env)

    print(f"\n{'='*60}")
    print("✅ 全流程完成。release/ 已生成（走 R2 图片）。")
    print("下一步：把 release/ 部署到 GitHub Pages（或本地预览验证）。")
    print("="*60)


if __name__ == "__main__":
    main()
