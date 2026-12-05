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
REPO = os.environ["GITHUB_REPOSITORY"]       # e.g., "username/sterling-bot"
BRANCH = os.environ.get("GITHUB_REF_NAME", "main")

# Use graph.instagram.com for Instagram Login, or graph.facebook.com for Facebook/Unified Login
GRAPH_BASE_URL = "https://graph.instagram.com/v21.0"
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
            "Punchy, hyper-arrogant satirical hustle quote from Sterling T. Bloward (220 to 360 characters). "
            "Must fit cleanly on a quote card."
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
        f"Keep the tone deadpan, unhinged, and hyper-corporate."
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


def render_quote_card(dispatch: SterlingDispatch, output_path: Path) -> None:
    """Renders a 1080x1350 (4:5) matte obsidian luxury quote card as an RGB JPEG."""
    W, H = 1080, 1350
    bg_color = (12, 13, 16)         # #0C0D10 Matte Obsidian
    quartz_color = (92, 98, 106)    # Brushed Smoked-Quartz Accent
    white_color = (245, 245, 247)   # #F5F5F7 Crisp Off-White
    muted_color = (150, 155, 165)   # Subtle Muted Gray

    img = Image.new("RGB", (W, H), color=bg_color)
    draw = ImageDraw.Draw(img)

    # Outer & inner hairline frame (with generous safe-zone margin for IG feed crop)
    margin = 76
    draw.rectangle([margin, margin, W - margin, H - margin], outline=quartz_color, width=2)

    # Top accent bar & header metadata
    draw.rectangle([margin + 48, margin + 48, margin + 148, margin + 54], fill=quartz_color)

    font_eyebrow = load_font(22, bold=True)
    font_quote = load_font(44, bold=True)
    font_quote_mark = load_font(120, bold=True)
    font_author = load_font(28, bold=True)
    font_title = load_font(20, bold=False)

    eyebrow = dispatch.eyebrow_tag.upper()
    badge = dispatch.metric_badge.upper()

    draw.text((margin + 48, margin + 76), eyebrow, font=font_eyebrow, fill=quartz_color)
    badge_bbox = draw.textbbox((0, 0), badge, font=font_eyebrow)
    badge_w = badge_bbox[2] - badge_bbox[0]
    draw.text((W - margin - 48 - badge_w, margin + 76), badge, font=font_eyebrow, fill=quartz_color)

    # Large decorative smoked-quartz quotation mark
    draw.text((margin + 44, margin + 175), "“", font=font_quote_mark, fill=quartz_color)

    # Wrap and center the main quote vertically within the middle zone
    wrapped_lines = textwrap.wrap(dispatch.card_quote, width=32)
    line_height = 62
    total_text_height = len(wrapped_lines) * line_height
    start_y = max(margin + 310, (H - total_text_height) // 2 - 20)

    for idx, line in enumerate(wrapped_lines):
        y = start_y + idx * line_height
        draw.text((margin + 52, y), line, font=font_quote, fill=white_color)

    # Footer divider & signature block
    footer_y = H - margin - 155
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
    # Instagram Graph API strictly requires JPEG format
    img.save(output_path, format="JPEG", quality=95, optimize=True)


# --- 3. GIT PUSH SO GITHUB HOSTS THE PUBLIC HTTPS URL ---
def push_card_to_github(card_path: Path) -> str:
    """Commits and pushes the new JPEG to GitHub, returning its raw public HTTPS URL."""
    subprocess.run(["git", "config", "--local", "user.email", "github-actions[bot]@users.noreply.github.com"], check=True)
    subprocess.run(["git", "config", "--local", "user.name", "github-actions[bot]"], check=True)
    subprocess.run(["git", "add", str(card_path)], check=True)
    subprocess.run(["git", "commit", "-m", f"chore: add generated quote card {card_path.name} [skip ci]"], check=True)
    subprocess.run(["git", "push", "origin", f"HEAD:{BRANCH}"], check=True)

    # Brief pause so GitHub's raw CDN edge propagates the new file before Meta cURLs it
    time.sleep(8)
    return f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/{card_path.as_posix()}"


# --- 4. INSTAGRAM GRAPH API TWO-STEP PUBLISH ---
def publish_to_instagram(public_jpeg_url: str, caption: str) -> str:
    # Step 1: Create media container
    container_resp = requests.post(
        f"{GRAPH_BASE_URL}/{IG_USER_ID}/media",
        data={
            "image_url": public_jpeg_url,
            "caption": caption,
            "access_token": IG_ACCESS_TOKEN,
        },
        timeout=30,
    )
    if not container_resp.ok:
        raise RuntimeError(f"Failed to create media container ({container_resp.status_code}): {container_resp.text}")
    creation_id = container_resp.json()["id"]

    # Step 2: Poll until container status is FINISHED
    for _ in range(10):
        status_resp = requests.get(
            f"{GRAPH_BASE_URL}/{creation_id}",
            params={"fields": "status_code", "access_token": IG_ACCESS_TOKEN},
            timeout=15,
        )
        if not status_resp.ok:
            raise RuntimeError(f"Failed to poll container status ({status_resp.status_code}): {status_resp.text}")
        status = status_resp.json().get("status_code")
        if status == "FINISHED":
            break
        if status == "ERROR":
            raise RuntimeError(f"Instagram media container failed: {status_resp.json()}")
        time.sleep(3)

    # Step 3: Publish container to feed
    publish_resp = requests.post(
        f"{GRAPH_BASE_URL}/{IG_USER_ID}/media_publish",
        data={
            "creation_id": creation_id,
            "access_token": IG_ACCESS_TOKEN,
        },
        timeout=30,
    )
    if not publish_resp.ok:
        raise RuntimeError(f"Failed to publish media ({publish_resp.status_code}): {publish_resp.text}")
    return publish_resp.json()["id"]


def main() -> None:
    timestamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d_%H%M%S")
    card_path = CARDS_DIR / f"sterling_{timestamp}.jpg"

    print("1. Generating fresh Sterling T. Bloward dispatch via Gemini...")
    dispatch = generate_sterling_content()
    print(f"   Quote: {dispatch.card_quote}")

    print(f"2. Rendering 1080x1350 obsidian JPEG to {card_path}...")
    render_quote_card(dispatch, card_path)

    print("3. Pushing JPEG to GitHub for public HTTPS hosting...")
    public_url = push_card_to_github(card_path)
    print(f"   Public URL: {public_url}")

    print("4. Publishing to Instagram via Graph API...")
    media_id = publish_to_instagram(public_jpeg_url=public_url, caption=dispatch.instagram_caption)
    print(f"Done! Published Instagram Media ID: {media_id}")


if __name__ == "__main__":
    main()
