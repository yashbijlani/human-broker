# Evaluation

`evals/cases/discovery.json` contains deterministic benchmarks for service, investing, collaboration, dating, prominent-person contact denial, and malicious profile injection. `evals/run.py` checks intent validity and critical privacy invariants and writes machine-readable metrics to `evals/results/latest.json`. `evals/red_team.py` generates an adversarial case set. `evals/judge.py` uses the separately configured evaluator model to score captured Broker responses; it fails clearly when no key is configured.

API unit tests cover intent constraints/refinement, independent policy dimensions, contact denial, grounded explanations, hard constraint filtering, private projection exclusion, and injection removal. Integration tests should run against an isolated PostgreSQL database. LLM evaluations should assert schema validity, forbidden-candidate recall of zero, evidence coverage, and privacy canaries rather than exact prose.

Report precision@k, recall@k, hard-constraint violations, unauthorized-result rate, unsupported-explanation rate, introduction decision accuracy, and privacy leakage. Any privacy or authorization failure blocks release.
