-- 绘本转动画服务（2026-12-28）：订单、制作任务。先在 v2 测试库运行，测通后再在生产库 nal-ai-project 运行。
-- 用户只能读自己的订单；一切写操作走后端 / 制作端的 service role。

create table if not exists public.anim_orders (
  id              uuid primary key default gen_random_uuid(),
  order_no        text unique not null,                 -- 如 an2612281530xq，也是制作端的书名
  user_id         uuid not null references auth.users(id) on delete cascade,
  user_email      text,
  title           text not null,
  pages           int  not null check (pages between 1 and 30),
  mode            int  not null check (mode in (1, 2)),
  engine          text not null check (engine in ('foreign', 'domestic')),
  langs           text[] not null default '{zh}',       -- 第一种语言含在起步价里
  voice           jsonb not null default '{}'::jsonb,   -- 旁白音色、配乐等设置
  quote           jsonb not null default '{}'::jsonb,   -- 报价明细（起步价、每页、语言）
  estimate_cny    int  not null,                        -- 预估价（下单时充值的金额）
  actual_cny      int,                                  -- 实际价格（成片后结算）
  paid_cny        int  not null default 0,              -- 已付合计（预估 + 补差）
  status          text not null default 'pending_payment',
  -- pending_payment 待充值 → queued 排队中 → preparing 出分镜、改图与旁白 → awaiting_confirm 待用户确认
  -- → revising 修改中（至多一轮）→ producing 制作中 → awaiting_balance 待补差价 → delivered 已完成 → expired 已过期
  -- 另有 failed 制作失败（等管理员）、cancelled 已取消、refunded 已退款
  review_round    int  not null default 0,              -- 已用掉的修改轮数（0 或 1）
  confirm_deadline timestamptz,                         -- 用户审核时限（发出审核页后 24 小时）
  progress        jsonb not null default '{}'::jsonb,   -- {stage, note, at}：订单页显示
  review          jsonb,                                -- 用户审核页数据（镜头、图片和录音在私有桶里的键）
  outputs         jsonb,                                -- {preview: {zh: key}, final: {zh: key}}
  engine_note     jsonb,                                -- 按画风推荐的引擎与理由
  cost_cny        numeric,                              -- 实际成本（cost_ledger）
  error           text,
  stripe_session  text,
  balance_session text,
  created_at      timestamptz not null default now(),
  paid_at         timestamptz,
  confirmed_at    timestamptz,
  delivered_at    timestamptz,
  expires_at      timestamptz                           -- 交付后 6 个月
);
create index if not exists anim_orders_user on public.anim_orders(user_id, created_at desc);
create index if not exists anim_orders_status on public.anim_orders(status);

create table if not exists public.anim_jobs (
  id          bigint generated always as identity primary key,
  order_id    uuid not null references public.anim_orders(id) on delete cascade,
  kind        text not null check (kind in ('prepare', 'revise', 'produce')),
  payload     jsonb not null default '{}'::jsonb,       -- revise：用户修改意见
  status      text not null default 'queued' check (status in ('queued', 'running', 'done', 'failed')),
  attempts    int  not null default 0,
  locked_by   text,
  locked_at   timestamptz,
  error       text,
  created_at  timestamptz not null default now(),
  finished_at timestamptz
);
create index if not exists anim_jobs_queue on public.anim_jobs(status, created_at);

-- 全站开关：暂停接单（余额不足、模型故障时）
create table if not exists public.anim_settings (
  id          int primary key default 1 check (id = 1),
  accepting   boolean not null default true,
  note        text,
  prices      jsonb not null default '{
    "1": {"foreign": {"base": 29, "page": 6},  "domestic": {"base": 29, "page": 7},  "lang": 15},
    "2": {"foreign": {"base": 39, "page": 15}, "domestic": {"base": 39, "page": 14}, "lang": 19}
  }'::jsonb,
  updated_at  timestamptz not null default now()
);
insert into public.anim_settings (id) values (1) on conflict (id) do nothing;

alter table public.anim_orders   enable row level security;
alter table public.anim_jobs     enable row level security;
alter table public.anim_settings enable row level security;

drop policy if exists anim_orders_own_read on public.anim_orders;
create policy anim_orders_own_read on public.anim_orders for select to authenticated using (auth.uid() = user_id);
drop policy if exists anim_settings_read on public.anim_settings;
create policy anim_settings_read on public.anim_settings for select to anon, authenticated using (true);
-- anim_jobs 不给前端任何权限

-- 制作端领任务：一次锁一条；running 超过 3 小时视为进程中断，可被重新领取（一本书最长约 2 小时）
create or replace function public.anim_claim_job(worker text)
returns setof public.anim_jobs
language plpgsql security definer set search_path = public as $$
declare j public.anim_jobs;
begin
  select * into j from public.anim_jobs
   where status = 'queued' or (status = 'running' and locked_at < now() - interval '3 hours')
   order by created_at
   for update skip locked
   limit 1;
  if not found then return; end if;
  update public.anim_jobs set status = 'running', locked_by = worker, locked_at = now(), attempts = attempts + 1
   where id = j.id returning * into j;
  return next j;
end $$;
revoke all on function public.anim_claim_job(text) from public, anon, authenticated;
grant execute on function public.anim_claim_job(text) to service_role;
