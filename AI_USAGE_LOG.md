# Krikbuzz Live — AI Usage Log

Last updated: **27 Dec 2026**

This log records how AI tools and AI providers are used in Krikbuzz Live. It is
a factual disclosure, not marketing copy.

## 1. Development assistance

- An AI coding agent (OpenCode) was used during development for code
  implementation, refactoring, review, documentation drafting and test/command
  execution. All code, tests, documentation and commits remain under the
  developer's control and review.
- AI assistance did not fabricate test results, latency figures, scores, stats
  or screenshots. Measured results in `README.md`,
  `docs/FINAL_SUBMISSION_VERIFICATION.md` and
  `IMPLEMENTATION_STATUS.md` come from commands run against the local Docker
  stack (FastAPI, PostgreSQL 16, Redis 7, Nginx) and the real test suites.

## 2. Runtime AI providers

| Provider | Selection | Model | Used for | Notes |
|---|---|---|---|---|
| Gemini | default (`AI_PROVIDER=gemini`) | `gemini-3.6-flash` | Chat moderation, grounded commentary, innings summaries, Ask the Match | Structured JSON output via `x-goog-api-key`; daily-quota 429s are non-retryable with bounded cooldown. |
| Groq | optional (`AI_PROVIDER=groq`) | `allam-2-7b` | Chat moderation, grounded commentary, innings summaries, Ask the Match | OpenAI-compatible chat completions; key is read from untracked root `.env` (`GROQ_API_KEY`) or environment variables and never committed. |
| Deterministic fallback | automatic on missing key/provider failure/invalid output | none (`model=null`) | Grounded commentary, summaries and Ask fallback | Clearly labelled `provider="fallback"`, `is_fallback=true`; never presented as AI-generated. Moderation fails closed with HTTP `503` instead of accepting unmoderated chat. |

## 3. Grounding and safety controls

- **No SQL from LLMs:** Ask the Match uses controlled retrieval functions over
  persisted match data; the model may only phrase supplied facts and never
  queries the database or invents statistics. Unsupported questions return a
  fixed refusal.
- **Validated structured output:** commentary, summaries and Ask responses are
  validated with Pydantic models against grounded facts; invalid output maps to
  deterministic fallback.
- **Moderation before persistence:** chat messages pass mandatory moderation
  before persistence/broadcast. Moderation infrastructure failure returns `503`
  and never silently accepts messages.
- **Worker isolation:** `ai-worker` supports `AI_WORKER_AI_PROVIDER` /
  `AI_WORKER_GROQ_API_KEY` and defaults to Gemini-with-empty-key (deterministic
  fallback). This prevents ~24 provider calls/min from consuming a free-tier
  Groq RPM pool shared with interactive chat moderation and Ask.
- **No secrets in Git:** real API keys live only in untracked `.env` or
  deployment environment variables; `.env.example` contains placeholders only.

## 4. Verification status (honest)

- **Groq live:** verified with the configured local key on 27 Dec 2026 —
  provider selection loaded `_GroqModerationProvider` and
  `GroqGroundedProvider` from root `.env`; live moderation returned
  `allowed=true` for benign cricket discussion and `allowed=false` for abuse;
  live chat/Ask through the API verified with the worker isolated.
- **Gemini live:** provider selection verified by override
  (`GeminiModerationProvider` / `GeminiGroundedProvider`). A valid Gemini API
  key was not available locally on 27 Dec 2026 (the only local key was a Groq
  `gsk_...` key, now moved to `GROQ_API_KEY`), so live Gemini success calls
  were not re-verified; Gemini request/response, quota, retry and fallback paths
  are covered by mocked-transport tests.
- **Fallback paths:** covered by backend integration tests and observed live
  (worker commentary settling as labelled fallback when no provider key is
  configured for the worker).
