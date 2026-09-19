# Person model

Four layers remain distinct: raw conversation, selected memory facts, aggregated private person model, and intentionally published profile. `PersonModelV1` covers professional context, capabilities, interests, goals, preferences, availability, social and relationship preferences, communication style, objectives, experience signals, and per-field confidence.

Facts carry `explicit`, `observed`, `inferred`, or `external` provenance. Explicit onboarding statements receive high confidence; inference is labeled and cannot become verified merely because a model repeated it. Corrections tombstone or update facts and trigger model/projection rebuilding. Model versions make future migrations auditable.
