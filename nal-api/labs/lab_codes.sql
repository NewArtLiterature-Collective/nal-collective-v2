-- AI 实验室 · 大客户批量购买（消费码）—— 2026-12-11
-- 在 Supabase → SQL Editor 里运行一次（正式库和测试库各一次）。
-- 两张表只由后端（service_role）读写；开启 RLS 且不建任何策略，浏览器无法直接读写。

create table if not exists public.lab_code_orders (
  id              uuid primary key default gen_random_uuid(),
  buyer_id        uuid not null,
  buyer_email     text,
  tier            text not null check (tier in ('basic', 'full')),   -- basic = 前两门；full = 三门
  quantity        int  not null check (quantity between 1 and 1000),
  unit_cny        int  not null,                                       -- 单价（元）
  amount_cny      int  not null,                                       -- 总价（元）
  status          text not null default 'pending'
                  check (status in ('pending', 'paid', 'refunded', 'partially_refunded')),
  stripe_session  text,
  payment_intent  text,
  refunded_cny    int  not null default 0,
  created_at      timestamptz not null default now(),
  paid_at         timestamptz
);
create index if not exists lab_code_orders_buyer on public.lab_code_orders (buyer_id, created_at desc);
create index if not exists lab_code_orders_pi on public.lab_code_orders (payment_intent);

create table if not exists public.lab_codes (
  code            text primary key,                                    -- 形如 NAL-XXXX-XXXX-XXXX
  order_id        uuid not null references public.lab_code_orders (id),
  tier            text not null check (tier in ('basic', 'full')),
  status          text not null default 'unused' check (status in ('unused', 'redeemed', 'void')),
  expires_at      timestamptz not null,                                -- 付款后 6 个月内须兑换
  redeemed_by     uuid,
  redeemed_email  text,
  redeemed_at     timestamptz,
  created_at      timestamptz not null default now()
);
create index if not exists lab_codes_order on public.lab_codes (order_id);

alter table public.lab_code_orders enable row level security;
alter table public.lab_codes enable row level security;
