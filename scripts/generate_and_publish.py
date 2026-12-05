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
        model="gemini-3.5-flash
