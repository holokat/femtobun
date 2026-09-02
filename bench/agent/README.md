# Agent manipulation pilot

This benchmark gives the same two bounded maintenance tasks to two coding models in Femtobun, C, and Rust. Each attempt is stateless. A model returns either a checked Femtobun transaction or exact textual replacements. Hidden tests run after the edit, and one repair attempt is permitted.

The pilot measures task success, repair count, prompt and completion tokens, latency, response size, touched Femtobun IDs, changed C or Rust lines, and estimated inference cost. It does not measure general programming ability because Femtobun remains a narrow language and the task set is intentionally small.

The checked-in runner has these controls:

- two public tasks and three language representations;
- deterministic temperature and seed settings;
- at most 1,000 output tokens per request;
- at most two attempts per trial and 24 requests overall;
- sequential calls only;
- a local budget no greater than USD 3;
- an independent USD 3 daily limit on the dedicated Cloudflare gateway;
- no response caching or automatic gateway retries;
- native C and Rust compilation and tests inside `sandbox/run`.

The runner retrieves the existing Wrangler OAuth token in memory with `wrangler auth token --json`. It does not print or persist that credential. The account ID and Wrangler executable are supplied at runtime rather than stored in the repository.

Run the complete pilot:

```sh
python3 bench/agent/run.py \
  --account-id YOUR_ACCOUNT_ID \
  --gateway femtobun-gauntlet-experiment \
  --wrangler PATH_TO_WRANGLER \
  --output .sandbox-work/agent-gauntlet/results.json \
  --budget 3
```

The output is rewritten atomically after every trial so an interrupted experiment retains completed results. Model responses and deterministic evaluation details remain in the result for auditability. Cloudflare's final invoice is authoritative; the local estimate uses the published per-token prices recorded in `cloudflare.py`.
