"""
Shared helpers for all bank taggers.

Extracts the boilerplate that every tagger duplicates:
  - OCR gate (AUTO / FORCE / SKIP)
  - Page scale computation (OCR doc vs original doc)
  - Temp OCR file cleanup
  - Word-to-line grouping with configurable tolerance
"""

import os
import ocr_utils

# ── OCR gate ──────────────────────────────────────────────────────────

def apply_ocr_gate(filename, ocr_mode="AUTO"):
    """
    Applies the OCR preprocessing step based on the requested mode.

    Returns:
        (work_path, original_path) — work_path may differ from original_path
        if OCR produced a new file.
    """
    original_path = filename
    work_path = filename

    if ocr_mode == "FORCE":
        ocr_result = ocr_utils.force_ocr(filename)
        if ocr_result:
            work_path = ocr_result
    elif ocr_mode == "AUTO":
        if not ocr_utils.has_readable_text(filename):
            ocr_result = ocr_utils.force_ocr(filename)
            if ocr_result:
                work_path = ocr_result
    # SKIP: do nothing

    return work_path, original_path


# ── Document helpers ──────────────────────────────────────────────────

def get_page_scale(doc_page, orig_page):
    """
    Computes the scale factors between the working doc page (possibly OCR'd)
    and the original PDF page.

    Returns:
        (scale_x, scale_y)
    """
    scale_x = orig_page.rect.width / doc_page.rect.width if doc_page.rect.width else 1.0
    scale_y = orig_page.rect.height / doc_page.rect.height if doc_page.rect.height else 1.0
    return scale_x, scale_y


# ── Cleanup ───────────────────────────────────────────────────────────

def cleanup_ocr_file(work_path, original_path):
    """Removes the temporary OCR file if one was created."""
    if work_path != original_path and os.path.exists(work_path):
        try:
            os.remove(work_path)
        except OSError:
            pass


# ── Line grouping ─────────────────────────────────────────────────────

def group_words_into_lines(words, tolerance=10, use_midpoint=False):
    """
    Groups word tuples into lines based on vertical proximity.

    Args:
        words: List of fitz word tuples (x0, y0, x1, y1, text, ...).
        tolerance: Max pixel distance to consider words on the same line.
        use_midpoint: If True, uses vertical midpoint ((y0+y1)/2) for grouping.
                      If False, uses top edge (y0), rounded to nearest int.

    Returns:
        dict: {y_key: [word, ...]} sorted by y_key.
    """
    lines = {}
    for w in words:
        y_val = (w[1] + w[3]) / 2 if use_midpoint else round(w[1])
        matched_y = None
        for existing_y in lines:
            if abs(existing_y - y_val) < tolerance:
                matched_y = existing_y
                break
        if matched_y is not None:
            lines[matched_y].append(w)
        else:
            lines[y_val] = [w]
    return dict(sorted(lines.items()))
