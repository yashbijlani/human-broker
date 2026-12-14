-- Profile embeddings parity (mirrors Alembic 0005): the Supabase chain only RLS-referenced
-- this table; on a Supabase-only database it came from create_all without the HNSW index,
-- turning every semantic recall into a full cosine scan.
create extension if not exists vector;

create table if not exists public.profile_embeddings (
    user_id uuid primary key references public.users(id) on delete cascade,
    model varchar(120) not null default '',
    dim integer not null default 1536,
    content_hash varchar(64) not null default '',
    embedding public.vector(1536) not null,
    updated_at timestamptz not null default now()
);

create index if not exists ix_profile_embeddings_hnsw
    on public.profile_embeddings using hnsw (embedding vector_cosine_ops)
    with (m = 16, ef_construction = 64);

create index if not exists ix_profiles_updated_at
    on public.profiles (updated_at desc);

alter table public.profile_embeddings enable row level security;
