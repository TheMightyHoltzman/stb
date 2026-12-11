import base64
import datetime as dt
import json
import os
import random
import re
import subprocess
import textwrap
import time
from pathlib import Path

import requests
from google import genai
from google.genai import types
from PIL import Image, ImageDraw, ImageFont
from pydantic import BaseModel, Field

# --- ENVIRONMENT CONFIGURATION ---
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]
IG_USER_ID = os.environ["IG_USER_ID"]
IG_ACCESS_TOKEN = os.environ["IG_ACCESS_TOKEN"]
REPO = os.environ["GITHUB_REPOSITORY"]       # e.g., "TheMightyHoltzman/stb"
BRANCH = os.environ.get("GITHUB_REF_NAME", "main")

# Verified endpoint for your Meta App token
GRAPH_BASE_URL = "https://graph.facebook.com/v21.0"
CARDS_DIR = Path("cards")
MAX_CAROUSEL_SLIDES = 10

# Post source configuration:
#   POST_MODE=idea  -> use the next unused idea from IDEAS_FILE (falls back to "angle" when empty)
#   POST_MODE=angle -> always pick a random built-in angle
POST_MODE = os.environ.get("POST_MODE", "").strip().lower() or "idea"
DATA_DIR = Path("data")
IDEAS_FILE = DATA_DIR / "ideas.json"            # queue of unused ideas
USED_IDEAS_FILE = DATA_DIR / "used_ideas.json"  # archive of ideas + the posts generated from them

# Built-in angles used in "angle" mode (and as the fallback when the idea queue is empty)
OLD_ANGLES = [
    "bragging that his Q4 pipeline altered local gravity or weather patterns",
    "mocking people who read books past the front cover instead of using Zero-Text Assimilation",
    "claiming sleep, brewed coffee, and walking forward are legacy bottlenecks",
    "invoicing a minor everyday inconvenience as an executive stress-test consulting fee",
    "putting a natural phenomenon or classic concept on a 90-day Performance Improvement Plan",
    "explaining why chewing raw unroasted coffee beans on a wobble board beats a Series B",
]
ANGLES = [
    "derailing about what a freeloader the moon is",
]


# --- 1. STRUCTURED GEMINI OUTPUT SCHEMA ---
class SterlingDispatch(BaseModel):
    eyebrow_tag: str = Field(
        description="Short uppercase dispatch header, e.g., '04:12 AM DISPATCH' or 'Q4 VELOCITY AUDIT' (max 24 chars)."
    )
    metric_badge: str = Field(
        description="Short uppercase badge on top right, e.g., 'APG // AURA-EBITDA' or 'APG // GRIT-X' (max 22 chars)."
    )
    card_quote: str = Field(
        description=(
            "Punchy, hyper-arrogant opening quote from Sterling T. Bloward (180 to 320 characters) "
            "for Slide 1 of the card deck."
        )
    )
    instagram_caption: str = Field(
        description=(
            "Full satirical Instagram post (700 to 1,200 characters) broken into 3 or 4 clear paragraphs "
            "separated by blank lines (\\n\\n). Include absurd details (4:12 AM routine, backward hallway walks, "
            "chewing raw green coffee beans, smoked-quartz monocle, Zero-Text Assimilation, outside counsel "
            "Braxton Vance, Esq., or unpaid Chief of Staff Chadwick), a ridiculous CTA, and 6-8 hashtags at the end."
        )
    )


def _split_paragraphs(raw_text: str) -> list[str]:
    """Splits text into non-empty paragraphs by blank lines or single newlines."""
    normalized = raw_text.replace("\r\n", "\n").replace("\r", "\n").strip()
    parts = [p.strip() for p in re.split(r"\n\s*\n", normalized) if p.strip()]
    if len(parts) <= 1:
        parts = [line.strip() for line in normalized.split("\n") if line.strip()]
    return parts if parts else [normalized]


