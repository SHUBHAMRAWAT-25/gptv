"""Content-aware slide plans. Geometry is calculated before shapes are drawn."""
from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field

from .text_measure import TextStyle, resolve_font, text_height


class LayoutOverflow(ValueError):
    """The content cannot fit at a readable size; callers must paginate or edit it."""


@dataclass(frozen=True)
class LayoutTokens:
    card_padding: float = 0.24
    column_gap: float = 0.24
    title_body_gap: float = 0.28
    footer_top: float = 7.10
    footer_clearance: float = 0.28
    minimum_body_pt: int = 12
    line_spacing: float = 1.18


TOKENS = LayoutTokens()


@dataclass(frozen=True)
class Rect:
    x: float
    y: float
    w: float
    h: float

    @property
    def right(self): return self.x + self.w

    @property
    def bottom(self): return self.y + self.h

    def inset(self, padding):
        return Rect(self.x + padding, self.y + padding, self.w - 2 * padding, self.h - 2 * padding)


@dataclass
class Element:
    key: str
    box: Rect
    kind: str = "text"
    text: str = ""
    style: TextStyle | None = None
    color: str = "body"
    fill: str = ""
    parent: str = ""
    align: str = "left"


@dataclass
class SlidePlan:
    header: Rect
    body: Rect
    footer: Rect
    elements: list[Element] = field(default_factory=list)
    composition: str = ""
    diagnostics: list[str] = field(default_factory=list)


MANAGED_LAYOUTS = frozenset({"executive_summary", "three_column_cards", "title_bullets", "title_body",
    "image_left_text_right", "pyramid", "recommendation_card", "process_flow", "section_divider"})


def _style(theme, size=14, bold=False):
    return TextStyle(theme.title_font if bold else theme.body_font, size, bold, TOKENS.line_spacing)


def _text(plan, key, box, text, style, *, parent="", color="body", align="left"):
    plan.elements.append(Element(key, box, text=str(text or ""), style=style, parent=parent, color=color, align=align))


def _fit_style(text, region, theme, preferred=16, minimum=12, bold=False):
    for size in range(preferred, minimum - 1, -1):
        style = _style(theme, size, bold)
        if text_height(text, region.w, style) <= region.h:
            return style
    raise LayoutOverflow("Content cannot fit at the minimum readable font size. Shorten the content or use a continuation slide.")


def slide_regions(data, theme) -> SlidePlan:
    title = str(data.get("action_title") or "Presentation")
    # A narrow reserved logo column prevents long titles colliding with branding.
    header_area = Rect(0.82, 0.52, 10.3, 1.45)
    style = _fit_style(title, header_area, theme, min(theme.action_title_pt, 28), 20, True)
    header = Rect(header_area.x, header_area.y, header_area.w, text_height(title, header_area.w, style))
    top = max(1.45, header.bottom + TOKENS.title_body_gap)
    plan = SlidePlan(header, Rect(0.6, top, 12.133, TOKENS.footer_top - TOKENS.footer_clearance - top),
                     Rect(0.6, TOKENS.footer_top, 12.133, 0.35))
    _text(plan, "title", header, title, style, color="title")
    return plan


def _lead(plan, data, theme):
    text = str(data.get("lead") or data.get("subtitle") or data.get("insight") or "").strip()
    region = plan.body
    if not text:
        return region
    style = _fit_style(text, Rect(region.x, region.y, region.w, 0.85), theme, 16, 13)
    height = text_height(text, region.w - 0.36, style) + 0.24
    plan.elements.append(Element("lead-box", Rect(region.x, region.y, region.w, height), "rounded", fill="soft"))
    _text(plan, "lead", Rect(region.x + 0.18, region.y + 0.12, region.w - 0.36, height - 0.24), text, style, parent="lead-box")
    return Rect(region.x, region.y + height + 0.22, region.w, region.h - height - 0.22)


# Sparse slides: let fonts grow up to this size and cards/rows grow taller so the
# content fills the body instead of hugging the top third of the slide.
_FILL_MAX_PT = 20
_MIN_CARD_FILL = 0.6     # side-by-side cards use at least this share of the height available
_FILL_MAX_GROW = 1.0     # inches a card/row may grow beyond its measured height


