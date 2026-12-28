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
   - 模式二：`crops images qcimages clips qcclips picks bridges qcbridges bpicks audio compose`
   - 模式一：`prep clips qcclips composite picks audio compose`

## 文件

| 文件 | 作用 |
|---|---|
| `spec/storyboard_rules.md`、`spec/mode1_rules.md` | 分镜规程（平台调用模型时的全部依据） |
| `storyboard.py` | 自动分镜、规则检查、转换成 plan / narration / crops |
| `pipeline/run_i2v.py` | 改图、主镜头、过渡（Gemini / HappyWan / Wan） |
| `pipeline/qc.py` | 质检：判 3 级否决；主镜头和过渡被否决就逐级补拍下一家引擎，改图重做一轮仍不过则流水线停下等管理员；千问为主、Claude 兜底 |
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

## 主镜头模式（2026-12-28 起）

只有国外、国内两种，择优已取消。每个镜头先只生成首选引擎，质检否决了才逐级补拍：国外 Gemini → HappyWan → Wan，国内 HappyWan → Wan（不用 Gemini）。都不过的进审核页。
