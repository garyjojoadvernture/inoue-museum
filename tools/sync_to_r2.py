#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
井上博物馆 · 图片增量同步到 Cloudflare R2
=========================================
用 S3 兼容 API + boto3 并发上传，支持增量（只传变化的图）、断点续传。

上传结构（R2 bucket 内）：
    images/<原相对路径>         主图（来自 images-opt/）
    images/_thumb/<原相对路径>  缩略图（来自 images-opt/_thumb/）
与网站现有 images/ 路径一致 → 网站只需把路径前缀换成 R2 域名。

凭证：R2 的 S3 API 需要 Access Key ID / Secret Access Key（在 Cloudflare
Dashboard → R2 → Manage R2 API Tokens 创建），通过环境变量或 --env-file 提供：
    R2_ACCOUNT_ID, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY
可选 R2_BUCKET（默认 inoue-museum）。

用法：
    python3 tools/sync_to_r2.py --check            # 只检查配置与连通性，不上传
    python3 tools/sync_to_r2.py                    # 增量上传（跳过已存在且大小一致的）
    python3 tools/sync_to_r2.py --force            # 强制重传全部
    python3 tools/sync_to_r2.py --workers 16       # 并发数（默认 12）
    python3 tools/sync_to_r2.py --dry-run          # 只看会传哪些，不实际传