def card_grid(cards, region, theme, *, numbered=True, force_columns=None, preferred=14,
              padding=TOKENS.card_padding, gap=TOKENS.column_gap, minimum_heading=16, fill=True,
              desired_columns=None):
    """All cards share measured heading/body heights and fonts, including the last row."""
    if not cards:
        return [], "empty"
    n = len(cards)
    has_headings = any(str(c.get("headline", "")).strip() for c in cards)
    word_count = sum(len(str(c.get("body", "")).split()) for c in cards) / n
    desired = min(n, 3) if word_count > 10 else min(n, 5)
    if desired_columns:
        desired = min(n, desired_columns)
    columns = [force_columns] if force_columns else list(dict.fromkeys([desired, min(n, 5), min(n, 2), 1]))
    candidates = []
    for cols in columns:
        rows = math.ceil(n / cols)
        width = (region.w - gap * (cols - 1)) / cols
        inner_width = width - 2 * padding
        if inner_width < 0.5:
            continue
        top_size = max(preferred, min(preferred + 4, _FILL_MAX_PT)) if fill else preferred
        for size in range(top_size, TOKENS.minimum_body_pt - 1, -1):
            body_style, heading_style = _style(theme, size), _style(theme, max(size + 2, minimum_heading), True)
            heading_w = inner_width - (0.52 if numbered else 0)
            body_w = inner_width - (0.52 if numbered and not has_headings else 0)
            if min(heading_w, body_w) <= 0:
                continue
            heading_h = max(text_height(c.get("headline", ""), heading_w, heading_style) for c in cards)
            if numbered and has_headings:
                heading_h = max(heading_h, 0.34)
            body_h = max(text_height(c.get("body", ""), body_w, body_style) for c in cards)
            between = min(0.13, padding * 0.6) if heading_h and body_h else 0
            height = max(0.8, 2 * padding + heading_h + between + body_h)
            total = rows * height + (rows - 1) * gap
            if total <= region.h:
                # Paragraphs in very narrow columns are harder to read even
                # when a slightly larger font technically fits vertically.
                readability = size - (max(0, 2.6 - inner_width) * 3 if word_count > 10 else 0)
                candidates.append(((readability, -abs(cols - desired), -total), cols, width, height,
                                   heading_h, body_h, body_style, heading_style, between))
                break
    if not candidates:
        raise LayoutOverflow(f"{n} cards cannot fit in the slide body at 12pt or larger. Split the cards across slides.")
    _, cols, width, height, heading_h, body_h, body_style, heading_style, between = max(candidates, key=lambda c: c[0])
    inner_width = width - 2 * padding
    natural = height
    if fill:
        rows = math.ceil(n / cols)
        room = (region.h - (rows - 1) * gap) / rows
        # Side-by-side cards stay close to their content; stacked rows may fill the body.
        height = max(height, min(room, height + (_FILL_MAX_GROW if cols == 1 else 0.2)))
        if cols > 1:
            height = max(height, room * _MIN_CARD_FILL)
    elements = []
    for i, card in enumerate(cards):
        row, col = divmod(i, cols)
        row_count = min(cols, n - row * cols)
        x = region.x + (region.w - (row_count * width + (row_count - 1) * gap)) / 2 + col * (width + gap)
        y = region.y + row * (height + gap)
        parent = f"card-{i}"
        elements.append(Element(parent, Rect(x, y, width, height), "rounded", fill="soft"))
        cursor = y + padding
        if height > natural:
            # Centre the content in the taller card.
            cursor += (height - natural) / 2
        if numbered:
            elements.append(Element(f"badge-{i}", Rect(x + padding, cursor, 0.34, 0.34), "circle", str(i + 1), _style(theme, 12, True), "on_accent", "accent", parent))
        if heading_h:
            offset = 0.52 if numbered else 0
            elements.append(Element(f"heading-{i}", Rect(x + padding + offset, cursor, inner_width - offset, heading_h), text=card.get("headline", ""), style=heading_style, color="title", parent=parent))
            cursor += heading_h + between
        if body_h:
            offset = 0.52 if numbered and not has_headings else 0
            elements.append(Element(f"body-{i}", Rect(x + padding + offset, cursor, inner_width - offset, body_h), text=card.get("body", ""), style=body_style, parent=parent))
    return elements, f"cards-{cols}-columns"


