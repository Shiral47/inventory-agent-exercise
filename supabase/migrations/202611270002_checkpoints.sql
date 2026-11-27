create schema if not exists inventory_checkpoints;
-- LangGraph PostgresSaver creates/updates its checkpoint tables when setup() runs.
-- Grant access narrowly to the runtime role in deployment; never expose this schema through PostgREST.
comment on schema inventory_checkpoints is 'Private LangGraph checkpoint storage; do not expose through PostgREST';
