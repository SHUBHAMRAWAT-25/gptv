"""Checks operate on semantic regions, allowing intentional text/container nesting."""
from __future__ import annotations

from .text_measure import text_height


class LayoutValidationError(ValueError):
    pass


def _contains(outer, inner, tolerance=0.015):
    return (inner.x >= outer.x - tolerance and inner.y >= outer.y - tolerance and
            inner.right <= outer.right + tolerance and inner.bottom <= outer.bottom + tolerance)


def _intersects(a, b):
    return min(a.right, b.right) - max(a.x, b.x) > 0.02 and min(a.bottom, b.bottom) - max(a.y, b.y) > 0.02


def validate_plan(plan):
    errors = []
    containers = {e.key: e.box for e in plan.elements if e.kind in {"rounded", "trapezoid"}}
    for element in plan.elements:
        box = element.box
        if box.w <= 0 or box.h <= 0:
            errors.append(f"{element.key}: nonpositive dimensions")
        region = plan.header if element.key == "title" else plan.body
        if not _contains(region, box):
            errors.append(f"{element.key}: outside its allocated region or footer clearance")
        if element.parent and element.parent in containers and not _contains(containers[element.parent], box):
            errors.append(f"{element.key}: outside its container")
        if element.text and element.style and element.kind == "text":
            if text_height(element.text, box.w, element.style) > box.h + 0.015:
                errors.append(f"{element.key}: text does not fit")
    text_elements = [e for e in plan.elements if e.kind == "text" and e.text.strip()]
    for i, a in enumerate(text_elements):
        for b in text_elements[i + 1:]:
            if _intersects(a.box, b.box):
                errors.append(f"{a.key} overlaps {b.key}")
    # Check external text against diagram/card containers as well, not just text/text.
    for element in text_elements:
        for key, box in containers.items():
            if element.parent != key and _intersects(element.box, box):
                errors.append(f"{element.key} intersects unrelated container {key}")
    if errors:
        raise LayoutValidationError("; ".join(errors))
    return []


def validate_rendered_plan(slide, plan):
    from .layout_engine import Rect
    expected = {"apex-layout:" + e.key: e for e in plan.elements if e.kind != "image"}
    emitted = {shape.name: shape for shape in slide.shapes if shape.name in expected}
    if set(expected) != set(emitted):
        raise LayoutValidationError("The renderer did not emit every planned element")
    for name, element in expected.items():
        shape = emitted[name]
        actual = Rect(*(v / 914400 for v in (shape.left, shape.top, shape.width, shape.height)))
        if not _contains(element.box, actual, 0.001) or not _contains(actual, element.box, 0.001):
            raise LayoutValidationError(f"Rendered geometry differs from plan: {element.key}")
        if element.kind == "text" and shape.text != element.text:
            raise LayoutValidationError(f"The renderer changed or truncated text: {element.key}")
