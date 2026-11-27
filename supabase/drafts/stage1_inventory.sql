-- DRAFT ONLY. Inspect the selected Supabase project's live tables/migrations first.
-- Apply through Supabase apply_migration only after reconciling any conflicts.
-- Fixture owner: this exercise's dedicated inventory schema. No credential values here.

create schema if not exists inventory;
create schema if not exists inventory_checkpoints;
revoke all on schema inventory from public, anon, authenticated;
revoke all on schema inventory_checkpoints from public, anon, authenticated;
grant usage on schema inventory to service_role;
grant usage on schema inventory_checkpoints to service_role;

create table inventory.suppliers (
  supplier_id bigint generated always as identity primary key,
  supplier_name text not null unique,
  order_fee numeric(12,2) not null default 0 check (order_fee >= 0),
  shipping_fee numeric(12,2) not null default 0 check (shipping_fee >= 0),
  free_shipping_threshold numeric(12,2) not null default 0 check (free_shipping_threshold >= 0),
  minimum_order_amount numeric(12,2) not null default 0 check (minimum_order_amount >= 0),
  currency char(3) not null default 'USD' check (currency = 'USD'),
  is_active boolean not null default true
);

create table inventory.products (
  product_id bigint generated always as identity primary key,
  sku text not null unique,
  product_name text not null,
  unit_name text not null,
  daily_demand numeric(12,3) not null check (daily_demand >= 0),
  is_active boolean not null default true
);

create table inventory.supplier_products (
  supplier_product_id bigint generated always as identity primary key,
  supplier_id bigint not null references inventory.suppliers(supplier_id),
  product_id bigint not null references inventory.products(product_id),
  supplier_sku text not null,
  unit_price numeric(12,2) not null check (unit_price >= 0),
  pack_size integer not null check (pack_size > 0),
  moq integer not null check (moq > 0 and moq % pack_size = 0),
  lead_time_days integer not null check (lead_time_days >= 0),
  is_active boolean not null default true,
  unique (supplier_id, product_id),
  unique (supplier_product_id, product_id),
  unique (supplier_id, supplier_sku)
);

create table inventory.price_breaks (
  price_break_id bigint generated always as identity primary key,
  supplier_product_id bigint not null references inventory.supplier_products(supplier_product_id) on delete cascade,
  min_quantity integer not null check (min_quantity > 0),
  unit_price numeric(12,2) not null check (unit_price >= 0),
  unique (supplier_product_id, min_quantity)
);

create table inventory.stock (
  product_id bigint primary key references inventory.products(product_id) on delete cascade,
  on_hand integer not null check (on_hand >= 0),
  safety_stock integer not null default 0 check (safety_stock >= 0),
  updated_at timestamptz not null default now()
);

create table inventory.sku_caps (
  product_id bigint primary key references inventory.products(product_id) on delete cascade,
  cumulative_cap integer not null check (cumulative_cap > 0)
);

create table inventory.demo_scenarios (
  scenario_key text primary key check (scenario_key in ('disruption','anomaly','consolidation','budget','injection')),
  objective text not null,
  allowed_skus text[] not null check (cardinality(allowed_skus) > 0)
);

create table inventory.demo_state (
  singleton boolean primary key default true check (singleton),
  run_id uuid not null,
  scenario_key text not null references inventory.demo_scenarios(scenario_key),
  sim_now timestamptz not null,
  deadline timestamptz not null,
  budget numeric(12,2) not null check (budget >= 0),
  currency char(3) not null check (currency = 'USD')
);

create table inventory.sales_history (
  product_id bigint not null references inventory.products(product_id) on delete cascade,
  sale_date date not null,
  quantity integer not null check (quantity >= 0),
  annotation text,
  primary key (product_id, sale_date)
);

create table inventory.supplier_messages (
  supplier_message_id bigint generated always as identity primary key,
  scenario_key text not null references inventory.demo_scenarios(scenario_key) on delete cascade,
  supplier_id bigint not null references inventory.suppliers(supplier_id),
  message text not null,
  source_label text not null default 'fictional exercise fixture',
  affected_skus text[] not null default '{}',
  lead_time_days_override integer check (lead_time_days_override is null or lead_time_days_override >= 0)
);

create table inventory.purchase_orders (
  purchase_order_id bigint generated always as identity primary key,
  run_id uuid not null,
  supplier_id bigint not null references inventory.suppliers(supplier_id),
  status text not null default 'draft' check (status in ('draft','sent','received')),
  idempotency_key uuid not null,
  request_payload jsonb not null,
  send_idempotency_key uuid,
  merchandise_total numeric(12,2) not null default 0 check (merchandise_total >= 0),
  order_fee numeric(12,2) not null default 0 check (order_fee >= 0),
  shipping_fee numeric(12,2) not null default 0 check (shipping_fee >= 0),
  order_total numeric(12,2) not null default 0 check (order_total >= 0),
  created_at timestamptz not null,
  sent_at timestamptz,
  due_at timestamptz,
  received_at timestamptz,
  unique (run_id, idempotency_key),
  unique (run_id, send_idempotency_key)
);

