-- 绘本动画 第二批（2026-12-30）：邮件通知与到期清理的记录字段。已运行过 anim_orders.sql 的库再运行这一份；可重复运行。
alter table public.anim_orders add column if not exists notified jsonb not null default '{}'::jsonb;
  -- 已发的通知：{"review_r0": 时间, "review_r0_remind": 时间, "review_r1": …, "delivered": …, "balance": …,
  --              "expiry_warn": …, "admin_failed": …, "admin_warn": …}
alter table public.anim_orders add column if not exists purged jsonb not null default '{}'::jsonb;
  -- 已清理的：{"work": 时间（服务器工作目录）, "review": 时间（私有桶里的审核数据）, "all": 时间（到期，全部删除）}
create index if not exists anim_orders_expires on public.anim_orders(expires_at) where expires_at is not null;

-- 模式二国外价目改为每页 15 元（2026-12-30）
update public.anim_settings set prices = jsonb_set(prices, '{2,foreign,page}', '15'), updated_at = now() where id = 1;
