-- 0020_intent_consent_flags: recruiter-contact and dating opt-ins on users.
-- Both default off; consent is never inferred from signup. The API enforces the gates
-- at discovery, dispatch, and the external packet endpoint.

alter table public.users
  add column if not exists open_to_recruiter_contact boolean not null default false,
  add column if not exists dating_open boolean not null default false;
