# 井上博物馆 · 图片压缩、R2 托管与发布流程

## 架构

```
www.inouemuseum.com   → GitHub Pages（网站代码，几 MB）
img.inouemuseum.com   → Cloudflare R2（压缩图 522 MB，全球 CDN，零出口流量费）
```

原图 `images/`（2.5 GB）始终不动，所有处理基于压缩副本 `images-opt/`。

## 工具一览

| 脚本 | 作用 |
|------|------|
| `optimize_images.py` | `images/` → `images-opt/` 压缩；`--incremental` 只处理新增/改动的图 |
| `gen_jumpbook_config.py` | 扫描 jumpbook 目录，重新生成 `jumpbook-config.js`（新增期号后必跑） |
| `sync_to_r2.py` | 增量上传 `images-opt/` 到 R2（只传变化的，并发）；`--check` 测连通 |
| `prepare_release.py` | 生成 `release/`；`--target r2` 时图片路径替换为 R2 域名、不打包图片 |
| `update.py` | **一键全流程**：增量压缩 → 刷新配置 → 增量上传 → 生成 release |
| `r2-upload-state.json` | 上传状态记录（审计用） |

## 首次部署（已完成 NS 迁移后）

1. 在 Cloudflare Dashboard → R2 创建 bucket `inoue-museum`
2. R2 → Manage R2 API Tokens → 创建 token（权限：Object Read & Write），记下
   Account ID / Access Key ID / Secret Access Key
3. 把这些写入 `tools/.r2.env`（**此文件含密钥，勿提交到 git**）：
   ```
   R2_ACCOUNT_ID=你的account_id
   R2_ACCESS_KEY_ID=你的access_key
   R2_SECRET_ACCESS_KEY=你的secret_key
   R2_BUCKET=inoue-museum
   ```
4. R2 bucket → Settings → Custom Domains → 绑定 `img.inouemuseum.com`
5. 本地执行：
   ```bash
   python3 tools/update.py --check     # 先测连通
   python3 tools/update.py             # 全流程：上传+生成release
   ```
6. 本地预览 `release/` 确认图片正常 → push 到 GitHub Pages

## 日常更新（新增图片后）

```bash
# 1. 把新图放进 project/images/ 对应目录（放原图）
# 2. 一条命令搞定：
python3 tools/update.py

# 完成后：
#   images-opt/   新增了对应压缩图
#   R2            只上传了新增的图（增量）
#   release/      已重新生成（先移走旧的）
# 再把 release/ push 到 GitHub Pages 即可
```

如果只想本地看效果、不上传：
```bash
python3 tools/update.py --no-upload
```

## 增量原理

- **压缩增量**：比较源文件 mtime 与已压缩目标，未变化则跳过（1862 张秒过）
- **上传增量**：列出 R2 已有对象，按 key + 大小比对，只传缺失/变化的
- **路径零改动**：R2 里保持 `images/...` 结构（与网站原路径一致），
  发布脚本把 `../../../images/...` 批量替换为 `https://img.inouemuseum.com/images/...`

## 回退

- 原图始终在 `images/`，从未改动
- `python3 tools/prepare_release.py --target local --source orig` 可用原图重新生成本地版
- 站点代码源文件从未改过，回退只需重新生成 release

## 安全提示

`tools/.r2.env` 含 R2 密钥，已加入 `.gitignore`。**切勿提交或分享。**