def insight_rows(cards, region, theme):
    gap = 0.18
    for size in range(18, 11, -1):
        heading, body = _style(theme, size, True), _style(theme, size)
        heads = [text_height(c.get("headline", ""), 3.0, heading) for c in cards]
        bodies = [text_height(c.get("body", ""), region.w - 4.15, body) for c in cards]
        row_h = max(0.7, max([max(h, b) for h, b in zip(heads, bodies)], default=0) + 0.32)
        if len(cards) * row_h + max(0, len(cards) - 1) * gap > region.h:
            continue
        # Sparse content: rows grow (bounded) to use the body height; text is
        # centred vertically inside each row.
        room = (region.h - max(0, len(cards) - 1) * gap) / max(1, len(cards))
        row_h = max(row_h, min(room, row_h + _FILL_MAX_GROW))
        elements = []
        for i, card in enumerate(cards):
            y = region.y + i * (row_h + gap)
            parent = f"row-{i}"
            inner = row_h - 0.32
            elements.append(Element(parent, Rect(region.x, y, region.w, row_h), "rounded", fill="soft"))
            elements.append(Element(f"number-{i}", Rect(region.x + 0.16, y + (row_h - 0.36) / 2, 0.36, 0.36), "circle", str(i + 1), _style(theme, 12, True), "on_accent", "accent", parent))
            hy = y + 0.16 + max(0.0, (inner - heads[i]) / 2)
            by = y + 0.16 + max(0.0, (inner - bodies[i]) / 2)
            elements.append(Element(f"heading-{i}", Rect(region.x + 0.72, hy, 3.0, max(0.05, min(inner, heads[i] + 0.01))), text=card.get("headline", ""), style=heading, color="title", parent=parent))
            elements.append(Element(f"body-{i}", Rect(region.x + 3.95, by, region.w - 4.15, max(0.05, min(inner, bodies[i] + 0.01))), text=card.get("body", ""), style=body, parent=parent))
        return elements, "insight-rows"
    raise LayoutOverflow("Insight rows cannot fit at 12pt. Split the slide.")


def _pyramid(plan, data, theme):
    tiers = data.get("pyramid") or []
    if not tiers:
        return
    region = plan.body
    diagram_w, gap = region.w * 0.46, 0.4
    description_w = region.w - diagram_w - gap
    for size in range(16, 11, -1):
        style, heading = _style(theme, size), _style(theme, size, True)
        widths = [diagram_w * (0.48 + 0.52 * (i + 1) / len(tiers)) for i in range(len(tiers))]
        row_h = max(max(text_height(t.get("label", ""), w * 0.50, heading),
                        text_height(t.get("description", ""), description_w - 0.2, style))
                    for t, w in zip(tiers, widths)) + 0.26
        row_h = max(0.9, row_h)
        if len(tiers) * row_h + (len(tiers) - 1) * 0.12 <= region.h:
            break
    else:
        raise LayoutOverflow("Pyramid descriptions need a continuation slide at readable font sizes.")
    for i, (tier, width) in enumerate(zip(tiers, widths)):
        y = region.y + i * (row_h + 0.12)
        x = region.x + (diagram_w - width) / 2
        parent = f"tier-{i}"
        plan.elements.append(Element(parent, Rect(x, y, width, row_h), "trapezoid", fill="accent"))
        _text(plan, f"tier-label-{i}", Rect(x + width * 0.25, y + 0.13, width * 0.50, row_h - 0.26),
              tier.get("label", ""), heading, parent=parent, color="on_accent", align="center")
        _text(plan, f"tier-description-{i}", Rect(region.x + diagram_w + gap, y + 0.13, description_w - 0.2, row_h - 0.26), tier.get("description", ""), style)
    plan.composition = "pyramid-with-description-column"


