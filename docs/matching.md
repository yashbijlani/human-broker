# Matching

The pipeline parses a versioned `SearchIntent`, applies hard role/location/availability/exclusion constraints, selects the appropriate searchable projection, filters with `PolicyEngine`, retrieves lexical/vector candidates, computes configurable signals, optionally reranks, then renders reasons from authorized fact IDs.

Current deterministic weights: semantic .35, capability .30, location .12, availability .10, relationship .08, verification .05. Scores are internal and are not presented as human compatibility. Hard constraints always win over AI reranking.

Follow-up requests update a persisted `SearchSession`. Candidate IDs are scoped to that session so “introduce me to #2” cannot select arbitrary users. Production vector columns use pgvector; the domain fallback uses hashed embeddings when no provider is configured.