"""
import os
import sys
import json
import argparse
import concurrent.futures
import threading
from pathlib import Path

try:
    import boto3
    from botocore.config import Config
except ImportError:
    print("错误：缺少 boto3，请先 pip install --user boto3")
    sys.exit(1)

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OPT_DIR = os.path.join(PROJECT, "images-opt")
STATE_FILE = os.path.join(PROJECT, "tools", "r2-upload-state.json")

_print_lock = threading.Lock()


def log(*args):
    with _print_lock:
        print(*args, flush=True)


def load_env_file(path):
    """读取 KEY=VALUE 格式的 env 文件（不覆盖已有环境变量）"""
    if not path or not os.path.isfile(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip().strip('"').strip("'")
            if k and k not in os.environ:
                os.environ[k] = v


def get_config(args):
    load_env_file(args.env_file)
    account = os.environ.get("R2_ACCOUNT_ID")
    akid = os.environ.get("R2_ACCESS_KEY_ID")
    secret = os.environ.get("R2_SECRET_ACCESS_KEY")
    bucket = os.environ.get("R2_BUCKET", "inoue-museum")
    missing = [n for n, v in [("R2_ACCOUNT_ID", account), ("R2_ACCESS_KEY_ID", akid),
                              ("R2_SECRET_ACCESS_KEY", secret)] if not v]
    if missing:
        log(f"错误：缺少凭证环境变量: {', '.join(missing)}")
        log("请在 Cloudflare Dashboard → R2 → Manage R2 API Tokens 创建凭证，")
        log("并用 --env-file 指向一个 KEY=VALUE 文件，或导出为环境变量。")
        sys.exit(1)
    return account, akid, secret, bucket


def make_client(account, akid, secret):
    return boto3.client(
        "s3",
        endpoint_url=f"https://{account}.r2.cloudflarestorage.com",
        aws_access_key_id=akid,
        aws_secret_access_key=secret,
        region_name="auto",
        config=Config(max_pool_connections=32, retries={"max_attempts": 5, "mode": "adaptive"}),
    )


def scan_local():
    """返回 {r2_key: local_path}，key 形如 images/goods/... 或 images/_thumb/..."""
    items = {}
    if not os.path.isdir(OPT_DIR):
        log(f"错误：压缩图目录不存在 {OPT_DIR}")
        sys.exit(1)
    # 主图：images-opt/goods/... -> images/goods/...
    for root, dirs, files in os.walk(OPT_DIR):
        dirs[:] = [d for d in dirs if d != "_thumb"]
        for f in files:
            if f.startswith("."):
                continue
            lp = os.path.join(root, f)
            rel = os.path.relpath(lp, OPT_DIR)
            items["images/" + rel] = lp
    # 缩略图：images-opt/_thumb/goods/... -> images/_thumb/goods/...
    thumb_root = os.path.join(OPT_DIR, "_thumb")
    if os.path.isdir(thumb_root):
        for root, dirs, files in os.walk(thumb_root):
            for f in files:
                if f.startswith("."):
                    continue
                lp = os.path.join(root, f)
                rel = os.path.relpath(lp, thumb_root)
                items["images/_thumb/" + rel] = lp
    return items


def list_remote(client, bucket):
    """列出 bucket 里已有对象 {key: size}"""
    remote = {}
    token = None
    while True:
        kw = {"Bucket": bucket, "MaxKeys": 1000}
        if token:
            kw["ContinuationToken"] = token
        resp = client.list_objects_v2(**kw)
        for obj in resp.get("Contents", []):
            remote[obj["Key"]] = obj["Size"]
        if resp.get("IsTruncated"):
            token = resp.get("NextContinuationToken")
        else:
            break
    return remote


def content_type(path):
    ext = os.path.splitext(path)[1].lower()
    return {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
            ".webp": "image/webp"}.get(ext, "application/octet-stream")


def upload_one(client, bucket, key, local_path):
    client.upload_file(
        local_path, bucket, key,
        ExtraArgs={"ContentType": content_type(local_path), "CacheControl": "public, max-age=31536000"},
    )
    return key


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="只检查配置与连通性")
    ap.add_argument("--force", action="store_true", help="强制重传全部")
    ap.add_argument("--dry-run", action="store_true", help="只列出会传的文件")
    ap.add_argument("--workers", type=int, default=12)
    ap.add_argument("--env-file", default=os.path.join(PROJECT, "tools", ".r2.env"))
    args = ap.parse_args()

    account, akid, secret, bucket = get_config(args)
    client = make_client(account, akid, secret)

    if args.check:
        log(f"账号: {account}")
        log(f"Bucket: {bucket}")
        try:
            client.head_bucket(Bucket=bucket)
            log("✅ 连通成功，bucket 存在")
        except Exception as e:
            log(f"❌ 连接失败: {e}")
            sys.exit(1)
        return

    local = scan_local()
    log(f"本地压缩图: {len(local)} 个  ({sum(os.path.getsize(p) for p in local.values())/1024/1024:.0f} MB)")

    if args.force:
        remote = {}
    else:
        try:
            remote = list_remote(client, bucket)
        except Exception as e:
            log(f"列出远端对象失败: {e}")
            sys.exit(1)
        log(f"R2 已有对象: {len(remote)} 个")

    # 需要上传：远端不存在，或大小不同
    todo = []
    for key, lp in local.items():
        lsize = os.path.getsize(lp)
        if key not in remote or remote[key] != lsize:
            todo.append((key, lp, lsize))

    log(f"需要上传: {len(todo)} 个  ({sum(t[2] for t in todo)/1024/1024:.1f} MB)")

    if args.dry_run:
        for key, _, _ in todo[:30]:
            log("  ", key)
        if len(todo) > 30:
            log(f"   ... 还有 {len(todo)-30} 个")
        return

    if not todo:
        log("✅ 已是最新，无需上传")
        return

    done = 0
    failed = []
    total_bytes = sum(t[2] for t in todo)

    def task(item):
        key, lp, _ = item
        upload_one(client, bucket, key, lp)
        return key

    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futures = {ex.submit(task, it): it for it in todo}
        for fut in concurrent.futures.as_completed(futures):
            key, lp, size = futures[fut]
            try:
                fut.result()
                done += 1
                if done % 50 == 0 or done == len(todo):
                    log(f"  上传 {done}/{len(todo)} ...")
            except Exception as e:
                failed.append((key, str(e)))

    log()
    log(f"上传完成: {done}/{len(todo)} 成功, {len(failed)} 失败")
    if failed:
        log("失败清单:")
        for k, e in failed[:20]:
            log(f"  {k}: {e}")

    # 写状态备份（记录本地文件清单，便于审计）
    state = {"bucket": bucket, "synced_at": __import__("datetime").datetime.now().isoformat(),
             "files": len(local), "total_bytes": sum(os.path.getsize(p) for p in local.values())}
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
