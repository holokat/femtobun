# From-scratch synthesis benchmark

This benchmark measures how much source a model must generate to create one useful program from an English requirement. It does not provide existing source or a preselected edit target.

The first task builds the checked folder-size aggregation kernel used by Boulderbun. Femtobun, C, and Rust receive the same behavioral requirement plus their language-specific callable contract. Each model returns complete source. Hidden checks compile and execute the result inside `sandbox/run`.

The primary metric is completion tokens, including failed attempts and repairs. Prompt tokens are recorded separately and are not used to claim language-level token efficiency. Every language uses the same JSON response schema, temperature, seed, two-attempt allowance, and Kimi thinking setting.

Run it with the existing dedicated Cloudflare AI Gateway:

```sh
python3 bench/synthesis/run.py \
  --account-id YOUR_ACCOUNT_ID \
  --gateway femtobun-gauntlet-experiment \
  --wrangler PATH_TO_WRANGLER \
  --output .sandbox-work/synthesis/results.json \
  --budget 3
```

This is a supported-domain comparison, not a general language ranking. `checked_sum` is a standard Femtobun primitive, so the compiler owns its graph, validation, memory contract, overflow behavior, and native lowering. C and Rust require those details in source. A broader claim requires more practical primitives, composition tasks, held-out requirements, and models.

## Recorded result

The retained run used Git revision `2f5a88daf2e349fa93a5fc49eb16dedd61d931ae`. All six trials passed after eight model requests at an estimated token cost of USD 0.003902.

| Language | Passed | First-attempt passes | Mean completion tokens | Mean source bytes |
|---|---:|---:|---:|---:|
| Femtobun | 2/2 | 2/2 | 14 | 20 |
| C | 2/2 | 1/2 | 366 | 635.5 |
| Rust | 2/2 | 1/2 | 223.5 | 423 |

Femtobun used 93.7% fewer completion tokens and 95.3% fewer source bytes than Rust. Rust is the lower-token fully successful established-language comparison in this run. The completion count includes repair output. Prompt tokens are retained separately and excluded from the reduction.

An initial pilot exposed an unnecessary language failure: both models wrote the correct Femtobun expression with a conventional final semicolon, while the first parser accepted no terminator. Version 0.7 now normalizes one optional final semicolon without changing the resulting program. A separate discarded run exposed an unstated C error-precedence requirement; the public contract was corrected before the retained comparison. Neither pilot is included in the recorded result.

[`results.json`](results.json) contains model responses, usage, evaluation diagnostics, generated artifact sizes, and the aggregate summary. Its SHA-256 is `f521ccec2a679c23498207024c75412460d0857a53b97efff4c534be82242b9f`.
