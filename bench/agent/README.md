# Agent manipulation pilot

This benchmark gives the same two bounded maintenance tasks to two coding models in full-patch Femtobun, capsule Femtobun, C, and Rust. Each attempt is stateless. A model returns a checked Femtobun transaction, one capsule value, or exact textual replacements. Hidden tests run after the edit, and one repair attempt is permitted.

The pilot measures task success, repair count, prompt and completion tokens, latency, response size, touched Femtobun IDs, changed C or Rust lines, and estimated inference cost. It does not measure general programming ability because Femtobun remains a narrow language and the task set is intentionally small.

The checked-in runner has these controls:

- two public tasks and four language representations;
- deterministic temperature and seed settings;
- at most 1,000 output tokens per full-patch, C, or Rust request;
- at most 64 output tokens per capsule request;
- at most two attempts per trial and 32 requests overall;
- sequential calls only;
- a local budget no greater than USD 3;
- an independent USD 3 daily limit on the dedicated Cloudflare gateway;
- no response caching or automatic gateway retries;
- native C and Rust compilation and tests inside `sandbox/run`.

Capsule requests use the compiler-advertised JSON Schema. Kimi thinking mode is disabled for capsule requests because the task is a bounded value selection. The full-patch baseline retains its original model settings.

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

Run only the capsule comparison:

```sh
python3 bench/agent/run.py \
  --account-id YOUR_ACCOUNT_ID \
  --gateway femtobun-gauntlet-experiment \
  --wrangler PATH_TO_WRANGLER \
  --output .sandbox-work/agent-gauntlet/capsule.json \
  --budget 3 \
  --languages femtobun-capsule
```

## Recorded baseline

The recorded v0.5 baseline used Qwen 2.5 Coder 32B Instruct and Kimi K2.7 Code through a dedicated Cloudflare AI Gateway. Each model received two tasks in each language, for twelve trials total. One repair was allowed. The run made 15 model requests and had an estimated token cost of USD 0.022077.

| Language | Passed | First-attempt passes | Mean tokens per trial | Estimated cost |
|---|---:|---:|---:|---:|
| Femtobun | 3/4 | 1/4 | 2,861.5 | $0.016948 |
| C | 4/4 | 4/4 | 428.5 | $0.002387 |
| Rust | 4/4 | 4/4 | 387.5 | $0.002742 |

Qwen repaired both Femtobun responses and passed. Kimi passed the parity patch but exhausted the 1,000-token completion allowance on both attempts at the bound patch without returning a final answer. Every C and Rust edit passed on its first attempt.

This small result does not establish a general language ranking. It does show that the v0.5 agent interface is too verbose for tiny edits. Its safety checks worked, but the full module, analysis, usage slice, protocol description, and assertion template made the Femtobun prompt about 2.5 to 2.9 times larger than the equivalent C or Rust prompt. The next protocol should provide a compiler-generated edit capsule containing one target, its consumers, the permitted operation schema, and invariant IDs. The same twelve trials can then measure whether the capsule lowers token use without weakening validation.

[`results.json`](results.json) contains the prompts' hashes, responses, usage, latency, evaluations, and aggregate summaries. It contains no account ID, access token, or user-home path.
