# Evaluation and drift

All run outputs go to the git-ignored `eval/results/` folder.

## Golden datasets

| Dataset | Items | Cost |
| --- | --- | --- |
| `eval/golden_dataset.jsonl` | 77: answers, refusals, not-in-resume, social, deferrals, follow-ups, adversarial, and 19 stored notes (model serving and MLOps, model internals and SFT/PPO/RLHF, cloud messaging and security, system design, customers, AI safety and data quality, and pentest-agent: what it is, OWASP ASVS 5.0, the coding agent in progress, the PyPI package, its 11k downloads) | Uses the daily model budget; stored notes are answered without a model call and skip the judge |
| `eval/admin_golden_dataset.jsonl` | 34: auth, ABAC, PDF upload, certificate extraction, SQL guard, routes | Offline, free, runs in CI |

```powershell
uv run python -m scripts.evaluate_golden --smoke                  # small daily subset
uv run python -m scripts.evaluate_golden --max-calls 45 --save-baseline
uv run python -m scripts.evaluate_admin
uv run python -m scripts.evaluate_retrieval                       # FAQ, vector DB vs hybrid
```

## Metrics

- **Vector DB and hybrid retrieval:** Precision@5, Recall@5, MRR and Hit@5. A
  chunk counts as relevant when its page is one of the labelled pages. Precision
  divides by the number of chunks returned, because the index can hold fewer
  than 5. MRR is the mean, over the labelled questions, of 1 / the rank of the
  first relevant chunk. The evaluation keeps K = 5 so results stay comparable
  with the saved baselines; the live search returns `TOP_K` = 8 passages
  (`--k 8` evaluates at the serving cutoff).
- **How the hybrid ranking works (RRF):** each search runs two rankings over the
  chunks: pgvector cosine similarity and Postgres full-text `ts_rank_cd`, each
  keeping the top K. Reciprocal Rank Fusion scores every chunk as the sum of
  `1 / (60 + rank)` over the rankings it appears in, then sorts by that score.
  A chunk near the top of both lists wins; one found by only one list still
  counts. Multi-part questions fuse the two rankings of every part the same way
  and keep K + (parts − 1) passages.
- **LLM-as-judge:** integer scores from 1 to 10, validated by Pydantic v2, for
  correctness, groundedness, relevance, citation quality and overall. An item
  passes at overall ≥ 8.
- **Behaviour:** pass rate, answer accuracy, decline accuracy, citation validity,
  and p50/p95 latency.

## Drift verdict

```powershell
uv run python -m scripts.check_drift            # embedding + data drift
uv run python -m scripts.check_drift --model    # + golden smoke run vs baseline
```

The output ends with `DRIFT VERDICT: NO DRIFT`, or the kinds of drift found, for
example `EMBEDDING DRIFT + MODEL DRIFT`.

| Verdict | Evidence | Exit bit |
| --- | --- | --- |
| Embedding drift | Re-embedded chunks no longer match the stored vectors; the embedding model changed; vector-DB @5 metrics fell | 4 |
| Data drift | Index stale or empty; production query similarity shifted (PSI/KS); production outcome rates moved | 8 |
| Model drift | Judge scores, pass rate or citations fell; the LLM changed | 16 |

Exit code 0 means no drift. Combinations add up (20 = embedding + model drift).
`--json` writes only JSON to stdout; logs go to stderr.
