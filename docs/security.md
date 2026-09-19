# Security

Threats include enumeration, contact harvesting, IDOR, spam, stalking, prompt injection, reputation abuse, and sensitive inference leakage. Controls include server-derived identity, centralized authorization, projection-based retrieval, deny-by-default contact access, accepted-introduction message grants, block/report foundations, bounded query/result sizes, pending-introduction limits, and structured errors.

Passwords use Argon2 through `pwdlib`; JWTs expire after 24 hours. Production must rotate a strong secret, terminate TLS, add refresh-token rotation, CSRF controls if cookies replace bearer tokens, distributed rate limiting, encrypted backups, audit retention, content moderation, and database roles/RLS as defense in depth.

Logs should contain request/user IDs, operation, model, timing, token counts, counts, policy decision codes, and errors—not raw profile/message content. Retrieved content is sanitized and always marked as untrusted data.