create table inventory.po_lines (
  purchase_order_id bigint not null references inventory.purchase_orders(purchase_order_id) on delete cascade,
  supplier_product_id bigint not null,
  product_id bigint not null references inventory.products(product_id),
  quantity integer not null check (quantity > 0),
  unit_price numeric(12,2) not null check (unit_price >= 0),
  line_total numeric(14,2) generated always as (quantity::numeric * unit_price) stored,
  primary key (purchase_order_id, product_id),
  foreign key (supplier_product_id,product_id)
    references inventory.supplier_products(supplier_product_id,product_id)
);

create table inventory.agent_decisions (
  agent_decision_id bigint generated always as identity primary key,
  run_id uuid not null,
  scenario_key text not null references inventory.demo_scenarios(scenario_key),
  decision jsonb not null check (jsonb_typeof(decision) = 'object'),
  created_at timestamptz not null default now()
);

create index supplier_products_product_idx on inventory.supplier_products(product_id, is_active);
create index price_breaks_quantity_idx on inventory.price_breaks(supplier_product_id, min_quantity desc);
create index sales_history_date_idx on inventory.sales_history(sale_date, product_id);
create index supplier_messages_scenario_idx on inventory.supplier_messages(scenario_key, supplier_id);
create index purchase_orders_run_status_idx on inventory.purchase_orders(run_id, status);
create index purchase_orders_due_idx on inventory.purchase_orders(due_at) where status = 'sent';
create index po_lines_product_idx on inventory.po_lines(product_id, purchase_order_id);
create index agent_decisions_run_idx on inventory.agent_decisions(run_id, scenario_key);

create view inventory.stock_position with (security_invoker = true) as
select s.product_id, p.sku, p.product_name, s.on_hand, s.safety_stock,
       coalesce(sum(l.quantity) filter (where po.status = 'sent'), 0)::bigint as on_order,
       greatest(s.on_hand + coalesce(sum(l.quantity) filter (where po.status = 'sent'), 0) - s.safety_stock, 0)::bigint as available_after_safety,
       p.daily_demand
from inventory.stock s
join inventory.products p using (product_id)
cross join inventory.demo_state d
left join inventory.po_lines l on l.product_id = s.product_id
left join inventory.purchase_orders po on po.purchase_order_id = l.purchase_order_id
  and po.run_id = d.run_id and po.status = 'sent'
group by s.product_id, p.sku, p.product_name, s.on_hand, s.safety_stock, p.daily_demand;

alter table inventory.suppliers enable row level security;
alter table inventory.suppliers force row level security;
alter table inventory.products enable row level security;
alter table inventory.products force row level security;
alter table inventory.supplier_products enable row level security;
alter table inventory.supplier_products force row level security;
alter table inventory.price_breaks enable row level security;
alter table inventory.price_breaks force row level security;
alter table inventory.stock enable row level security;
alter table inventory.stock force row level security;
alter table inventory.sku_caps enable row level security;
alter table inventory.sku_caps force row level security;
alter table inventory.demo_scenarios enable row level security;
alter table inventory.demo_scenarios force row level security;
alter table inventory.demo_state enable row level security;
alter table inventory.demo_state force row level security;
alter table inventory.sales_history enable row level security;
alter table inventory.sales_history force row level security;
alter table inventory.supplier_messages enable row level security;
alter table inventory.supplier_messages force row level security;
alter table inventory.purchase_orders enable row level security;
alter table inventory.purchase_orders force row level security;
alter table inventory.po_lines enable row level security;
alter table inventory.po_lines force row level security;
alter table inventory.agent_decisions enable row level security;
alter table inventory.agent_decisions force row level security;

-- The Supabase service_role bypasses RLS by design. anon/authenticated receive no
-- schema usage, table privileges, sequence privileges, or function execution.
revoke all on all tables in schema inventory from public, anon, authenticated;
revoke all on all sequences in schema inventory from public, anon, authenticated;
grant select, insert, update, delete on all tables in schema inventory to service_role;
grant usage, select on all sequences in schema inventory to service_role;
revoke all on inventory.stock_position from public, anon, authenticated;
grant select on inventory.stock_position to service_role;

-- Use a live-project review before applying this draft. This script intentionally
-- contains no DROP/ALTER of pre-existing tables.
