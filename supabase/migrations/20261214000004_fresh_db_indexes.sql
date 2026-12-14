-- Mirror of Alembic 0019_fresh_db_indexes (idempotent).
create index if not exists ix_agent_messages_created_at on public.agent_messages(created_at);
create index if not exists ix_agent_messages_user_id on public.agent_messages(user_id);
create index if not exists ix_ai_invocations_created_at on public.ai_invocations(created_at);
create index if not exists ix_ai_invocations_operation on public.ai_invocations(operation);
create index if not exists ix_ai_invocations_request_id on public.ai_invocations(request_id);
create index if not exists ix_ai_invocations_user_id on public.ai_invocations(user_id);
create index if not exists ix_introduction_requests_agent_rank on public.introduction_requests(agent_rank);
create index if not exists ix_introduction_requests_compatibility_score on public.introduction_requests(compatibility_score);
create index if not exists ix_introduction_requests_recipient_id on public.introduction_requests(recipient_id);
create index if not exists ix_introduction_requests_sender_id on public.introduction_requests(sender_id);
create index if not exists ix_introduction_requests_status on public.introduction_requests(status);
create index if not exists ix_pending_outreaches_status on public.pending_outreaches(status);
-- Redundant with the unique constraints from migration 0001.
drop index if exists public.ix_users_email;
drop index if exists public.ix_users_agent_handle;
drop index if exists public.ix_profiles_user_id;