def build_card_slides(dispatch: SterlingDispatch) -> list[tuple[str, str]]:
    """
    Returns ordered (eyebrow_label, card_body_text) slides for the entire post,
    strictly capped at MAX_CAROUSEL_SLIDES (10) without dropping any text.
    """
    raw_slides: list[tuple[str, str]] = [(dispatch.eyebrow_tag.upper(), dispatch.card_quote.strip())]

    body_paragraphs = _split_paragraphs(dispatch.instagram_caption)
    for idx, para in enumerate(body_paragraphs, start=1):
        # Skip a paragraph that is purely hashtags so cards stay readable editorial slides
        tokens = para.split()
        if tokens and all(tok.startswith("#") for tok in tokens):
            continue
        raw_slides.append((f"{dispatch.eyebrow_tag.upper()} • PART {idx}", para))

    if len(raw_slides) > MAX_CAROUSEL_SLIDES:
        kept = raw_slides[: MAX_CAROUSEL_SLIDES - 1]
        overflow_texts = [text for _, text in raw_slides[MAX_CAROUSEL_SLIDES - 1 :]]
        merged_last = "\n\n".join(overflow_texts)
        kept.append((f"{dispatch.eyebrow_tag.upper()} • PART {MAX_CAROUSEL_SLIDES - 1}", merged_last))
        raw_slides = kept

    total = len(raw_slides)
    numbered: list[tuple[str, str]] = []
    for slide_num, (label, text) in enumerate(raw_slides, start=1):
        header = f"{label} [{slide_num}/{total}]" if total > 1 else label
        numbered.append((header, text))
    return numbered


def generate_sterling_content(focus: str) -> SterlingDispatch:
    """Uses Gemini Structured Outputs to generate a fresh quote and full post around `focus`."""
    client = genai.Client(api_key=GEMINI_API_KEY)

    prompt = (
        f"Generate a fresh satirical corporate thought-leadership post from Sterling T. Bloward, "
        f"Founder & Managing Partner of Apex Paradigm Global. {focus} "
        f"Keep the tone deadpan, unhinged, and hyper-corporate. "
        f"Write instagram_caption as 3 to 4 distinct paragraphs separated by blank lines so each paragraph "
        f"renders cleanly across the card deck."
    )

    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=SterlingDispatch,
            temperature=0.95,
        ),
    )
    return response.parsed


# --- 1c. BACKGROUND PHOTO (author-supplied via the idea, else generated) ---
PHOTO_MODEL = "gemini-3.1-flash-lite-image"  # Nano Banana 2 Lite: cheapest text-to-image


def generate_photo(focus: str, dispatch: SterlingDispatch, timestamp: str) -> Path | None:
    """Generates a 4:5 background photo for the whole card deck; None when generation yields nothing."""
    client = genai.Client(api_key=GEMINI_API_KEY)
    prompt = (
        f"Editorial photograph for a satirical corporate Instagram post. {focus} "
        f"Visualize this statement, deadpan, absurd but believable, cinematic lighting: "
        f"{dispatch.card_quote} "
        f"Absolutely no text, letters, numbers, or watermarks in the image."
    )
    interaction = client.interactions.create(
        model=PHOTO_MODEL,
        input=prompt,
        response_format={"type": "image", "mime_type": "image/jpeg", "aspect_ratio": "4:5"},
    )
    image = interaction.output_image
    if not image or not image.data:
        return None
    path = CARDS_DIR / f"sterling_{timestamp}_photo.jpg"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(base64.b64decode(image.data))
    return path


def _idea_image(entry) -> Path | None:
    """An idea entry may carry {"image": "photos/foo.jpg"} (repo-relative) for an author-supplied photo."""
    if not isinstance(entry, dict):
        return None
    image = str(entry.get("image", "")).strip()
    if not image:
        return None
    path = Path(image)
    if not path.exists():
        print(f"   Warning: supplied image {image!r} not found in repo; generating one instead.")
        return None
    return path


