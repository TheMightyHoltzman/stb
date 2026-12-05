import datetime as dt
import os
import random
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
            "Satirical hustle quote from Sterling T. Bloward broken into 2 to 3 short paragraphs separated by "
            "blank lines (\\n\\n). Each paragraph will become its own quote card in an Instagram carousel "
            "(total length 240 to 450 characters)."
        )
    )
    instagram_caption: str = Field(
        description=(
            "Full satirical Instagram caption (600 to 1,100 characters) expanding on the quote with absurd details "
            "(4:12 AM routine, backward hallway walks, chewing raw green coffee beans, smoked-quartz monocle, "
            "Zero-Text Assimilation, outside counsel Braxton Vance, Esq., or unpaid Chief of Staff Chadwick). "
            "End with a ridiculous CTA and 6-8 hashtags."
        )
    )


def split_quote_paragraphs(raw_quote: str) -> list[str]:
    """Splits card_quote into non-empty paragraphs so each can render on its own card."""
    normalized = raw_quote.replace("\r\n", "\n").replace("\r", "\n").strip()
    paragraphs = [p.strip() for p in normalized.split("\n") if p.strip()]
    return paragraphs if paragraphs else [normalized]


def generate_sterling_content() -> SterlingDispatch:
    """Uses Gemini Structured Outputs to generate a fresh quote and caption."""
    client = genai.Client(api_key=GEMINI_API_KEY)

    angles = [
        "bragging that his Q4 pipeline altered local gravity or weather patterns",
        "mocking people who read books past the front cover instead of using Zero-Text Assimilation",
        "claiming sleep, brewed coffee, and walking forward are legacy bottlenecks",
        "invoicing a minor everyday inconvenience as an executive stress-test consulting fee",
        "putting a natural phenomenon or classic concept on a 90-day Performance Improvement Plan",
        "explaining why chewing raw unroasted coffee beans on a wobble board beats a Series B",
    ]
    chosen_angle = random.choice(angles)

    prompt = (
        f"Generate a fresh satirical corporate thought-leadership dispatch from Sterling T. Bloward, "
        f"Founder & Managing Partner of Apex Paradigm Global. Focus on this angle: {chosen_angle}. "
        f"Keep the tone deadpan, unhinged, and hyper-corporate. "
        f"Format card_quote as 2 or 3 distinct short paragraphs separated by blank lines so each paragraph "
        f"works on its own slide."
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


def _wrap_single_paragraph(
    paragraph_text: str,
    font: ImageFont.FreeTypeFont,
    max_width_px: int,
    line_spacing: int,
) -> tuple[list[tuple[str, int]], int]:
    """Wraps a single paragraph to max_width_px and returns (line, y_offset) pairs + total height."""
    sample_bbox = font.getbbox("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz ")
    avg_char_w = max(8.0, (sample_bbox[2] - sample_bbox[0]) / len("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz "))
    wrap_width = max(16, int(max_width_px / avg_char_w))

    lines = textwrap.wrap(
        paragraph_text.strip(),
        width=wrap_width,
        break_long_words=True,
        break_on_hyphens=False,
    ) or [paragraph_text.strip()]

    items: list[tuple[str, int]] = []
    current_y = 0

    for idx, line in enumerate(lines):
        while len(line) > 1:
            bbox = font.getbbox(line)
            if (bbox[2] - bbox[0]) <= max_width_px:
                break
            line = line[:-1].rstrip()

        bbox = font.getbbox(line)
        line_h = max(int(font.size * 1.2) if hasattr(font, "size") else 40, bbox[3] - bbox[1])
        items.append((line, current_y))
        if idx < len(lines) - 1:
            current_y += line_h + line_spacing
        else:
            current_y += line_h

    return items, current_y


def render_paragraph_card(
    paragraph_text: str,
    eyebrow_tag: str,
    metric_badge: str,
    slide_index: int,
    total_slides: int,
    output_path: Path,
) -> None:
    """Renders a 1080x1350 (4:5) matte obsidian card for a single paragraph with generous padding."""
    W, H = 1080, 1350
    bg_color = (12, 13, 16)         # #0C0D10 Matte Obsidian
    quartz_color = (92, 98, 106)    # Brushed Smoked-Quartz Accent
    white_color = (245, 245, 247)   # #F5F5F7 Crisp Off-White
    muted_color = (150, 155, 165)   # Subtle Muted Gray

    img = Image.new("RGB", (W, H), color=bg_color)
    draw = ImageDraw.Draw(img)

    # Outer hairline frame with safe-zone margin
    margin = 76
    draw.rectangle([margin, margin, W - margin, H - margin], outline=quartz_color, width=2)

    # Top accent bar & header metadata
    draw.rectangle([margin + 48, margin + 48, margin + 148, margin + 54], fill=quartz_color)

    font_eyebrow = load_font(22, bold=True)
    font_quote_mark = load_font(110, bold=True)
    font_author = load_font(28, bold=True)
    font_title = load_font(20, bold=False)

    slide_suffix = f"  [{slide_index}/{total_slides}]" if total_slides > 1 else ""
    eyebrow = f"{eyebrow_tag.upper()}{slide_suffix}"
    badge = metric_badge.upper()

    draw.text((margin + 48, margin + 76), eyebrow, font=font_eyebrow, fill=quartz_color)
    badge_bbox = draw.textbbox((0, 0), badge, font=font_eyebrow)
    badge_w = badge_bbox[2] - badge_bbox[0]
    draw.text((W - margin - 48 - badge_w, margin + 76), badge, font=font_eyebrow, fill=quartz_color)

    # Large decorative smoked-quartz quotation mark
    quote_mark_y = margin + 165
    draw.text((margin + 44, quote_mark_y), "“", font=font_quote_mark, fill=quartz_color)

    # Paragraph text box with horizontal & vertical padding
    footer_y = H - margin - 155
    horizontal_pad = 64
    vertical_pad = 48
    text_x = margin + horizontal_pad
    max_text_w = W - (margin * 2) - (horizontal_pad * 2)
    min_quote_y = quote_mark_y + 115 + vertical_pad
    max_quote_bottom_y = footer_y - vertical_pad
    available_h = max(120, max_quote_bottom_y - min_quote_y)

    # Pick largest font size (50 down to 30) that fits the single paragraph cleanly
    chosen_font = load_font(30, bold=True)
    chosen_items: list[tuple[str, int]] = []
    chosen_total_h = 0

    for font_size in range(50, 29, -2):
        candidate_font = load_font(font_size, bold=True)
        line_spacing = max(18, int(font_size * 0.42))
        items, total_h = _wrap_single_paragraph(
            paragraph_text=paragraph_text,
            font=candidate_font,
            max_width_px=max_text_w,
            line_spacing=line_spacing,
        )
        chosen_font = candidate_font
        chosen_items = items
        chosen_total_h = total_h
        if total_h <= available_h:
            break

    centered_y = min_quote_y + max(0, (available_h - chosen_total_h) // 2)
    for line, y_offset in chosen_items:
        draw.text((text_x, centered_y + y_offset), line, font=chosen_font, fill=white_color)

    # Footer divider & signature block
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
def push_cards_to_github(card_paths: list[Path]) -> list[str]:
    """Commits and pushes all generated JPEGs to GitHub, returning their raw HTTPS URLs."""
    subprocess.run(["git", "config", "--local", "user.email", "github-actions[bot]@users.noreply.github.com"], check=True)
    subprocess.run(["git", "config", "--local", "user.name", "github-actions[bot]"], check=True)
    for p in card_paths:
        subprocess.run(["git", "add", str(p)], check=True)
    names_summary = ", ".join(p.name for p in card_paths)
    subprocess.run(
        ["git", "commit", "-m", f"chore: add generated quote cards ({names_summary}) [skip ci]"],
        check=True,
    )
    subprocess.run(["git", "push", "origin", f"HEAD:{BRANCH}"], check=True)

    # Brief pause so GitHub's raw CDN edge propagates the new files before Meta fetches them
    time.sleep(8)
    return [
        f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/{p.as_posix()}"
        for p in card_paths
    ]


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

    print("1. Generating fresh Sterling T. Bloward dispatch via Gemini...")
    dispatch = generate_sterling_content()
    paragraphs = split_quote_paragraphs(dispatch.card_quote)
    print(f"   Split quote into {len(paragraphs)} paragraph card(s).")

    card_paths: list[Path] = []
    for idx, para in enumerate(paragraphs, start=1):
        card_path = CARDS_DIR / f"sterling_{timestamp}_{idx}.jpg"
        print(f"2.{idx} Rendering 1080x1350 obsidian JPEG to {card_path}...")
        render_paragraph_card(
            paragraph_text=para,
            eyebrow_tag=dispatch.eyebrow_tag,
            metric_badge=dispatch.metric_badge,
            slide_index=idx,
            total_slides=len(paragraphs),
            output_path=card_path,
        )
        card_paths.append(card_path)

    print("3. Pushing JPEG(s) to GitHub for public HTTPS hosting...")
    public_urls = push_cards_to_github(card_paths)
    for u in public_urls:
        print(f"   Public URL: {u}")

    print("4. Publishing to Instagram via Graph API...")
    media_id = publish_to_instagram(public_jpeg_urls=public_urls, caption=dispatch.instagram_caption)
    print(f"Done! Published Instagram Media ID: {media_id}")


if __name__ == "__main__":
    main()