def _recommendation(plan, data, theme):
    rec = data.get("recommendation") or {}
    headline = str(rec.get("headline") or "")
    rationale = str(rec.get("rationale") or "")
    steps = rec.get("next_steps") or []
    region = plan.body
    for size in range(16, 11, -1):
        body, heading = _style(theme, size), _style(theme, size + 3, True)
        head_h = text_height(headline, region.w - 0.4, heading) + 0.3 if headline else 0
        rationale_h = text_height(rationale, region.w, body)
        steps_heading_h = text_height("Next steps", region.w, heading) if steps else 0
        steps_h = [max(0.36, text_height(str(s), region.w - 0.64, body)) for s in steps]
        total = head_h + (0.22 if headline and rationale else 0) + rationale_h
        total += (0.28 + steps_heading_h + 0.16 + sum(steps_h) + max(0, len(steps) - 1) * 0.13) if steps else 0
        if total <= region.h:
            break
    else:
        raise LayoutOverflow("Recommendation and next steps cannot fit above the footer. Use a continuation slide.")
    y = region.y
    if headline:
        plan.elements.append(Element("decision", Rect(region.x, y, region.w, head_h), "rounded", fill="accent"))
        _text(plan, "decision-text", Rect(region.x + 0.2, y + 0.15, region.w - 0.4, head_h - 0.3), headline, heading, parent="decision", color="on_accent")
        y += head_h + (0.22 if rationale else 0)
    if rationale:
        _text(plan, "rationale", Rect(region.x, y, region.w, rationale_h), rationale, body)
        y += rationale_h
    if steps:
        y += 0.28
        _text(plan, "steps-heading", Rect(region.x, y, region.w, steps_heading_h), "Next steps", heading, color="title")
        y += steps_heading_h + 0.16
        for i, (step, height) in enumerate(zip(steps, steps_h)):
            plan.elements.append(Element(f"step-number-{i}", Rect(region.x, y, 0.34, 0.34), "circle", str(i + 1), _style(theme, 12, True), "on_accent", "accent"))
            _text(plan, f"step-{i}", Rect(region.x + 0.54, y, region.w - 0.64, height), step, body)
            y += height + 0.13
    plan.composition = "decision-and-measured-next-steps"


def _diagram(plan, data, theme):
    region = plan.body
    visual = data.get("visual") or {}
    nodes = visual.get("nodes", []) if isinstance(visual, dict) else []
    title = str(visual.get("title") or "") if isinstance(visual, dict) else ""
    left_w, gap = region.w * 0.46, 0.38
    right_w = region.w - left_w - gap
    label_style = _style(theme, 16, True)
    title_h = text_height(title, left_w, label_style)
    if title:
        _text(plan, "visual-title", Rect(region.x, region.y, left_w, title_h), title, label_style, color="title")
    top = region.y + (title_h + 0.18 if title else 0)
    height = region.bottom - top
    image_ref = data.get("image_ref")
    if not nodes and image_ref:
        plan.elements.append(Element("image", Rect(region.x, top, left_w, height), "image", str(image_ref)))
    else:
        cards = [{"headline": str(n.get("label") or ""), "body": str(n.get("description") or "")} for n in nodes if isinstance(n, dict)]
        elements, _ = card_grid(cards, Rect(region.x, top, left_w, height), theme,
                                numbered=False, force_columns=1, preferred=13,
                                padding=0.12, gap=0.14, minimum_heading=14, fill=False)
        # Namespace containers so left diagrams and right findings stay independent.
        for element in elements:
            element.key = "visual-" + element.key
            if element.parent:
                element.parent = "visual-" + element.parent
        plan.elements.extend(elements)
    bullets = [str(b) for b in data.get("bullets", [])]
    text = "\n".join(f"• {bullet}" for bullet in bullets)
    box = Rect(region.x + left_w + gap, top, right_w, height)
    style = _fit_style(text, box, theme, 16, 12)
    _text(plan, "supporting-evidence", Rect(box.x, box.y, box.w, text_height(text, box.w, style)), text, style)
    plan.composition = "aligned-diagram-and-evidence"


def _balance_vertically(plan):
    """Centre the title and content together, keeping the gap between them unchanged."""
    free = plan.body.bottom - max((e.box.bottom for e in plan.elements), default=plan.body.bottom)
    shift = max(0.0, free) / 2
    for e in plan.elements:
        e.box = Rect(e.box.x, e.box.y + shift, e.box.w, e.box.h)
    plan.header = Rect(plan.header.x, plan.header.y + shift, plan.header.w, plan.header.h)
    plan.body = Rect(plan.body.x, plan.body.y + shift, plan.body.w, plan.body.h - shift)


