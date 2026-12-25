# AI 实验室（/lab）

有效期 1 个月，仅限注册用户，不包含在 Pro 内，到期后才能再买。开通 3 天内、从未打开过实验室（`lab_first_opened_at` 为空）可退款。

两档（2026-12-10）：
- `lab`：前两门（transformer、picturebook）¥50 → `app_metadata.lab_tier = "basic"`（旧订单没有 `lab_tier`，也按 basic）
- `lab_full`：三门 ¥100 → `lab_tier = "full"`
- `lab_upgrade`：有效期内的 basic 补差价 ¥50 → `lab_tier = "full"`，`lab_expiry` 不变，记 `lab_upgrade_payment_intent`、`lab_upgraded_at`
- 只对 full 开放的实验室 / 教材：`LAB_FULL_ONLY = {"tuning"}`（`services/user_service.py`），`lab_can_use()` 判断；`/lab/status` 返回 `tier`、`can_upgrade`
- 退款（`charge.refunded`）：`lab` / `lab_full` 收回整期课程；`lab_upgrade` 只退回 basic（须与 `lab_upgrade_payment_intent` 对上）。升级款可退的条件：升级 3 天内、从未打开过调教实验室（`lab_tuning_first_opened_at` 为空）

## 文件
- `transformer-lab.html`、`picturebook-lab.html`、`tuning-lab.html`：三个实验室程序。只由 `GET /api/v1/lab/page/{transformer|picturebook|tuning}` 在有效期内下发（no-store），不放在公开目录。
- `tuning-lab.html`（小模型调教实验室，2026-12-10 加入，只含在三门套餐里）：指令微调、LoRA、偏好对齐（DPO）、打分器（奖励模型）。
- `courses/text.md`、`courses/picturebook.md`、`courses/tuning.md`：配套教材，由 `GET /api/v1/lab/course/{text|picturebook|tuning}` 下发。插图在 `nal-web/public/lab/`。`tuning.md` 由 Claude Docs 里的教材导出（调教全景图另存为 `tuning-overview.png`）。

## 训练数据
只存在用户浏览器的 IndexedDB 中，库名 `nal-lab-<用户ID>`，不上传服务器。各实验室在同一个库里各占一个键：`transformer`、`picturebook`、`tuning`。调教实验室打开时会读取 `transformer` 键里的模型和语料作为底座（只读，不改动它）；自己的进度存在 `tuning` 键，语料来自文字实验室时不重复保存。课程到期、退款收回，或用户点击“结束课程”时，前端（`nal-web/src/lab/labApi.js`）会删除它。

## 文字识别资源（Tesseract 5.1.1，约 22MB）
同一套文件放在两处，目录结构相同：

```
<base>/tesseract/tesseract.min.js, worker.min.js
<base>/tesseract-core/*.wasm.js
<base>/tessdata/chi_sim.traineddata.gz, eng.traineddata.gz
```

- 海外：R2 公开桶的 `lab-assets/`。默认地址是 `R2_PUBLIC_BASE_URL/lab-assets`，也可以用 `LAB_ASSET_BASE_GLOBAL` 覆盖。
- 中国大陆：阿里云 OSS。地址填在 `LAB_ASSET_BASE_CN`。
- 两个桶都需要配置 CORS，允许 `https://www.nal-ai.org` 和 `https://v2.nal-ai.org` 发起 GET 请求。
- 访问地按请求头 `CF-IPCountry` 判断，这要求 API 域名经过 Cloudflare 代理。拿不到这个头时，前端按浏览器时区补判。两处都取不到资源时，程序回退到 jsdelivr。

## 付款
Stripe Checkout 的 `plan=lab`，金额 5000（CNY 分），不需要在 Stripe 后台预建产品。`charge.refunded` 会收回课程。

## 大客户批量购买（消费码，2026-12-11）

