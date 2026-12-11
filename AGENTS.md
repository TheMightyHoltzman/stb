# AGENTS.md

## What this is

Single-script Instagram bot. Everything lives in `scripts/generate_and_publish.py`; there is no package, no tests, no local server. State is JSON files in `data/`.

## Running it

- The script only runs meaningfully in GitHub Actions (daily cron, 21:00 UTC). It requires `GEMINI_API_KEY`, `IG_USER_ID`, `IG_ACCESS_TOKEN`, and `GITHUB_REPOSITORY` at import time — it crashes with a KeyError before `main()` without them.
- To test a run end-to-end, use the Actions tab's manual `workflow_dispatch` instead of running locally.
- Local verification: `python3 -m py_compile scripts/generate_and_publish.py`. There are no tests.
- Local `pip install` on this machine is broken (Homebrew truststore/PEP 668 errors); don't burn time on it — syntax check + CI is the workflow.

## Conventions that matter

- Bot commits use `chore: ... [skip ci]` — the `[skip ci]` prevents the scheduled workflow from re-triggering on the bot's own pushes. Keep it on any commit the script makes.
- `data/ideas.json` is a FIFO queue of `{"text": ..., "image": ...}` objects. The idea is moved to `used_ideas.json` only **after** the Instagram post is live (a failed run must not burn an idea) — preserve that ordering if you touch `main()`.
- The idea entry can carry `"image"` (repo-relative path) to use an author-supplied photo instead of generating one; missing paths fall back to generation, not failure.
- Instagram fetches images from `raw.githubusercontent.com` URLs of the committed JPEGs in `cards/` — cards must be committed and pushed before `media_publish`, and the publish URLs must be slide cards only.
- POST_MODE precedence: dispatch input > repo variable `POST_MODE` > secret > `"idea"`.

## Gotchas

- `ANGLES` is effectively a one-element list; when `ideas.json` empties, every "angle"-mode post repeats the same topic. Top up the queue rather than relying on the fallback.
- The bot pushes directly to `main` from CI. If your local branch is behind, `git pull --rebase` before pushing to avoid conflicts with the daily run.
- `mark_idea_used` does a `git pull --rebase` mid-run to pick up ideas added concurrently — don't remove that.
