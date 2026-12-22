
"""Choose reproducible compositions without changing a slide's content schema.

Only implemented renderer variants are enabled. The measured layout engine
supports these compositions for classic themes and NSE Indigo.
"""

from typing import Any, Dict, List

VARIANT_REGISTRY = {
    "executive_summary": ["numbered_insights", "vertical_insights"],
    "three_column_cards": ["equal_cards", "stacked_insights"],
}

# Which visual compositions are preferred by each theme
THEME_VARIANTS = {
    "nse_indigo": {
        layout: list(variants) for layout, variants in VARIANT_REGISTRY.items()
    },
}

def get_variants(layout: str, theme: str) -> List[str]:
    return list(THEME_VARIANTS.get(theme, {}).get(layout, VARIANT_REGISTRY.get(layout, [])))


def assign_variants(
    slides: List[Dict[str, Any]],
    theme: str,
    seed: int = 0,
) -> List[Dict[str, Any]]:

    result = []
    previous = []
    usage_counts = {}

    for i, original in enumerate(slides):
        slide = dict(original)
        layout = str(slide.get("layout", ""))

        # Preserve existing variant during edits
        if slide.get("layout_variant"):
            variant = slide["layout_variant"]
        else:
            candidates = get_variants(layout, theme)

            if not candidates:
                result.append(slide)
                continue

            # Avoid recently used compositions
            available = [
                v for v in candidates
                if v not in previous[-2:]
            ]

            if not available:
                available = candidates

            # Dense explanations benefit from the wider supporting-text column.
            cards = [c for c in (slide.get("cards") or []) if isinstance(c, dict)]
            dense = any(len(str(c.get("body") or c.get("description") or "")) > 220 for c in cards)
            stacked = {"vertical_insights", "stacked_insights"}
            # Balance usage, favor readable geometry, then break ties by seed.
            variant = min(
                available,
                key=lambda v: (
                    usage_counts.get(v, 0),
                    int(dense and v not in stacked),
                    (candidates.index(v) - seed - i) %
                    len(candidates),
                ),
            )

        slide["layout_variant"] = variant
        result.append(slide)

        previous.append(variant)
        usage_counts[variant] = (
            usage_counts.get(variant, 0) + 1
        )

    return result
