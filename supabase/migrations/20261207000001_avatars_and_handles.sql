-- Profile pictures (small JPEG/PNG blobs) and human-first agent handles.

ALTER TABLE users ADD COLUMN IF NOT EXISTS avatar_version integer NOT NULL DEFAULT 0;

CREATE TABLE IF NOT EXISTS user_avatars (
    user_id uuid PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    content_type varchar(64) NOT NULL,
    data bytea NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);

-- first name only; collisions numbered in creation order
WITH base AS (
    SELECT id,
           COALESCE(
               NULLIF(regexp_replace(lower(split_part(display_name, ' ', 1)),
                                     '[^a-z0-9]+', '', 'g'), ''),
               'agent'
           ) AS stem,
           created_at
    FROM users
), ranked AS (
    SELECT id, stem, row_number() OVER (PARTITION BY stem ORDER BY created_at, id) AS rn
    FROM base
)
UPDATE users SET agent_handle =
    CASE WHEN ranked.rn = 1 THEN ranked.stem
         ELSE ranked.stem || '-' || ranked.rn END
FROM ranked
WHERE users.id = ranked.id;
