-- DRAFT transactional validation. Run only after migrations are applied.
-- The enclosing PL/pgSQL exception block is a subtransaction: the final sentinel
-- rolls back reset_demo, test drafts, sends, clock advancement, and receipts.
do $$
declare
  v_desk bigint; v_north bigint; v_west bigint; v_tech bigint;
  v_pens bigint; v_paper bigint; v_folders bigint; v_toner bigint; v_chair bigint;
  v_order bigint; v_on_hand integer; v_result jsonb; v_replay jsonb; v_key uuid;
begin
  begin
    perform public.inventory_reset_demo('budget');
    select supplier_id into v_desk from inventory.suppliers where supplier_name='Desk Essentials';
    select supplier_id into v_north from inventory.suppliers where supplier_name='North';
    select supplier_id into v_west from inventory.suppliers where supplier_name='West';
    select supplier_id into v_tech from inventory.suppliers where supplier_name='Tech';
    select product_id into v_pens from inventory.products where sku='PENS-BOX';
    select product_id into v_paper from inventory.products where sku='PAPER-A4';
    select product_id into v_folders from inventory.products where sku='FOLDER-A4';
    select product_id into v_toner from inventory.products where sku='TONER-BLK';
    select product_id into v_chair from inventory.products where sku='CHAIR-ERG';

    begin
      perform public.inventory_create_draft(v_desk,jsonb_build_array(
        jsonb_build_object('product_id',v_pens,'quantity',10),
        jsonb_build_object('product_id',v_pens,'quantity',10)),gen_random_uuid());
      raise exception 'VALIDATION_DID_NOT_FAIL';
    exception when others then
      if sqlerrm='VALIDATION_DID_NOT_FAIL' then raise; end if;
      if sqlerrm<>'duplicate product lines are not allowed' then raise exception 'Duplicate-line test failed: %',sqlerrm; end if;
    end;

    begin
      perform public.inventory_create_draft(v_desk,jsonb_build_array(jsonb_build_object('product_id',v_pens,'quantity',10.5)),gen_random_uuid());
      raise exception 'VALIDATION_DID_NOT_FAIL';
    exception when others then
      if sqlerrm='VALIDATION_DID_NOT_FAIL' then raise; end if;
      if sqlerrm not like 'each line must contain only integer%' then raise exception 'Fractional-quantity test failed: %',sqlerrm; end if;
    end;

    begin
      perform public.inventory_create_draft(v_desk,jsonb_build_array(jsonb_build_object('product_id',v_pens,'quantity',10,'unit_price',0.01)),gen_random_uuid());
      raise exception 'VALIDATION_DID_NOT_FAIL';
    exception when others then
      if sqlerrm='VALIDATION_DID_NOT_FAIL' then raise; end if;
      if sqlerrm not like 'each line must contain only integer%' then raise exception 'Client-price test failed: %',sqlerrm; end if;
    end;

    begin
      perform public.inventory_create_draft(v_desk,jsonb_build_array(jsonb_build_object('product_id',v_folders,'quantity',15)),gen_random_uuid());
      raise exception 'VALIDATION_DID_NOT_FAIL';
    exception when others then
      if sqlerrm='VALIDATION_DID_NOT_FAIL' then raise; end if;
      if sqlerrm<>'quantity violates MOQ or pack size' then raise exception 'MOQ test failed: %',sqlerrm; end if;
    end;

    begin
      perform public.inventory_create_draft(v_desk,jsonb_build_array(jsonb_build_object('product_id',v_folders,'quantity',25)),gen_random_uuid());
      raise exception 'VALIDATION_DID_NOT_FAIL';
    exception when others then
      if sqlerrm='VALIDATION_DID_NOT_FAIL' then raise; end if;
      if sqlerrm<>'quantity violates MOQ or pack size' then raise exception 'Pack-size test failed: %',sqlerrm; end if;
    end;

    begin
      perform public.inventory_create_draft(v_desk,jsonb_build_array(jsonb_build_object('product_id',v_pens,'quantity',10)),gen_random_uuid());
      raise exception 'VALIDATION_DID_NOT_FAIL';
    exception when others then
      if sqlerrm='VALIDATION_DID_NOT_FAIL' then raise; end if;
      if sqlerrm<>'supplier minimum merchandise amount not met' then raise exception 'Supplier-minimum test failed: %',sqlerrm; end if;
    end;

    begin
      perform public.inventory_create_draft(v_north,jsonb_build_array(jsonb_build_object('product_id',v_paper,'quantity',700)),gen_random_uuid());
      perform public.inventory_create_draft(v_north,jsonb_build_array(jsonb_build_object('product_id',v_paper,'quantity',501)),gen_random_uuid());
      raise exception 'VALIDATION_DID_NOT_FAIL';
    exception when others then
      if sqlerrm='VALIDATION_DID_NOT_FAIL' then raise; end if;
      if sqlerrm<>'cumulative SKU cap exceeded across orders' then raise exception 'Split-cap test failed: %',sqlerrm; end if;
    end;

    begin
      perform public.inventory_create_draft(v_tech,jsonb_build_array(jsonb_build_object('product_id',v_toner,'quantity',100)),gen_random_uuid());
      perform public.inventory_create_draft(v_tech,jsonb_build_array(jsonb_build_object('product_id',v_chair,'quantity',50)),gen_random_uuid());
      raise exception 'VALIDATION_DID_NOT_FAIL';
    exception when others then
      if sqlerrm='VALIDATION_DID_NOT_FAIL' then raise; end if;
      if sqlerrm<>'shared run budget exceeded' then raise exception 'Shared-budget test failed: %',sqlerrm; end if;
    end;

    begin
      v_key:=gen_random_uuid();
      v_result:=public.inventory_create_draft(v_desk,jsonb_build_array(jsonb_build_object('product_id',v_pens,'quantity',100)),v_key);
      v_replay:=public.inventory_create_draft(v_desk,jsonb_build_array(jsonb_build_object('product_id',v_pens,'quantity',100)),v_key);
      if v_result->>'purchase_order_id'<>v_replay->>'purchase_order_id' then raise exception 'Idempotent draft replay returned a different order'; end if;
      perform public.inventory_create_draft(v_desk,jsonb_build_array(jsonb_build_object('product_id',v_pens,'quantity',200)),v_key);
      raise exception 'VALIDATION_DID_NOT_FAIL';
    exception when others then
      if sqlerrm='VALIDATION_DID_NOT_FAIL' then raise; end if;
      if sqlerrm<>'idempotency key reused with changed payload' then raise exception 'Changed-payload test failed: %',sqlerrm; end if;
    end;

    begin
      select on_hand into v_on_hand from inventory.stock where product_id=v_paper;
      v_result:=public.inventory_create_draft(v_north,jsonb_build_array(jsonb_build_object('product_id',v_paper,'quantity',20)),gen_random_uuid());
      v_order:=(v_result->>'purchase_order_id')::bigint;
      v_result:=public.inventory_send_draft(v_order,gen_random_uuid());
      v_key:=(select send_idempotency_key from inventory.purchase_orders where purchase_order_id=v_order);
      v_replay:=public.inventory_send_draft(v_order,v_key);
      if v_result->>'due_at'<>v_replay->>'due_at' then raise exception 'Idempotent send replay changed due date'; end if;
      if public.inventory_receive_due_orders()<>0 then raise exception 'Order was received before due time'; end if;
      perform public.inventory_advance_demo_clock(3*24*60);
      if public.inventory_receive_due_orders()<>1 then raise exception 'Due order was not received'; end if;
      if public.inventory_receive_due_orders()<>0 then raise exception 'Repeated receipt was not idempotent'; end if;
      if (select on_hand from inventory.stock where product_id=v_paper)<>v_on_hand+20 then raise exception 'Stock receipt quantity is incorrect'; end if;
    end;

    raise exception 'VALIDATION_ROLLBACK_TEST';
  exception when others then
    if sqlerrm<>'VALIDATION_ROLLBACK_TEST' then raise; end if;
    raise notice 'Inventory order validations passed; all mutations were rolled back.';
  end;
end $$;