- 建表：在 Supabase SQL Editor 运行 `lab_codes.sql`（正式库、测试库各一次）。两张表 `lab_code_orders`、`lab_codes` 开启 RLS、不建策略，只由后端读写。
- 购买：`/lab/bulk`（登录）选档位（basic ¥50 / full ¥100 每人）和数量（2–500）→ `POST /api/v1/lab/bulk/checkout` 先建 pending 订单，再开 Stripe 付款（`plan = lab_bulk`，metadata 带 `order_id`）。
- 发码：webhook `checkout.session.completed` → `services/lab_codes.fulfill_order`：把订单从 pending 改成 paid，改成功的那一次才生成码（重复回调不重复生成）。码形如 `NAL-XXXX-XXXX-XXXX`（去掉 I、O、0、1，60 比特随机），付款后 6 个月内有效。
- 查看：`GET /api/v1/lab/bulk/orders` 返回购买者的订单和码；兑换人邮箱部分隐去。页面可复制未兑换的码（含兑换链接）或下载 CSV。
- 兑换：`/lab/redeem?code=…`（公开）。`GET /api/v1/lab/code/check` 检查码；`POST /api/v1/lab/redeem`（登录）原子占用码后开通：`lab_expiry = 兑换时 + 1 个月`，`lab_tier` 取码的档位，记 `lab_code`。课程有效期内不能兑换（码不会被占用）。
- 新用户：在兑换页用“消费码 + 邮箱 + 密码”注册。码暂存在本浏览器（localStorage `nal_lab_pending_code`，只给注册时填的邮箱用）；激活邮箱登录后，登录页把用户送到 `/lab`，`LabHome` 自动兑换。未开启邮箱确认时注册即兑换。
- 退款：`charge.refunded`（含部分退款）→ `lab_codes.refund_order`：按累计退款金额 ÷ 单价作废相应数量的未兑换码；已兑换的不动（未兑换的不够时日志提示人工核对）。

## 什么时候停止训练（2026-12-19）

两个实验室在训练指标下方都有一条提示（`#stopHint`，函数 `stopAdvice()`），只根据已保存的训练记录计算，刷新页面后照样显示。规则与教材一致：

- 文字实验室（教材第三课）：验证损失取最近 5 次的平均。连续 1000 步没有比最低点再低 0.02 → “可以停止”；比最低点高出 0.15 → “过拟合，建议现在停止”。没有验证集（语料不到约 2800 字）时，训练损失（平滑后）低于 0.5 → “已经背熟”。
  - 实测依据（约 5.2 万字语料、词表 1154）：“极速”验证损失约第 2700–3000 步见底（约 3.5），之后持平，规则停在约第 2700 步；“标准”约第 900–1200 步见底（约 3.5），之后训练损失 2.4→1.8、验证损失回升到 3.9–4.1，规则在约第 1600–2000 步提示过拟合。内置小样（1360 字，无验证集）约第 800 步训练损失降到 0.5。
- 绘本插画实验室（教材第三课、第六课）：
  - 阶段一：训练满 400 步后，还原误差最近 300 步降幅不到 3% → “可以进入阶段二”。
  - 阶段二：“没见过的页面·前五”取最近 10 次的平均。连续 300 步没有提高 2 个百分点以上 → “可以停止”；批内配对正确率（平滑后）≥ 95% 且没见过的页面比最高点低 15 个百分点以上 → “过拟合”。没有检验页时，批内配对正确率 ≥ 90% → “可以停止”（并提醒这不能证明读懂了新绘本）。
  - 绘本的阈值是经验规则，没有像文字实验室那样用真实绘本做过实测。
- 小模型调教实验室（教材第二、五、八课；提示框 `#sftHint`、`#dpoHint`、`#rmHint`，同一个 `stopAdvice()`）：
  - 指令微调：“答完会停”≥ 90%，且测试题损失（最近 3 次平均）连续 200 步没有比最低点再低 0.02 → “可以停止”；比最低点高出 0.3 → “过拟合”。
  - 偏好对齐：选对比例（最近 30 步）≥ 90% → “可以停止”；回答平均长度 ≥ 微调后 2 倍，或“答完会停”比微调后少 40 个百分点以上 → “调过头了”。
  - 打分器：训练对判对 ≥ 95% 且检验对判对连续 100 步没有提高 → “可以停止”。
  - 实测依据（内置小样、“标准”底座、171 道题）：全参数微调第 100 步答完会停 100%、测试题损失最低约 1.3，1500 步时升到 2.4，原作品损失 0.13 → 3.4；偏好对齐（更接近原文，β 0.1）第 50 步选对 91%、长度 6.3 → 9.4 字，第 100 步长度 21.5 字、答完会停 92% → 17%；打分器第 25 步训练对 100%、检验对 90%。
  - LoRA：同样 300 步，全参数原作品损失 0.13 → 1.36（答完会停 92%），LoRA 秩 4 学习率 0.01 → 2.39（67%），学习率 0.002 → 0.66（0%）；学到答完会停约 92%，全参数约 150 步（损失 0.91），LoRA 0.01 约 900 步（约 2.9）、0.005 约 700 步（2.18）。第四课据此改为“忘得少是因为学得少”，界面说明同步修改。
