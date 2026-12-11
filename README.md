# stb

Autonomous satirical Instagram bot for **Sterling T. Bloward**, Founder & Managing Partner of Apex Paradigm Global. Every day at 21:00 UTC, GitHub Actions generates a fake corporate thought-leadership post, renders it as quote-card JPEGs, and publishes it to Instagram as a carousel. No human in the loop.

## How it works

One pipeline in `scripts/generate_and_publish.py`, driven by `.github/workflows/main.yml`:

1. **Pick a topic** — `POST_MODE=idea` (default) takes the first entry from `data/ideas.json`; falls back to a random built-in "angle" when the queue is empty. `POST_MODE=angle` always uses a built-in angle.
2. **Generate content** — Gemini structured output (pydantic schema) returns an eyebrow tag, a metric badge, a hero quote, and a full Instagram caption.
3. **Get a background photo** — see [Photos](#photos).
4. **Render cards** — Pillow draws 1080×1350 (4:5) cards, capped at 10 carousel slides. Text is auto-sized so it always fits.
5. **Host the images** — the JPEGs are committed to `cards/` and pushed, so `raw.githubusercontent.com` serves public URLs Meta can fetch.
6. **Publish** — Instagram Graph API v21: carousel containers → wait for `FINISHED` → `media_publish`.
7. **Archive** — only *after* the post is live, the used idea moves from `data/ideas.json` to `data/used_ideas.json` (with media ID, card paths, photo, and the full post text) and both are committed. A failed run never burns an idea.

Git history doubles as the post log and the image hosting.

## Photos

Every card uses a photo as a full-bleed, center-cropped background, darkened 55% so text stays readable.

- **By default** the bot generates one with Gemini's image model (`gemini-3.1-flash-lite-image`), prompted by the idea + hero quote, and stores it as `cards/sterling_<ts>_photo.jpg`.
- **To supply your own**, make the idea entry an object with an `image` key (repo-relative path). Add the file before the run:

  ```json
  {"text": "ranting about toddler freeloaders", "image": "photos/toddlers.jpg"}
  ```

  If the path is missing, the bot warns and generates one instead.
- If photo generation fails for any reason, the post goes out with the plain obsidian cards — the run never dies over a photo.

## Data

- `data/ideas.json` — queue of unused ideas (plain `{"text": ...}` objects, optionally with `"image"`).
- `data/used_ideas.json` — archive of consumed ideas plus the generated post.
- `cards/` — generated JPEGs (photo + one per slide), committed per run.

## Setup

Required GitHub secrets: `GEMINI_API_KEY`, `IG_USER_ID`, `IG_ACCESS_TOKEN`. Optional repo variable/secret `POST_MODE` (`idea` or `angle`); the manual workflow dispatch can override it per run.

Dependencies (`requirements.txt`): google-genai, pydantic, pillow, requests. Python 3.11 on the runner.

## Known limits

- Once `ideas.json` runs dry, "idea" mode falls back to built-in angles — currently just one, so keep topping up the queue.
- GitHub raw URLs as image hosting are the fragile link if Meta's fetch ever fails.
- Cards pile up unbounded in `cards/` (~5 MB/month); worth a cleanup policy eventually.
