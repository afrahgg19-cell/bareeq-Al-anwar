-- شغّل هذا الملف مرة وحدة: Supabase -> SQL Editor -> New query -> الصق -> Run

create table if not exists agents (
  number text primary key,
  name   text not null,
  rep    text default ''
);

create table if not exists receipts (
  no         bigint generated always as identity primary key,   -- رقم الوصل: 1، 2، 3 ... تلقائي
  date       date not null,
  time       text,
  due        date,
  name       text,
  number     text,
  rep        text,
  items      jsonb not null default '[]'::jsonb,
  prev_debt  numeric default 0,
  discount   numeric default 0,
  paid       numeric default 0,
  total      numeric default 0,
  cancelled  boolean default false,
  line_tax   numeric default 0,
  created_at timestamptz default now()
);
alter table receipts add column if not exists line_tax numeric default 0;
create index if not exists receipts_date_idx on receipts(date);

create table if not exists stock_movements (
  id         bigint generated always as identity primary key,
  date       date not null,
  item       text not null,
  kind       text not null check (kind in ('in', 'ret')),       -- in = استلام ، ret = مسترجع
  qty        numeric not null check (qty > 0),
  note       text default '',
  created_at timestamptz default now()
);
create index if not exists stock_movements_date_idx on stock_movements(date);

create table if not exists settings (
  key   text primary key,
  value jsonb not null
);

-- حماية: الجداول مقفولة عن الإنترنت، التطبيق يدخل بمفتاح service_role من الـ Secrets بس
alter table agents          enable row level security;
alter table receipts        enable row level security;
alter table stock_movements enable row level security;
alter table settings        enable row level security;

-- حركات الحسابات: دفعة مستلمة (pay) / خصم (disc) / رصيد سابق (open)
create table if not exists account_entries (
  id         bigint generated always as identity primary key,
  date       date not null,
  name       text not null,
  number     text not null default '',
  kind       text not null check (kind in ('open', 'pay', 'disc')),
  amount     numeric not null check (amount > 0),
  reason     text default '',
  created_at timestamptz default now()
);
alter table account_entries enable row level security;
