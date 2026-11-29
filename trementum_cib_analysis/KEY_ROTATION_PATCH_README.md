# Key rotation patch

## What changed

The OpenRouter adapter now uses the next configured API key only when the error is attributable to that key:

- HTTP 401: credential rejected; quarantine the key and try the next one.
- HTTP 402/403 with `metadata.limit_source == "openrouter_key_limit"`: this API key's own cap is exhausted; quarantine it and try the next key.
- HTTP 403 with `metadata.limit_source == "openrouter_guardrail_budget"` and `metadata.scope == "api_key"`: the guardrail is scoped to this key; try the next key.
- HTTP 403 with workspace/member/guardrail-wide budget metadata: stop; changing the API key does not resolve a shared budget.
- HTTP 402 with `openrouter_credits` or `openrouter_in_flight_budget`: stop; these are not key-specific.
- HTTP 429 with an upstream `provider_code`: quarantine the model and try the next model.
- HTTP 429 from OpenRouter, including `free-models-per-day`: stop and report the platform limit. Do not switch keys or accounts to evade this quota.

OpenRouter's current documentation states that additional accounts or API keys do not increase rate limits. Its Terms of Service prohibit creating multiple accounts as one user to bypass or circumvent service limits.

## Files to replace

Extract this patch into the project root, preserving directories. It contains the updated source, tests, and relevant documentation. It does not contain `.env` or API credentials.

## Verification

Syntax compilation passed. Thirteen focused tests for key rotation and quota classification passed using temporary test-only shims because this packaging environment did not have `environs` and `marshmallow` installed. The shims are not included in the patch. Run the full suite in the project's virtual environment:

```bash
python -m pytest -q
```