def plan_slide(data, theme) -> SlidePlan:
    plan = slide_regions(data, theme)
    layout = data.get("layout")
    if layout in ("executive_summary", "three_column_cards"):
        cards = [{"headline": str(c.get("headline") or c.get("title") or ""),
                  "body": str(c.get("body") or c.get("description") or "")} for c in data.get("cards", []) if isinstance(c, dict)]
        region = _lead(plan, data, theme)
        if data.get("layout_variant") in ("vertical_insights", "stacked_insights"):
            try:
                elements, composition = insight_rows(cards, region, theme)
            except LayoutOverflow:
                elements, composition = card_grid(cards, region, theme)
        else:
            elements, composition = card_grid(cards, region, theme)
        plan.elements.extend(elements)
        _balance_vertically(plan)
        plan.composition = composition
    elif layout == "title_bullets":
        bullets = [str(b) for b in data.get("bullets", []) if str(b).strip()]
        cards = [{"headline": "", "body": b} for b in bullets]
        # A few findings read best as full-width stacked rows that fill the body;
        # side-by-side columns left the lower half of the slide empty.
        plan.elements.extend(card_grid(cards, plan.body, theme, preferred=16,
                                       desired_columns=1 if len(cards) <= 4 else None)[0])
        plan.composition = "numbered-findings"
    elif layout == "title_body":
        text = str(data.get("body_text") or "")
        box = Rect(plan.body.x + 0.26, plan.body.y + 0.2, plan.body.w - 0.52, plan.body.h - 0.4)
        style = _fit_style(text, box, theme, 19, 13)
        height = text_height(text, box.w, style)
        plan.elements.append(Element("narrative-panel", Rect(plan.body.x, plan.body.y, plan.body.w, height + 0.4), "rounded", fill="soft"))
        _text(plan, "narrative", Rect(box.x, box.y, box.w, height), text, style, parent="narrative-panel")
        plan.composition = "narrative-panel"
    elif layout == "pyramid":
        _pyramid(plan, data, theme)
    elif layout == "recommendation_card":
        _recommendation(plan, data, theme)
    elif layout == "image_left_text_right":
        _diagram(plan, data, theme)
    elif layout == "process_flow":
        cards = [{"headline": str(s.get("title") or ""), "body": str(s.get("description") or "")} for s in data.get("steps", [])]
        elements = card_grid(cards, plan.body, theme, preferred=15)[0]
        plan.elements.extend(elements)
        _balance_vertically(plan)
        boxes = [e.box for e in elements if e.kind == "rounded"]
        for i, (left, right) in enumerate(zip(boxes, boxes[1:])):
            if abs(left.y - right.y) < 0.01:
                plan.elements.append(Element(f"process-arrow-{i}", Rect(left.right + 0.03, left.y + left.h / 2 - 0.07, 0.18, 0.14), "arrow", fill="accent"))
        plan.composition = "numbered-process-stages"
    elif layout == "section_divider":
        # Section breaks use a compact light composition, distinct from covers.
        plan.elements.append(Element("section-marker", Rect(plan.body.x, plan.body.y + 0.2, 0.9, 0.9), "circle", str(data.get("section_number") or data.get("index") or "•"), _style(theme, 23, True), "on_accent", "accent"))
        text = str(data.get("subtitle") or "Section overview")
        style = _fit_style(text, Rect(plan.body.x + 1.2, plan.body.y + 0.2, plan.body.w - 1.2, 1.0), theme, 22, 16)
        _text(plan, "section-label", Rect(plan.body.x + 1.2, plan.body.y + 0.2, plan.body.w - 1.2, text_height(text, plan.body.w - 1.2, style)), text, style, color="title")
        plan.composition = "section-introduction"
    else:
        raise ValueError(f"No adaptive layout for {layout}")
    from .layout_checks import validate_plan
    validate_plan(plan)
    for element in plan.elements:
        if element.style:
            actual, _ = resolve_font(element.style.font, element.style.bold)
            message = f"Font fallback: {element.style.font} -> {actual}"
            if actual != element.style.font and message not in plan.diagnostics:
                plan.diagnostics.append(message)
    return plan


def _continuation_title(data):
    title = str(data.get("action_title") or "")
    return title if title.endswith(" (continued)") else title + " (continued)"


def _split_list(data, theme, key):
    items = data.get(key)
    if not isinstance(items, list) or len(items) < 2:
        return None
    midpoint = math.ceil(len(items) / 2)
    first, second = copy.deepcopy(data), copy.deepcopy(data)
    first[key], second[key] = items[:midpoint], items[midpoint:]
    second["action_title"] = _continuation_title(second)
    return paginate_slide(first, theme) + paginate_slide(second, theme)


