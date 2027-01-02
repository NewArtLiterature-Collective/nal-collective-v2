# nal-ai.org 文件统一到阿里云 OSS 香港（切换步骤）

2027-01-02 定：nal-ai.org 的文件不再 R2 和 OSS 各存一份，改为只存在阿里云 OSS 香港，国内外访客都从 OSS 读取。
代码里用一个开关控制，默认仍是 R2，切换和回退都只改环境变量：

| `STORAGE_PRIMARY` | 读写 | 访客从哪里读 |
|---|---|---|
| `r2`（默认，不填同此） | R2 为主；展厅图片、绘本动画、订单成片另存 OSS 副本 | 国内 OSS，海外 R2 |
| `oss` | 只写 OSS（公开桶 `OSS_HK_BUCKET`、私有桶 `OSS_HK_PRIVATE_BUCKET`，对象名与 R2 相同）；删除时 R2 上的旧副本一起删 | 国内外都是 OSS；OSS 里还没有的旧文件自动改从 R2 读 |

用到开关的有两处：Render 上的 **nal-api**，和 anim-worker 服务器的 **`/srv/anim/.env`**（动画制作端）。两处必须同时切换。
数据库备份（`ops/db-backup`）跟着 anim-worker 的 `OSS_HK_PRIVATE_BUCKET` 走；后台"存储状态"读正式站 nal-api 的同名变量，两边一致即可。

## 切换前要准备好：正式站专用的一对新桶

v2 和正式站原来共用 lab-assets（公开）和 nal-contest-cn（私有）。2027-01-02 定：正式站改用**自己的一对新桶**，
旧的两个桶留给 v2 测试站和 AI 实验室课程。正式站的全部文件本来就都在 R2，复制时从 R2 整体复制进新桶，旧桶里的国内副本不用管。

在阿里云 OSS 控制台（你的国际站账号，地域 **中国香港**）新建两个桶：

| 用途 | 建议名称 | 读写权限 | 其他 |
|---|---|---|---|
| 公开文件（展厅图片、绘本动画） | `nal-www-public` | 公共读 | 关闭该桶的"阻止公共访问"；跨域设置见下 |
| 私有文件（参赛配图、评审图片、动画订单、数据库备份） | `nal-www-private` | 私有 | — |

- 存储类型选"标准"，冗余选"同城冗余（ZRS）"，与现有的桶一致。名字全网唯一，被占用就加后缀。
- 两个桶都建议开启**版本控制**，再加一条生命周期规则：历史版本 30 天后删除。误删的文件 30 天内能找回。
- 公开桶的**跨域设置（CORS）**：来源 `https://www.nal-ai.org`、`https://nal-ai.org`；方法 GET、PUT、HEAD；
  允许的请求头 `*`；暴露的响应头 `ETag`；缓存时间 3600。绘本动画由管理员浏览器直传，少了 PUT 会上传失败。
- 现有的 AccessKey（`OSS_HK_ACCESS_KEY_ID`）如果是只授权了指定桶的 RAM 用户，要把两个新桶加进它的权限；
  如果是 OSS 全部权限则不用改。

## 切换（只切正式站 www.nal-ai.org）

`OSS_HK_BUCKET` 在代码里只用于展厅图片、绘本动画（切换前是国内副本，切换后是主存储），改指向新桶不影响别的功能：

- **AI 实验室**的识别资源不读 `OSS_HK_BUCKET`，读的是 `LAB_ASSET_BASE_CN`、`LAB_ASSET_BASE_GLOBAL`，照旧指向 lab-assets，不用改。
  注意：`LAB_ASSET_BASE_GLOBAL` 没设时默认用 R2 公开桶下的 `lab-assets/`。将来删除 R2 之前，要把它设成与 `LAB_ASSET_BASE_CN` 相同。
- lab-assets 里原来的 `showcase/` 国内副本切换后 nal-ai.org 不再使用；chenbcfoundation.org 改好图片地址（第 6 步）之前，它的国内访客还在用，先不要删。

切换时要同时改的环境变量：

