# AI 实验室（/lab）

¥50 / 1 个月，仅限注册用户，不包含在 Pro 内，到期后才能再买。开通 3 天内、从未打开过实验室（`lab_first_opened_at` 为空）可退款。

## 文件
- `transformer-lab.html`、`picturebook-lab.html`：两个实验室程序。只由 `GET /api/v1/lab/page/{transformer|picturebook}` 在有效期内下发（no-store），不放在公开目录。
- `courses/text.md`、`courses/picturebook.md`：配套教材，由 `GET /api/v1/lab/course/{text|picturebook}` 下发。插图在 `nal-web/public/lab/`。

## 训练数据
只存在用户浏览器的 IndexedDB 中，库名 `nal-lab-<用户ID>`，不上传服务器。课程到期、退款收回，或用户点击“结束课程”时，前端（`nal-web/src/lab/labApi.js`）会删除它。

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