def _split_nested(data, theme, parent_key, child_key):
    parent = data.get(parent_key)
    items = parent.get(child_key) if isinstance(parent, dict) else None
    if not isinstance(items, list) or len(items) < 2:
        return None
    midpoint = math.ceil(len(items) / 2)

    def cut(part):
        clone = copy.deepcopy(data)
        clone[parent_key][child_key] = part
        return clone

    first, second = cut(items[:midpoint]), cut(items[midpoint:])
    second["action_title"] = _continuation_title(second)
    return paginate_slide(first, theme) + paginate_slide(second, theme)


def _try_split(data, theme):
    layout = data.get("layout")
    if layout == "recommendation_card":
        return _split_nested(data, theme, "recommendation", "next_steps")
    if layout == "image_left_text_right" and isinstance(data.get("visual"), dict):
        nodes = data["visual"].get("nodes")
        if isinstance(nodes, list) and len(nodes) >= 2:
            return _split_nested(data, theme, "visual", "nodes")
    key = {
        "executive_summary": "cards",
        "three_column_cards": "cards",
        "process_flow": "steps",
        "pyramid": "pyramid",
        "title_bullets": "bullets",
    }.get(layout, "bullets")
    return _split_list(data, theme, key)


def _text_slots(value, path=()):
    if isinstance(value, dict):
        for key, child in value.items():
            if key == "layout":
                continue
            yield from _text_slots(child, path + (key,))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _text_slots(child, path + (index,))
    elif isinstance(value, str) and value.strip():
        yield path, value


def _write_path(value, path, text):
    for key in path[:-1]:
        value = value[key]
    value[path[-1]] = text


def _shrink_to_fit(data, theme):
    """Last resort when one block still overflows after the list is split."""
    candidate = copy.deepcopy(data)
    preferred = {"body", "description", "rationale", "subtitle", "lead", "insight", "body_text"}
    for _ in range(20):
        try:
            plan_slide(candidate, theme)
            return candidate
        except LayoutOverflow:
            slots = list(_text_slots(candidate))
            bodyish = [slot for slot in slots if str(slot[0][-1]) in preferred]
            pool = bodyish or slots
            if not pool:
                return None
            path, text = max(pool, key=lambda slot: len(slot[1]))
            words = text.split()
            if len(words) < 6:
                if pool is bodyish and slots:
                    path, text = max(slots, key=lambda slot: len(slot[1]))
                    words = text.split()
                if len(words) < 6:
                    return None
            _write_path(candidate, path, " ".join(words[: max(6, int(len(words) * 0.7))]))
    return None


def paginate_slide(data, theme):
    """Split a slide that cannot fit, keeping every item when the list can be divided."""
    try:
        plan_slide(data, theme)
        return [copy.deepcopy(data)]
    except LayoutOverflow:
        pages = _try_split(data, theme)
        if pages is not None:
            return pages
        shrunk = _shrink_to_fit(data, theme)
        if shrunk is None:
            raise
        return [shrunk]


def fit_overflowing_slides(slides, theme):
    """Split slides that cannot fit at a readable size. Returns (slides, extra_count)."""
    fitted = []
    added = 0
    for index, data in enumerate(slides, 1):
        if not isinstance(data, dict) or data.get("layout") not in MANAGED_LAYOUTS:
            fitted.append(data)
            continue
        try:
            pages = paginate_slide(data, theme)
        except LayoutOverflow as exc:
            raise LayoutOverflow(f"Slide {index}: {exc}") from exc
        added += max(0, len(pages) - 1)
        fitted.extend(pages)
    for index, slide in enumerate(fitted, 1):
        if isinstance(slide, dict):
            slide["index"] = index
    return fitted, added


def preflight_slides(slides, theme):
    """Return JSON-safe diagnostics without changing the source slide dictionaries."""
    report = []
    for index, data in enumerate(slides, 1):
        if data.get("layout") not in MANAGED_LAYOUTS:
            continue
        try:
            plan = plan_slide(data, theme)
        except LayoutOverflow as exc:
            raise LayoutOverflow(f"Slide {index}: {exc}") from exc
        report.append({"slide": index, "layout": data.get("layout"), "composition": plan.composition,
                       "checks": "passed", "elements": len(plan.elements), "diagnostics": plan.diagnostics})
    return report
