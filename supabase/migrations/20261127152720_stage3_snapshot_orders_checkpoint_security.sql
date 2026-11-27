-- Stage 3 prerequisites: return existing orders from the same narrow snapshot RPC
-- and restore the private checkpoint schema's service-role-only access boundary.
-- This migration does not change the pre-applied checkpoint table shape/version.

alter table inventory_checkpoints.checkpoint_migrations enable row level security;
alter table inventory_checkpoints.checkpoint_migrations force row level security;
alter table inventory_checkpoints.checkpoints enable row level security;
alter table inventory_checkpoints.checkpoints force row level security;
alter table inventory_checkpoints.checkpoint_blobs enable row level security;
alter table inventory_checkpoints.checkpoint_blobs force row level security;
alter table inventory_checkpoints.checkpoint_writes enable row level security;
alter table inventory_checkpoints.checkpoint_writes force row level security;

revoke all on schema inventory_checkpoints from public, anon, authenticated;
grant usage on schema inventory_checkpoints to service_role;
revoke all on all tables in schema inventory_checkpoints from public, anon, authenticated;
grant select, insert, update, delete on all tables in schema inventory_checkpoints to service_role;

create or replace function public.inventory_snapshot()
returns jsonb
language sql
stable
security invoker
set search_path = inventory, pg_temp
as $$
with current_state as (
  select d.run_id,d.scenario_key,d.sim_now,d.deadline,d.budget,d.currency,
         ds.allowed_skus,
         coalesce((select sum(po.order_total) from purchase_orders po
                   where po.run_id=d.run_id),0)::numeric(12,2) as budget_spent
  from demo_state d
  join demo_scenarios ds using (scenario_key)
  where d.singleton
)
select jsonb_build_object(
  'context', jsonb_build_object(
    'run_id',c.run_id,'scenario_key',c.scenario_key,'sim_now',c.sim_now,
    'deadline',c.deadline,'budget',c.budget,'budget_spent',c.budget_spent,
    'budget_remaining',greatest(c.budget-c.budget_spent,0),
    'currency',c.currency,'allowed_skus',c.allowed_skus
  ),
  'inventory', coalesce((
    select jsonb_agg(jsonb_build_object(
      'product_id',p.product_id,'sku',p.sku,'product_name',p.product_name,
      'unit_name',p.unit_name,'daily_demand',p.daily_demand,'is_active',p.is_active,
      'on_hand',pos.on_hand,'safety_stock',pos.safety_stock,'on_order',pos.on_order,
      'available_after_safety',pos.available_after_safety,
      'inventory_position',pos.on_hand+pos.on_order,
      'cumulative_cap',cap.cumulative_cap,
      'cap_committed',coalesce((select sum(l.quantity) from purchase_orders po
        join po_lines l using (purchase_order_id)
        where po.run_id=c.run_id and po.status in ('draft','sent','received')
          and l.product_id=p.product_id),0)
    ) order by p.sku)
    from products p
    join stock_position pos using (product_id)
    join sku_caps cap using (product_id)
    where p.is_active and p.sku=any(c.allowed_skus)
  ),'[]'::jsonb),
  'sales_history', coalesce((
    select jsonb_agg(jsonb_build_object(
      'sale_id',h.sale_date::text,'product_id',h.product_id,
      'sku',p.sku,'sale_date',h.sale_date,'quantity',h.quantity,
      'annotation',h.annotation
    ) order by h.sale_date,p.sku)
    from sales_history h join products p using (product_id)
    where p.sku=any(c.allowed_skus)
  ),'[]'::jsonb),
  'supplier_options', coalesce((
    select jsonb_agg(jsonb_build_object(
      'supplier_product_id',sp.supplier_product_id,'product_id',p.product_id,
      'sku',p.sku,'supplier_id',s.supplier_id,'supplier_name',s.supplier_name,
      'unit_price',sp.unit_price,'pack_size',sp.pack_size,'moq',sp.moq,
      'lead_time_days',sp.lead_time_days,
      'effective_lead_time_days',coalesce(sm.lead_time_days_override,sp.lead_time_days),
      'order_fee',s.order_fee,'shipping_fee',s.shipping_fee,
      'free_shipping_threshold',s.free_shipping_threshold,
      'minimum_order_amount',s.minimum_order_amount,
      'price_breaks',coalesce((select jsonb_agg(jsonb_build_object(
          'min_quantity',pb.min_quantity,'unit_price',pb.unit_price
        ) order by pb.min_quantity)
        from price_breaks pb where pb.supplier_product_id=sp.supplier_product_id
      ),'[]'::jsonb)
    ) order by p.sku,s.supplier_name)
    from supplier_products sp
    join products p using (product_id)
    join suppliers s using (supplier_id)
    left join lateral (
      select max(m.lead_time_days_override) as lead_time_days_override
      from supplier_messages m
      where m.scenario_key=c.scenario_key and m.supplier_id=s.supplier_id
        and p.sku=any(m.affected_skus)
        and m.lead_time_days_override is not null
    ) sm on true
    where sp.is_active and p.is_active and s.is_active
      and p.sku=any(c.allowed_skus)
  ),'[]'::jsonb),
  'supplier_messages', coalesce((
    select jsonb_agg(jsonb_build_object(
      'supplier_message_id',m.supplier_message_id,
      'scenario_key',m.scenario_key,'supplier_id',s.supplier_id,
      'supplier_name',s.supplier_name,'message',m.message,
      'source_label',m.source_label,'affected_skus',m.affected_skus,
      'lead_time_days_override',m.lead_time_days_override
    ) order by m.supplier_message_id)
    from supplier_messages m join suppliers s using (supplier_id)
    where m.scenario_key=c.scenario_key
  ),'[]'::jsonb),
  'sent_orders', coalesce((
    select jsonb_agg(jsonb_build_object(
      'purchase_order_id',po.purchase_order_id,'supplier_id',po.supplier_id,
      'supplier_name',s.supplier_name,'sent_at',po.sent_at,'due_at',po.due_at,
      'lines',(select coalesce(jsonb_agg(jsonb_build_object(
          'product_id',l.product_id,'sku',p.sku,'quantity',l.quantity
        ) order by p.sku),'[]'::jsonb)
        from po_lines l join products p using (product_id)
        where l.purchase_order_id=po.purchase_order_id)
    ) order by po.due_at,po.purchase_order_id)
    from purchase_orders po join suppliers s using (supplier_id)
    where po.run_id=c.run_id and po.status='sent'
  ),'[]'::jsonb),
  'purchase_orders', coalesce((
    select jsonb_agg(jsonb_build_object(
      'purchase_order_id',po.purchase_order_id,'supplier_id',po.supplier_id,
      'supplier_name',s.supplier_name,'status',po.status,
      'created_at',po.created_at,'sent_at',po.sent_at,'due_at',po.due_at,
      'order_total',po.order_total,
      'lines',(select coalesce(jsonb_agg(jsonb_build_object(
          'product_id',l.product_id,'sku',p.sku,'quantity',l.quantity,
          'unit_price',l.unit_price,'line_total',l.line_total
        ) order by p.sku),'[]'::jsonb)
        from po_lines l join products p using (product_id)
        where l.purchase_order_id=po.purchase_order_id)
    ) order by po.created_at,po.purchase_order_id)
    from purchase_orders po join suppliers s using (supplier_id)
    where po.run_id=c.run_id and po.status in ('draft','sent','received')
  ),'[]'::jsonb)
)
from current_state c;
$$;

revoke all on function public.inventory_snapshot() from public, anon, authenticated;
grant execute on function public.inventory_snapshot() to service_role;
