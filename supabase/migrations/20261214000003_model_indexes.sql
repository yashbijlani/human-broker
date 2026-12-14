-- Mirror of Alembic 0018_model_indexes (idempotent).
create index if not exists ix_idempotency_keys_user_id on public.idempotency_keys(user_id);
create index if not exists ix_idempotency_keys_created_at on public.idempotency_keys(created_at);
create index if not exists ix_reports_reporter_id on public.reports(reporter_id);
create index if not exists ix_reports_subject_user_id on public.reports(subject_user_id);
-- Redundant with the uq_email_tokens_token_hash constraint.
drop index if exists public.ix_email_tokens_token_hash;
