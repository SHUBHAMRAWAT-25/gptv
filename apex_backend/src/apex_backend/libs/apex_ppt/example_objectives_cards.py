"""
Example usage of the objectives_cards layout.

This demonstrates how to create a slide with 6 objectives cards
matching the design shown in the second image.
"""

import sys
import os

# Add the current directory to Python path so imports work
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from state import DeckState
from renderer import render_deck
from themes import get_theme

# Create a deck with the objectives_cards layout
def create_objectives_deck():
    """Create a deck with objectives cards layout."""

    # Define the 6 objectives cards
    objectives_cards = [
        {
            "icon": "🏢",  # Vendor icon
            "headline": "Vendor & third-party rules",
            "body": "Rules for working with external AI/ML vendors and third-party tools, covering data sharing and contractual safeguards."
        },
        {
            "icon": "👥",  # Roles icon
            "headline": "Defined roles & responsibilities",
            "body": "A development team with clear roles for every use case, with participants identified from each relevant department."
        },
        {
            "icon": "👥",  # Awareness icon
            "headline": "Organisation-wide awareness",
            "body": "Builds awareness of the do's and don'ts of AI/ML across the organisation to prevent any misuse."
        },
        {
            "icon": "🛡️",  # Bias icon
            "headline": "Bias & data protection framework",
            "body": "Periodic review and control of AI/ML models for bias, breaches, and protection of sensitive data and PII."
        },
        {
            "icon": "⚠️",  # Governance icon
            "headline": "Governance & approval process",
            "body": "A defined governance and approval process for new AI/ML models, ensuring compliance with NSE's software policies."
        },
        {
            "icon": "⚖️",  # Ethical icon
            "headline": "Ethical, responsible AI/ML use",
            "body": "Clear guidelines for the ethical, responsible and accountable use of AI/ML across all use cases."
        }
    ]

    # Create the deck
    deck = DeckState(
        title="Six objectives of the AIML-AMP",
        subtitle="With implementation of the AIML-AMP, NSE meets six objectives spanning ethics, risk control, awareness, roles, governance and vendor management.",
        theme="nse_professional",  # Use NSE Professional theme with red accent
        slides=[
            {
                "layout": "title_slide",
                "action_title": "Six objectives of the AIML-AMP",
                "subtitle": "With implementation of the AIML-AMP, NSE meets six objectives spanning ethics, risk control, awareness, roles, governance and vendor management.",
                "speaker_notes": "This is the cover slide for the objectives presentation."
            },
            {
                "layout": "objectives_cards",
                "action_title": "Six objectives of the AIML-AMP",
                "subtitle": "With implementation of the AIML-AMP, NSE meets six objectives spanning ethics, risk control, awareness, roles, governance and vendor management.",
                "cards": objectives_cards,
                "speaker_notes": "These are the six key objectives of the AIML-AMP initiative."
            }
        ],
        version="1.0",
        last_action="created objectives deck"
    )

    return deck

# Render the deck to PPTX
def render_objectives_presentation():
    """Render the objectives deck to a PowerPoint file."""

    # Create the deck
    deck = create_objectives_deck()

    # Render to bytes
    pptx_bytes = render_deck(deck, footer_text="Non-Confidential")

    # Save to file
    with open("objectives_presentation.pptx", "wb") as f:
        f.write(pptx_bytes)

    print("✅ Objectives presentation created: objectives_presentation.pptx")
    print(f"📊 Deck contains {len(deck.slides)} slides")
    print(f"🎨 Theme: {deck.theme}")

if __name__ == "__main__":
    render_objectives_presentation()