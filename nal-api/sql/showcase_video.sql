-- showcase_video.sql —— 陈伯吹新儿童文学绘本插画大赛厅：绘本动画（模式二，1080p）
-- 在 Supabase SQL Editor 运行一次（v2 测试库与生产库各运行一次）。
--
-- videos 结构（每种语言一项，缺项表示没有该语言版本）：
--   { "zh": { "src": "showcase-video/<作品ID>/zh-<时间戳>.mp4",
--             "poster": "showcase-video/<作品ID>/zh-<时间戳>-poster.jpg",
--             "duration": 312.4, "width": 1920, "height": 1080, "cn": true },
--     "en": { ... } }
--   cn = 国内副本（阿里云 OSS 香港）是否已上传；为 false 时国内访客也从 R2 播放。
-- video_published：动画单独发布，与作品本身的 is_published 分开。

alter table public.showcase_works
  add column if not exists videos jsonb not null default '{}'::jsonb,
  add column if not exists video_published boolean not null default false;

-- 现有 RLS（访客只能读 is_published = true 的作品、只有管理员可写）同样覆盖新列，无需另加策略。
