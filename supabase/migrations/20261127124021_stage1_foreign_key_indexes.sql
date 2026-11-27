-- Applied follow-up for all foreign keys identified by the Supabase advisor.
create index if not exists demo_state_scenario_idx
  on inventory.demo_state(scenario_key);
create index if not exists purchase_orders_supplier_idx
  on inventory.purchase_orders(supplier_id);
create index if not exists supplier_messages_supplier_idx
  on inventory.supplier_messages(supplier_id);
create index if not exists agent_decisions_scenario_idx
  on inventory.agent_decisions(scenario_key);
create index if not exists po_lines_supplier_product_idx
  on inventory.po_lines(supplier_product_id, product_id);
