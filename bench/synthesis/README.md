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
