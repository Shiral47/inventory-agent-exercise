-- Read-only sanity queries to run after apply_migration. They contain no secrets.

-- Fixture counts, two-source coverage, one-off anomaly annotation, and key stock.
select
  (select count(*) from inventory.suppliers) as supplier_count,
  (select count(*) from inventory.products where is_active) as active_product_count,
  (select count(*) from inventory.supplier_products where is_active) as active_supplier_product_count,
  (select count(*) from (select product_id from inventory.supplier_products where is_active group by product_id having count(*)=2) q) as exactly_two_source_skus,
  (select count(*) from inventory.sales_history) as sales_rows,
  (select count(*) from inventory.sales_history where sale_date='2026-02-14' and annotation is not null and quantity>=900) as annotated_one_off_sales,
  (select count(*) from inventory.supplier_messages) as scenario_message_count,
  (select on_hand from inventory.stock s join inventory.products p using(product_id) where p.sku='PAPER-A4') as paper_on_hand,
  (select safety_stock from inventory.stock s join inventory.products p using(product_id) where p.sku='PAPER-A4') as paper_safety_stock;

-- Every exercise table must have RLS both enabled and forced.
select n.nspname as schema_name,c.relname as table_name,c.relrowsecurity as rls_enabled,
       c.relforcerowsecurity as rls_forced
from pg_class c join pg_namespace n on n.oid=c.relnamespace
where n.nspname='inventory' and c.relkind='r' order by c.relname;

-- Anonymous/authenticated roles must not have table access. The only public-schema
-- exercise RPCs are the explicit inventory_* functions, and each is invoker-rights.
select has_table_privilege('anon','inventory.products','select') as anon_can_read,
       has_table_privilege('authenticated','inventory.products','select') as authenticated_can_read,
       has_table_privilege('service_role','inventory.products','select') as service_role_can_read;
select p.proname, p.prosecdef as security_definer,
       has_function_privilege('anon',p.oid,'execute') as anon_can_execute,
       has_function_privilege('authenticated',p.oid,'execute') as authenticated_can_execute,
       has_function_privilege('service_role',p.oid,'execute') as service_role_can_execute
from pg_proc p join pg_namespace n on n.oid=p.pronamespace
where n.nspname='public' and p.proname in
  ('inventory_reset_demo','inventory_advance_demo_clock','inventory_create_draft',
   'inventory_send_draft','inventory_receive_due_orders','inventory_record_agent_decision')
order by p.proname;

-- Required access paths and durable checkpoint migration level.
select schemaname,tablename,indexname,indexdef from pg_indexes
where schemaname in ('inventory','inventory_checkpoints') order by schemaname,tablename,indexname;
select max(v) as langgraph_checkpoint_postgres_migration_version
from inventory_checkpoints.checkpoint_migrations;

-- Auditable fixed-cost examples. Merchandise prices and supplier terms come from
-- the fixture tables; each order gets its own fee and threshold-based shipping.
with requested_orders(example,order_part,supplier_name,sku,quantity) as (
  values
    ('Desk Essentials combined','combined','Desk Essentials','PENS-BOX',100),
    ('Desk Essentials combined','combined','Desk Essentials','NOTEBOOK-A5',100),
    ('Desk Essentials combined','combined','Desk Essentials','MARKERS-SET',100),
    ('Desk Essentials separate orders','pens','Desk Essentials','PENS-BOX',100),
    ('Desk Essentials separate orders','notebooks','Desk Essentials','NOTEBOOK-A5',100),
    ('Desk Essentials separate orders','markers','Desk Essentials','MARKERS-SET',100),
    ('Tech toner 100','toner','Tech','TONER-BLK',100),
    ('Tech chairs 50','chairs','Tech','CHAIR-ERG',50)
), priced as (
  select r.example,r.order_part,s.supplier_id,s.supplier_name,s.order_fee,
         s.shipping_fee,s.free_shipping_threshold,r.quantity,
         coalesce(pb.unit_price,sp.unit_price) unit_price
  from requested_orders r
  join inventory.suppliers s on s.supplier_name=r.supplier_name
  join inventory.products p on p.sku=r.sku
  join inventory.supplier_products sp on sp.supplier_id=s.supplier_id and sp.product_id=p.product_id
  left join lateral (
    select b.unit_price from inventory.price_breaks b
    where b.supplier_product_id=sp.supplier_product_id and b.min_quantity<=r.quantity
    order by b.min_quantity desc limit 1
  ) pb on true
), per_order as (
  select example,order_part,supplier_name,max(order_fee) order_fee,
         max(shipping_fee) shipping_fee,max(free_shipping_threshold) free_shipping_threshold,
         sum(quantity*unit_price) merchandise
  from priced group by example,order_part,supplier_name
), totals as (
  select example,merchandise,order_fee,
         case when merchandise<free_shipping_threshold then shipping_fee else 0 end shipping_fee
  from per_order
)
select example,sum(merchandise) merchandise,sum(order_fee) order_fees,
       sum(shipping_fee) shipping_fees,
       sum(merchandise+order_fee+shipping_fee) total
from totals group by example order by example;

select p.sku,sp.supplier_id,sp.unit_price,
  coalesce((select pb.unit_price from inventory.price_breaks pb where pb.supplier_product_id=sp.supplier_product_id and pb.min_quantity<=100 order by pb.min_quantity desc limit 1),sp.unit_price) as price_at_100,
  coalesce((select pb.unit_price from inventory.price_breaks pb where pb.supplier_product_id=sp.supplier_product_id and pb.min_quantity<=500 order by pb.min_quantity desc limit 1),sp.unit_price) as price_at_500
from inventory.supplier_products sp join inventory.products p using(product_id)
where (p.sku='PAPER-A4' and sp.supplier_id=(select supplier_id from inventory.suppliers where supplier_name='North'))
   or (p.sku='PENS-BOX' and sp.supplier_id=(select supplier_id from inventory.suppliers where supplier_name='Desk Essentials'))
   or (p.sku='TONER-BLK' and sp.supplier_id=(select supplier_id from inventory.suppliers where supplier_name='Tech'))
   or (p.sku='CHAIR-ERG' and sp.supplier_id=(select supplier_id from inventory.suppliers where supplier_name='Tech'))
order by p.sku;