| 位置 | 变量 |
|---|---|
| Render → nal-api 正式站 | `OSS_HK_BUCKET=nal-www-public`、`OSS_HK_PUBLIC_BASE_URL=https://nal-www-public.oss-cn-hongkong.aliyuncs.com`、`OSS_HK_PRIVATE_BUCKET=nal-www-private`、`STORAGE_PRIMARY=oss` |
| anim-worker `/srv/anim/.env` | `OSS_HK_PRIVATE_BUCKET=nal-www-private`、`STORAGE_PRIMARY=oss`（数据库备份也随之存进新私有桶） |

## 切换（只切正式站 www.nal-ai.org）

2027-01-02 定：只迁正式站，v2 测试站不动，继续用 R2（不设 `STORAGE_PRIMARY` 即可）。
v2 也配了阿里云桶，所以"📦 复制到阿里云"只在已切到 `STORAGE_PRIMARY=oss` 的环境出现、也只在那里执行，v2 上看不到这个按钮。

顺序是**先切开关，再复制**：切换后 OSS 里还没有的旧文件会自动改从 R2 读，访客感觉不到；复制完成后就全部从 OSS 读。

1. **部署代码**：main 合并到 production 后，什么都不会变（开关默认 `r2`）。
2. **同时改两处环境变量**（见上表）：挑没有动画订单在制作的时候，
   - Render → nal-api 正式站 → Environment 改好四个变量，保存后等它重新部署；
   - anim-worker 上改 `/srv/anim/.env` 的两个变量，然后
     `cd /srv/anim/repo/anim-worker && docker compose up -d daemon`（让制作端重新读取）。
3. **复制旧文件**：正式站后台"🩺 存储状态"会出现 **📦 复制到阿里云**。点它就在服务器后台开始复制，页面显示进度；
   关掉页面不会中断，回来再点一次就能看到进度。它把 R2 公开桶、私有桶的全部文件复制到 OSS，已有的跳过，不删 R2 上的任何东西。
   nal-api 重新部署或重启会中断复制，再点一次即可接着做。
4. **确认**：点"开始检查"，第一行应显示"阿里云 OSS 香港（STORAGE_PRIMARY=oss）"，"R2 里尚未复制到阿里云的文件"应为 0。
5. **检查**：
   - 国内、海外各打开一次展厅（插画大赛厅、创作大赛厅封面、绘本动画），图片地址应是 OSS 的；
   - 后台竞赛厅缩略图、动画订单的样片能打开；
   - 上传一个测试作品的图片和动画，再删掉。
   发现问题就立刻把两处开关改回 `r2`（见下面"回退"）。切换后到回退之间新传的文件只在 OSS，数量很少，可以手动补回。
6. **chenbcfoundation.org**：官网引用了 nal-ai.org 展厅的图片。它的 `site.js` 里海外用的图片地址还是 `media.nal-ai.org`（R2），
   国内外都要改成 `https://nal-www-public.oss-cn-hongkong.aliyuncs.com`，否则切换后新上展的图片看不到。

## 之后

- R2 保留两个月作回退，期间不写入新文件。两个月后确认"R2 里尚未复制"一直是 0、没有回退读取，再在 Cloudflare 删除 R2 的两个桶，
  并从 Render 和 `/srv/anim/.env` 去掉 `R2_*`。删除前先确认 Render 上设了 `LAB_ASSET_BASE_GLOBAL`（见上），否则海外的 AI 实验室资源会失效。
- **回退**：把两处的 `STORAGE_PRIMARY` 改回 `r2` 即可恢复旧方式。但切换期间新上传的文件只在 OSS，回退前要先把它们复制回 R2，
  所以回退只适合切换后很快发现问题的情况。
- 费用：R2 出网免费，OSS 出网按 GB 计费。现在每月只有几百 MB 到几 GB，一个月不到 1 美元；绘本动画访问量上来后，
  每月看一眼 OSS 账单，必要时给公开桶加阿里云 CDN（海外节点不需要备案）。
- 不用 Cloudflare 代理 OSS：Cloudflare 免费版条款不允许不配合它的付费服务就用 CDN 分发视频和大量图片。