def _cover_image(photo_path: Path, W: int, H: int) -> Image.Image:
    """Scales and center-crops the photo to exactly cover the canvas."""
    photo = Image.open(photo_path).convert("RGB")
    scale = max(W / photo.width, H / photo.height)
    photo = photo.resize((round(photo.width * scale), round(photo.height * scale)), Image.LANCZOS)
    left = (photo.width - W) // 2
    top = (photo.height - H) // 2
    return photo.crop((left, top, left + W, top + H))


# --- 1b. IDEA QUEUE (ideas.json -> used_ideas.json) ---
def _load_json_list(path: Path) -> list:
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        return []
    data = json.loads(text)
    if not isinstance(data, list):
        raise ValueError(f"{path} must contain a JSON array")
    return data


def _save_json_list(path: Path, data: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _idea_text(entry) -> str:
    """An idea is either a plain string or an object like {"text": "..."}."""
    text = entry.get("text", "") if isinstance(entry, dict) else str(entry)
    return text.strip()


def pick_focus() -> tuple[str, str, object | None]:
    """
    Returns (mode_used, focus_instruction, idea_entry_or_None).
    In "idea" mode the next queued idea is used; if the queue is empty we fall back to "angle".
    """
    if POST_MODE not in ("idea", "angle"):
        raise ValueError(f"POST_MODE must be 'idea' or 'angle', got {POST_MODE!r}")

    if POST_MODE == "idea":
        for entry in _load_json_list(IDEAS_FILE):
            text = _idea_text(entry)
            if text:
                print(f"   Mode: idea -> {text[:80]!r}")
                return (
                    "idea",
                    f"Build the post around this idea supplied by the author: {text}. "
                    f"Stay faithful to the idea and make it the centerpiece of the post.",
                    entry,
                )
        print("   Idea queue is empty -> falling back to angle mode.")

    angle = random.choice(ANGLES)
    print(f"   Mode: angle -> {angle!r}")
    return "angle", f"Focus on this angle: {angle}.", None


def commit_and_push(paths: list[Path], message: str) -> None:
    subprocess.run(["git", "config", "--local", "user.email", "github-actions[bot]@users.noreply.github.com"], check=True)
    subprocess.run(["git", "config", "--local", "user.name", "github-actions[bot]"], check=True)
    for p in paths:
        subprocess.run(["git", "add", str(p)], check=True)
    subprocess.run(["git", "commit", "-m", message], check=True)
    subprocess.run(["git", "push", "origin", f"HEAD:{BRANCH}"], check=True)


def mark_idea_used(
    entry,
    dispatch: SterlingDispatch,
    media_id: str,
    card_paths: list[Path],
    timestamp: str,
    photo_path: Path | None = None,
    pull: bool = True,
) -> None:
    """Moves `entry` from ideas.json to used_ideas.json (with the generated post) and commits both."""
    if pull:
        # Pick up any ideas added to the repo while this run was in progress.
        subprocess.run(["git", "pull", "--rebase", "origin", BRANCH], check=True)

    queue = _load_json_list(IDEAS_FILE)
    remaining = list(queue)
    if entry in remaining:
        remaining.remove(entry)  # removes the first match only
    else:
        print("   Warning: idea no longer in queue (edited meanwhile?); still archiving it.")

    used = _load_json_list(USED_IDEAS_FILE)
    record = {
        "idea": entry,
        "used_at": timestamp,
        "instagram_media_id": media_id,
        "cards": [p.as_posix() for p in card_paths],
        "post": dispatch.model_dump(),
    }
    if photo_path is not None:
        record["photo"] = photo_path.as_posix()
    used.append(record)

    _save_json_list(IDEAS_FILE, remaining)
    _save_json_list(USED_IDEAS_FILE, used)
    commit_and_push(
        [IDEAS_FILE, USED_IDEAS_FILE],
        f"chore: mark idea as used ({_idea_text(entry)[:50]}) [skip ci]",
    )


# --- 2. PILLOW 1080x1350 QUOTE CARD RENDERER ---
def load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    """Loads clean sans-serif fonts installed on Ubuntu GitHub runners (with fallback)."""
    candidates = (
        [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        ]
        if bold
        else [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        ]
    )
    for path in candidates:
        if Path(path).exists():
            return ImageFont.truetype(path, size=size)
    return ImageFont.load_default()


def _wrap_text_block(
    text: str,
    font: ImageFont.FreeTypeFont,
    max_width_px: int,
    line_spacing: int,
) -> tuple[list[tuple[str, int]], int]:
    """Wraps a block of text cleanly within max_width_px and returns (line, y_offset) + total height."""
    sample_bbox = font.getbbox("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz ")
    avg_char_w = max(8.0, (sample_bbox[2] - sample_bbox[0]) / len("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz "))
    wrap_width = max(18, int(max_width_px / avg_char_w))

    paragraphs = [p.strip() for p in text.replace("\r\n", "\n").split("\n") if p.strip()] or [text.strip()]
    items: list[tuple[str, int]] = []
    current_y = 0

    for p_idx, para in enumerate(paragraphs):
        lines = textwrap.wrap(para, width=wrap_width, break_long_words=True, break_on_hyphens=False) or [para]
        for l_idx, line in enumerate(lines):
            while len(line) > 1:
                bbox = font.getbbox(line)
                if (bbox[2] - bbox[0]) <= max_width_px:
                    break
                line = line[:-1].rstrip()

            bbox = font.getbbox(line)
            line_h = max(int(font.size * 1.2) if hasattr(font, "size") else 38, bbox[3] - bbox[1])
            items.append((line, current_y))

            is_last_line = l_idx == len(lines) - 1
            is_last_para = p_idx == len(paragraphs) - 1
            if not (is_last_line and is_last_para):
                extra_gap = int(line_spacing * 0.65) if is_last_line else 0
                current_y += line_h + line_spacing + extra_gap
            else:
                current_y += line_h

    return items, current_y


def render_slide_card(
    body_text: str,
    eyebrow_header: str,
    metric_badge: str,
    is_hero_quote: bool,
    output_path: Path,
    photo_path: Path | None = None,
) -> None:
    """Renders a 1080x1350 (4:5) card; with a photo it becomes the darkened background, else matte obsidian."""
    W, H = 1080, 1350
    bg_color = (12, 13, 16)         # #0C0D10 Matte Obsidian
    quartz_color = (92, 98, 106)    # Brushed Smoked-Quartz Accent
    white_color = (245, 245, 247)   # #F5F5F7 Crisp Off-White
    muted_color = (150, 155, 165)   # Subtle Muted Gray

    img = Image.new("RGB", (W, H), color=bg_color)
    if photo_path is not None:
        # Darken heavily so the off-white text and quartz chrome stay readable on any photo
        img = Image.blend(_cover_image(photo_path, W, H), Image.new("RGB", (W, H), (0, 0, 0)), 0.55)
    draw = ImageDraw.Draw(img)

    margin = 76
    draw.rectangle([margin, margin, W - margin, H - margin], outline=quartz_color, width=2)
    draw.rectangle([margin + 48, margin + 48, margin + 148, margin + 54], fill=quartz_color)

    font_eyebrow = load_font(22, bold=True)
    font_quote_mark = load_font(104, bold=True)
    font_author = load_font(28, bold=True)
    font_title = load_font(20, bold=False)

    eyebrow = eyebrow_header.upper()
    badge = metric_badge.upper()

    draw.text((margin + 48, margin + 76), eyebrow, font=font_eyebrow, fill=quartz_color)
    badge_bbox = draw.textbbox((0, 0), badge, font=font_eyebrow)
    badge_w = badge_bbox[2] - badge_bbox[0]
    draw.text((W - margin - 48 - badge_w, margin + 76), badge, font=font_eyebrow, fill=quartz_color)

    quote_mark_y = margin + 160
    if is_hero_quote:
        draw.text((margin + 44, quote_mark_y), "“", font=font_quote_mark, fill=quartz_color)

    footer_y = H - margin - 155
    pad_x = 64
    pad_y = 48
    text_x = margin + pad_x
    max_text_w = W - (margin * 2) - (pad_x * 2)
    min_text_y = (quote_mark_y + 110 if is_hero_quote else margin + 150) + pad_y
    max_text_bottom_y = footer_y - pad_y
    available_h = max(140, max_text_bottom_y - min_text_y)

    max_pt = 48 if is_hero_quote else 40
    min_pt = 24
    chosen_font = load_font(min_pt, bold=is_hero_quote)
    chosen_items: list[tuple[str, int]] = []
    chosen_total_h = 0

    for pt in range(max_pt, min_pt - 1, -2):
        candidate_font = load_font(pt, bold=is_hero_quote)
        spacing = max(16, int(pt * 0.40))
        items, total_h = _wrap_text_block(
            text=body_text,
            font=candidate_font,
            max_width_px=max_text_w,
            line_spacing=spacing,
        )
        chosen_font = candidate_font
        chosen_items = items
        chosen_total_h = total_h
        if total_h <= available_h:
            break

    centered_y = min_text_y + max(0, (available_h - chosen_total_h) // 2)
    text_fill = white_color if is_hero_quote else (232, 234, 238)
    for line, y_offset in chosen_items:
        draw.text((text_x, centered_y + y_offset), line, font=chosen_font, fill=text_fill)

    draw.line(
        [(margin + 48, footer_y), (W - margin - 48, footer_y)],
        fill=quartz_color,
        width=2,
    )
    draw.text(
        (margin + 48, footer_y + 32),
        "STERLING T. BLOWARD",
        font=font_author,
        fill=white_color,
    )
    draw.text(
        (margin + 48, footer_y + 72),
        "FOUNDER & MANAGING PARTNER  •  APEX PARADIGM GLOBAL",
        font=font_title,
        fill=muted_color,
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(output_path, format="JPEG", quality=95, optimize=True)


# --- 3. GIT PUSH SO GITHUB HOSTS THE PUBLIC HTTPS URLS ---
def push_cards_to_github(card_paths: list[Path], extra_paths: tuple[Path, ...] = ()) -> list[str]:
    """Commits and pushes all generated JPEGs to GitHub, returning raw HTTPS URLs for the slides only."""
    committed = list(card_paths) + list(extra_paths)
    names_summary = ", ".join(p.name for p in committed)
    commit_and_push(committed, f"chore: add generated quote cards ({names_summary}) [skip ci]")

    urls = [
        f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/{p.as_posix()}"
        for p in card_paths
    ]
    # Poll until GitHub raw URLs return HTTP 200 so Meta doesn't fail fetching them
    for url in urls:
        for _ in range(10):
            try:
                r = requests.head(url, timeout=10)
                if r.status_code == 200:
                    break
            except requests.RequestException:
                pass
            time.sleep(2)
    return urls


# --- 4. INSTAGRAM GRAPH API PUBLISH (SINGLE IMAGE OR CAROUSEL) ---
def _wait_for_container(creation_id: str) -> None:
    for _ in range(12):
        status_resp = requests.get(
            f"{GRAPH_BASE_URL}/{creation_id}",
            params={"fields": "status_code", "access_token": IG_ACCESS_TOKEN},
            timeout=15,
        )
        if not status_resp.ok:
            raise RuntimeError(f"Failed to poll container status ({status_resp.status_code}): {status_resp.text}")
        status = status_resp.json().get("status_code")
        if status == "FINISHED":
            return
        if status == "ERROR":
            raise RuntimeError(f"Instagram media container failed: {status_resp.json()}")
        time.sleep(3)


def publish_to_instagram(public_jpeg_urls: list[str], caption: str) -> str:
    if len(public_jpeg_urls) == 1:
        container_resp = requests.post(
            f"{GRAPH_BASE_URL}/{IG_USER_ID}/media",
            data={
                "image_url": public_jpeg_urls[0],
                "caption": caption,
                "access_token": IG_ACCESS_TOKEN,
            },
            timeout=30,
        )
        if not container_resp.ok:
            raise RuntimeError(f"Failed to create media container ({container_resp.status_code}): {container_resp.text}")
        publish_id = container_resp.json()["id"]
        _wait_for_container(publish_id)
    else:
        child_ids: list[str] = []
        for url in public_jpeg_urls:
            item_resp = requests.post(
                f"{GRAPH_BASE_URL}/{IG_USER_ID}/media",
                data={
                    "image_url": url,
                    "is_carousel_item": "true",
                    "access_token": IG_ACCESS_TOKEN,
                },
                timeout=30,
            )
            if not item_resp.ok:
                raise RuntimeError(f"Failed to create carousel item ({item_resp.status_code}): {item_resp.text}")
            child_id = item_resp.json()["id"]
            _wait_for_container(child_id)
            child_ids.append(child_id)

        carousel_resp = requests.post(
            f"{GRAPH_BASE_URL}/{IG_USER_ID}/media",
            data={
                "media_type": "CAROUSEL",
                "children": ",".join(child_ids),
                "caption": caption,
                "access_token": IG_ACCESS_TOKEN,
            },
            timeout=30,
        )
        if not carousel_resp.ok:
            raise RuntimeError(f"Failed to create carousel container ({carousel_resp.status_code}): {carousel_resp.text}")
        publish_id = carousel_resp.json()["id"]
        _wait_for_container(publish_id)

    publish_resp = requests.post(
        f"{GRAPH_BASE_URL}/{IG_USER_ID}/media_publish",
        data={
            "creation_id": publish_id,
            "access_token": IG_ACCESS_TOKEN,
        },
        timeout=30,
    )
    if not publish_resp.ok:
        raise RuntimeError(f"Failed to publish media ({publish_resp.status_code}): {publish_resp.text}")
    return publish_resp.json()["id"]


def main() -> None:
    timestamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d_%H%M%S")

    print("0. Choosing what the post is about...")
    mode_used, focus, idea_entry = pick_focus()

    print("1. Generating fresh Sterling T. Bloward post via Gemini...")
    dispatch = generate_sterling_content(focus)
    slides = build_card_slides(dispatch)
    print(f"   Built {len(slides)} card slide(s) for the full post.")

    print("1b. Getting the background photo (author-supplied or generated)...")
    photo_path = _idea_image(idea_entry) if idea_entry is not None else None
    if photo_path is not None:
        print(f"   Using supplied photo: {photo_path}")
    else:
        try:
            photo_path = generate_photo(focus, dispatch, timestamp)
            print(f"   Generated photo: {photo_path}")
        except Exception as exc:
            photo_path = None
            print(f"   Photo generation failed ({exc}); falling back to plain obsidian cards.")

    card_paths: list[Path] = []
    for idx, (header, body_text) in enumerate(slides, start=1):
        card_path = CARDS_DIR / f"sterling_{timestamp}_{idx}.jpg"
        print(f"2.{idx} Rendering 1080x1350 {'photo-backed' if photo_path else 'obsidian'} JPEG to {card_path}...")
        render_slide_card(
            body_text=body_text,
            eyebrow_header=header,
            metric_badge=dispatch.metric_badge,
            is_hero_quote=(idx == 1),
            output_path=card_path,
            photo_path=photo_path,
        )
        card_paths.append(card_path)

    print("3. Pushing JPEG(s) to GitHub for public HTTPS hosting...")
    public_urls = push_cards_to_github(card_paths, extra_paths=(photo_path,) if photo_path else ())
    for u in public_urls:
        print(f"   Public URL: {u}")

    print("4. Publishing to Instagram via Graph API...")
    media_id = publish_to_instagram(public_jpeg_urls=public_urls, caption=dispatch.instagram_caption)
    print(f"Done! Published Instagram Media ID: {media_id}")

    # Only consume the idea after the post is actually live, so a failed run doesn't burn it.
    if mode_used == "idea" and idea_entry is not None:
        print("5. Moving idea from ideas.json to used_ideas.json...")
        mark_idea_used(idea_entry, dispatch, media_id, card_paths, timestamp, photo_path=photo_path)


if __name__ == "__main__":
    main()
