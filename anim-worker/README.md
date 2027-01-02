# anim-worker：绘本转动画制作端

在阿里云新加坡轻量服务器 anim-worker 上运行（Docker）。本机只负责出分镜和收发文件。

## 一本书的完整流程

1. **本机出分镜**（Claude Opus 5.5，只看规程 + 页面图 + 文字层）
   ```
   python3 storyboard.py --pages books/<书> --out sb_<书>            # 模式二
   python3 storyboard.py --pages books/<书> --out sb_<书>_m1 --mode 1 # 模式一
   ```
   页面图按文件名排序；PDF 原稿另放 `text.json`（每页文字层），旁白用字以它为准。
2. **上传并开工**（cmd 里运行；私钥默认 `%USERPROFILE%\.ssh\anim-worker-secret.pem`，用户 admin）
   ```
   powershell -ExecutionPolicy Bypass -File deploy\anim.ps1 up  <书> -Pages books\<书> -Sb sb_<书>
   powershell -ExecutionPolicy Bypass -File deploy\anim.ps1 run <书> [-Engine domestic] [-Stages "..."]
   powershell -ExecutionPolicy Bypass -File deploy\anim.ps1 log <书>
   powershell -ExecutionPolicy Bypass -File deploy\anim.ps1 get <书>
   ```
3. 服务器上 `pipeline/run_book.sh` 按阶段执行，已完成的自动跳过：
   - 模式二：`sbreview engine crops images qcimages audio custreview clips qcclips picks bridges qcbridges bpicks compose review preview`
   - 模式一：`sbreview engine prep audio custreview clips qcclips composite picks compose review preview`
4. **分镜复核**（sbreview，管理员审分镜，由 Claude Opus 逐页对照原画核对，2026-12-28 定）：专查"画里的东西认错了没有"，
   有错直接改，改动记在 `sbreview_<书>.json`。15 页约 0.85 美元（《船的岛》实测）。
5. **按画风推荐引擎**（engine，2026-12-28 定）：Claude 看 4 页原画判断画风，推荐主镜头引擎的先后顺序，写进 plan 的
   `engine_order`（理由在 `engine_reason`），之后按它逐级补拍。国内模式只在 HappyWan、Wan 里排，不用 Gemini。
   约 0.02 美元。管理员可直接改 `engine_order`。
6. **用户审核**（custreview，2026-12-28 定）：改图和旁白做好后流水线停下，出 `final/confirm_<书>.html`：
   每个镜头一行，原页面（红框为取用范围）｜改图｜中文动作说明｜中英文旁白（可试听），每项可写修改意见。
   - 只能修改一轮；改后再出一次审核页，这一次只能确认。
   - 时限 1 天：不确认则按现有内容自动确认、继续制作（`deploy/expire.sh`，cron 每 10 分钟）。
   ```
   powershell -ExecutionPolicy Bypass -File deploy\anim.ps1 confirm <书>                        全部确认
   powershell -ExecutionPolicy Bypass -File deploy\anim.ps1 confirm <书> -Notes notes_<书>.json  提交修改意见
   ```
7. **样片与正片**：成片后另出带水印的 480p 样片 `final/preview_<书>_<语言>.mp4`。收费按预估价先充值，
   补齐差价后才给正片（平台侧实现）。

## 文件

| 文件 | 作用 |
|---|---|
| `spec/storyboard_rules.md`、`spec/mode1_rules.md` | 分镜规程（平台调用模型时的全部依据） |
| `storyboard.py` | 自动分镜、规则检查、转换成 plan / narration / crops |
| `pipeline/run_i2v.py` | 改图、主镜头、过渡（Gemini / HappyWan / Wan） |
| `pipeline/qc.py` | 质检：判 3 级否决；主镜头和过渡被否决就逐级补拍下一家引擎，改图重做一轮仍不过则流水线停下等管理员；千问为主、Claude 兜底 |
| `pipeline/sb_review.py` | 分镜复核（Claude 逐页对照原画，改正认错的物件、人物、旁白；写中文动作说明） |
| `pipeline/pick_engine.py`、`pipeline/engines.py` | 按画风推荐主镜头引擎顺序；各模式允许的引擎与逐级补拍顺序 |
| `pipeline/cust_review.py` | 用户审核页、确认 / 一轮修改、1 天超时自动确认 |
| `pipeline/preview.sh` | 带水印的 480p 样片 |
| `pipeline/review.py`、`pipeline/fix.py` | 管理员审核页与处理（接受 / 补充要求重做 / 换引擎 / 退回原画） |
| `pipeline/steps.py` | 裁图、选版本（取第一个通过质检的；国外 Gemini→HappyWan→Wan，国内 HappyWan→Wan）、抽尾帧 |
| `pipeline/mode1.py` | 模式一：原页补成 16:9、OCR 冻结遮罩、贴回原图文字 |
| `pipeline/run_audio.py` | 旁白（默认千问）、分场配乐（Lyria） |
| `pipeline/compose_book.py`、`finalize_web.sh` | 合成、720p/24 帧网页版、AI 生成标识 |
| `pipeline/cost_ledger.py` | 按日志算成本 |
| `deploy/bootstrap.sh`、`deploy/env.template`、`deploy/anim.ps1` | 服务器初始化、密钥模板、本机收发脚本 |

## 服务器维护

- 改了脚本：`cd /srv/anim/repo && sudo -u anim git pull`（代码只读挂载，不用重建镜像）
- 改了依赖（requirements.txt / Dockerfile）：再 `cd anim-worker && docker compose build`
- 密钥只放在 `/srv/anim/.env`（anim:anim，640），不进仓库。
- 存储开关 `STORAGE_PRIMARY`（2027-01-02 起）：`oss` 时订单文件只存阿里云 OSS 私有桶，R2 只作旧订单的读取回退；必须与 Render 上 nal-api 同时切换，步骤见 `ops/STORAGE_SWITCH.md`。
- 数据库每日备份（2027-01-02 起）：这台服务器还负责每天导出 nal-ai.org 与 apply 两个正式库到 OSS 私有桶，部署与恢复见 `ops/db-backup/README.md`；密钥在 `/srv/anim/backup.env`，与本目录的 `.env` 分开。
- 用户审核超时自动续跑：`(crontab -l 2>/dev/null; echo "*/10 * * * * /srv/anim/repo/anim-worker/deploy/expire.sh >> /srv/anim/work/expire.log 2>&1") | crontab -`（admin 用户，需在 docker 组）

## 主镜头模式（2026-12-28 起）

只有国外、国内两种，择优已取消。每个镜头先只生成首选引擎，质检否决了才逐级补拍：国外 Gemini → HappyWan → Wan，国内 HappyWan → Wan（不用 Gemini）。都不过的进审核页。
