-- 0023_conversation_pair_unique (P0.6): merge duplicate threads per pair, then unique index.
WITH ranked AS (
    SELECT id,
           FIRST_VALUE(id) OVER (
               PARTITION BY user_a_id, user_b_id
               ORDER BY created_at, id
           ) AS keeper_id
    FROM public.conversations
)
UPDATE public.conversation_messages m
SET conversation_id = r.keeper_id
FROM ranked r
WHERE m.conversation_id = r.id AND r.id <> r.keeper_id;

UPDATE public.conversations c
SET last_message_at = (
    SELECT MAX(m.created_at)
    FROM public.conversation_messages m
    WHERE m.conversation_id = c.id
)
WHERE EXISTS (
    SELECT 1 FROM public.conversation_messages m WHERE m.conversation_id = c.id
);

DELETE FROM public.conversations c
USING (
    SELECT id,
           ROW_NUMBER() OVER (
               PARTITION BY user_a_id, user_b_id
               ORDER BY created_at, id
           ) AS rn
    FROM public.conversations
) r
WHERE c.id = r.id AND r.rn > 1;

CREATE UNIQUE INDEX IF NOT EXISTS uq_conversations_pair
    ON public.conversations (user_a_id, user_b_id);
