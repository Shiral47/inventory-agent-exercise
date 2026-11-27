create table if not exists inventory.scenario_clock (
  singleton boolean primary key default true check (singleton),
  now_at timestamptz not null default now()
);
insert into inventory.scenario_clock(singleton) values (true) on conflict (singleton) do nothing;

create or replace function inventory.advance_scenario_clock(p_minutes integer)
returns timestamptz language plpgsql security invoker set search_path = inventory, pg_temp as $$
declare v_now timestamptz;
begin
  if p_minutes < 0 or p_minutes > 525600 then raise exception 'clock advance out of allowed range'; end if;
  update scenario_clock set now_at=now_at + make_interval(mins => p_minutes)
    where singleton returning now_at into v_now;
  return v_now;
end $$;

create or replace function inventory.receive_due_orders()
returns integer language plpgsql security invoker set search_path = inventory, pg_temp as $$
declare v_count integer;
begin
  -- Lock open due orders in stable order before changing stock.
  perform po.id from purchase_orders po cross join scenario_clock c
    where po.status='open' and po.due_at <= c.now_at order by po.id for update of po;
  with due as (
    update purchase_orders po set status='received'
    from scenario_clock c where po.status='open' and po.due_at <= c.now_at returning po.id
  ), totals as (
    select pol.item_id, sum(pol.quantity)::integer quantity
    from purchase_order_lines pol join due d on d.id=pol.order_id group by pol.item_id
  ), stock as (
    update items i set on_hand=i.on_hand+t.quantity, updated_at=now()
    from totals t where i.id=t.item_id returning i.id
  ) select count(*) into v_count from due;
  return coalesce(v_count,0);
end $$;
