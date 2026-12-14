-- Audit hardening (mirrors Alembic 0017_audit_hardening):
-- token revocation version, SELECT-only RLS policies, deny-by-default RLS on later tables.
alter table public.users add column if not exists token_version integer not null default 0;

drop policy if exists users_self_policy on public.users;
create policy users_self_policy on public.users for select using (auth.uid() = id);

drop policy if exists profiles_owner_policy on public.profiles;
create policy profiles_owner_policy on public.profiles for select using (auth.uid() = user_id);

drop policy if exists messages_owner_policy on public.agent_messages;
create policy messages_owner_policy on public.agent_messages for select using (auth.uid() = user_id);

drop policy if exists pending_outreaches_owner_policy on public.pending_outreaches;
create policy pending_outreaches_owner_policy on public.pending_outreaches for select using (auth.uid() = user_id);

drop policy if exists idempotency_owner_policy on public.idempotency_keys;
create policy idempotency_owner_policy on public.idempotency_keys for select using (auth.uid() = user_id);

drop policy if exists blocks_owner_policy on public.blocks;
create policy blocks_owner_policy on public.blocks for select using (auth.uid() = blocker_id);

drop policy if exists reports_reporter_policy on public.reports;
create policy reports_reporter_policy on public.reports for select using (auth.uid() = reporter_id);

alter table public.conversations enable row level security;
alter table public.conversation_messages enable row level security;
alter table public.email_tokens enable row level security;
alter table public.user_avatars enable row level security;
