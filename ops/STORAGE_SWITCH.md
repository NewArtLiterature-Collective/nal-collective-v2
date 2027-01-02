# nal-ai.org 文件统一到阿里云 OSS 香港（切换步骤）

2027-01-02 定：nal-ai.org 的文件不再 R2 和 OSS 各存一份，改为只存在阿里云 OSS 香港，国内外访客都从 OSS 读取。
代码里用一个开关控制，默认仍是 R2，切换和回退都只改环境变量：

| `STORAGE_PRIMARY` | 读写 | 访客从哪里读 |
|---|---|---|
| `r2`（默认，不填同此） | R2 为主；展厅图片、绘本动画、订单成片另存 OSS 副本 | 国内 OSS，海外 R2 |
| `oss` | 只写 OSS（公开桶 `OSS_HK_BUCKET`、私有桶 `OSS_HK_PRIVATE_BUCKET`，对象名与 R2 相同）；删除时 R2 上的旧副本一起删 | 国内外都是 OSS；OSS 里还没有的旧文件自动改从 R2 读 |

用到开关的有两处：Render 上的 **nal-api**，和 anim-worker 服务器的 **`/srv/anim/.env`**（动画制作端）。两处必须同时切换。

## 切换前要准备好

1. nal-api 所在环境已配置齐阿里云：`OSS_HK_ACCESS_KEY_ID`、`OSS_HK_ACCESS_KEY_SECRET`、`OSS_HK_ENDPOINT`、
   `OSS_HK_BUCKET`（公共读）、`OSS_HK_PUBLIC_BASE_URL`、`OSS_HK_PRIVATE_BUCKET`（私有）。缺一个，开关就不生效，仍用 R2
   （后台"🩺 存储状态 → 存储方式"会提示）。
2. 公开桶的跨域设置允许本站 `PUT`（绘本动画由管理员浏览器直传）。现在的 lab-assets 已按此设置过。
3. anim-worker 的 `/srv/anim/.env` 里有 `OSS_HK_PRIVATE_BUCKET`，并且与 nal-api 正式站是同一个私有桶。

## 切换（只切正式站 www.nal-ai.org）

2027-01-02 定：只迁正式站，v2 测试站不动，继续用 R2（不设 `STORAGE_PRIMARY` 即可）。
v2 也配了阿里云桶，所以"📦 复制到阿里云"只在已切到 `STORAGE_PRIMARY=oss` 的环境出现、也只在那里执行，v2 上看不到这个按钮。

顺序是**先切开关，再复制**：切换后 OSS 里还没有的旧文件会自动改从 R2 读，访客感觉不到；复制完成后就全部从 OSS 读。

1. **部署代码**：main 合并到 production 后，什么都不会变（开关默认 `r2`）。
2. **同时切换两处开关**：挑没有动画订单在制作的时候，
   - Render → nal-api 正式站 → Environment 加 `STORAGE_PRIMARY=oss`，保存后等它重新部署；
   - anim-worker 上 `/srv/anim/.env` 加一行 `STORAGE_PRIMARY=oss`，然后
     `cd /srv/anim/repo/anim-worker && docker compose up -d daemon`（让制作端重新读取）。
3. **复制旧文件**：正式站后台"🩺 存储状态"会出现 **📦 复制到阿里云**。点它，页面开着直到显示"复制完成"。
   它分批把 R2 公开桶、私有桶的全部文件复制到 OSS，已有的跳过，不删 R2 上的任何东西。
4. **确认**：点"开始检查"，第一行应显示"阿里云 OSS 香港（STORAGE_PRIMARY=oss）"，"R2 里尚未复制到阿里云的文件"应为 0。
5. **检查**：
   - 国内、海外各打开一次展厅（插画大赛厅、创作大赛厅封面、绘本动画），图片地址应是 OSS 的；
   - 后台竞赛厅缩略图、动画订单的样片能打开；
   - 上传一个测试作品的图片和动画，再删掉。
   发现问题就立刻把两处开关改回 `r2`（见下面"回退"）。切换后到回退之间新传的文件只在 OSS，数量很少，可以手动补回。
6. **chenbcfoundation.org**：官网引用了 nal-ai.org 展厅的图片。它的 `site.js` 里海外用的图片地址还是 `media.nal-ai.org`（R2），
   要改成与国内相同的 OSS 地址，否则切换后新上展的图片海外看不到。

## 之后

- R2 保留两个月作回退，期间不写入新文件。两个月后确认"R2 里尚未复制"一直是 0、没有回退读取，再在 Cloudflare 删除 R2 的两个桶，
  并从 Render 和 `/srv/anim/.env` 去掉 `R2_*`。
- **回退**：把两处的 `STORAGE_PRIMARY` 改回 `r2` 即可恢复旧方式。但切换期间新上传的文件只在 OSS，回退前要先把它们复制回 R2，
  所以回退只适合切换后很快发现问题的情况。
- 费用：R2 出网免费，OSS 出网按 GB 计费。现在每月只有几百 MB 到几 GB，一个月不到 1 美元；绘本动画访问量上来后，
  每月看一眼 OSS 账单，必要时给公开桶加阿里云 CDN（海外节点不需要备案）。
- 不用 Cloudflare 代理 OSS：Cloudflare 免费版条款不允许不配合它的付费服务就用 CDN 分发视频和大量图片。
