"""Unit tests for base_tagger.py — the shared helpers used by every bank tagger."""
from unittest.mock import patch


import base_tagger


# ── apply_ocr_gate ────────────────────────────────────────────────────

class TestApplyOcrGate:
    def test_skip_returns_original_untouched(self):
        with patch("base_tagger.ocr_utils") as ocr:
            work, orig = base_tagger.apply_ocr_gate("in.pdf", ocr_mode="SKIP")
            assert work == "in.pdf"
            assert orig == "in.pdf"
            ocr.force_ocr.assert_not_called()
            ocr.has_readable_text.assert_not_called()

    def test_force_runs_ocr_even_if_readable(self):
        with patch("base_tagger.ocr_utils") as ocr:
            ocr.force_ocr.return_value = "ocr.pdf"
            work, orig = base_tagger.apply_ocr_gate("in.pdf", ocr_mode="FORCE")
            assert work == "ocr.pdf"
            assert orig == "in.pdf"
            ocr.force_ocr.assert_called_once_with("in.pdf")
            ocr.has_readable_text.assert_not_called()

    def test_force_falls_back_to_original_if_ocr_returns_none(self):
        with patch("base_tagger.ocr_utils") as ocr:
            ocr.force_ocr.return_value = None
            work, orig = base_tagger.apply_ocr_gate("in.pdf", ocr_mode="FORCE")
            assert work == "in.pdf"
            assert orig == "in.pdf"

    def test_auto_skips_ocr_when_text_is_readable(self):
        with patch("base_tagger.ocr_utils") as ocr:
            ocr.has_readable_text.return_value = True
            work, orig = base_tagger.apply_ocr_gate("in.pdf", ocr_mode="AUTO")
            assert work == "in.pdf"
            assert orig == "in.pdf"
            ocr.force_ocr.assert_not_called()

    def test_auto_runs_ocr_when_text_not_readable(self):
        with patch("base_tagger.ocr_utils") as ocr:
            ocr.has_readable_text.return_value = False
            ocr.force_ocr.return_value = "ocr.pdf"
            work, orig = base_tagger.apply_ocr_gate("in.pdf", ocr_mode="AUTO")
            assert work == "ocr.pdf"
            assert orig == "in.pdf"
            ocr.force_ocr.assert_called_once_with("in.pdf")

    def test_default_mode_is_auto(self):
        with patch("base_tagger.ocr_utils") as ocr:
            ocr.has_readable_text.return_value = True
            base_tagger.apply_ocr_gate("in.pdf")
            ocr.has_readable_text.assert_called_once()


# ── get_page_scale ────────────────────────────────────────────────────

class _Rect:
    def __init__(self, w, h):
        self.width = w
        self.height = h


class _FakePage:
    def __init__(self, w, h):
        self.rect = _Rect(w, h)


class TestGetPageScale:
    def test_equal_dimensions_yield_1_1(self):
        page = _FakePage(612, 792)
        orig = _FakePage(612, 792)
        sx, sy = base_tagger.get_page_scale(page, orig)
        assert sx == 1.0
        assert sy == 1.0

    def test_scaled_down_doc_yields_scale_above_1(self):
        page = _FakePage(306, 396)   # half-size OCR render
        orig = _FakePage(612, 792)
        sx, sy = base_tagger.get_page_scale(page, orig)
        assert sx == 2.0
        assert sy == 2.0

    def test_zero_width_falls_back_to_1(self):
        page = _FakePage(0, 0)
        orig = _FakePage(612, 792)
        sx, sy = base_tagger.get_page_scale(page, orig)
        assert sx == 1.0
        assert sy == 1.0


# ── cleanup_ocr_file ──────────────────────────────────────────────────

class TestCleanupOcrFile:
    def test_removes_tempfile_when_paths_differ(self, tmp_path):
        work = tmp_path / "ocr.pdf"
        work.write_bytes(b"%PDF-")
        orig = str(tmp_path / "orig.pdf")
        base_tagger.cleanup_ocr_file(str(work), orig)
        assert not work.exists()

    def test_noop_when_paths_match(self, tmp_path):
        p = tmp_path / "same.pdf"
        p.write_bytes(b"%PDF-")
        base_tagger.cleanup_ocr_file(str(p), str(p))
        assert p.exists()

    def test_silent_when_file_already_gone(self, tmp_path):
        work = str(tmp_path / "missing.pdf")
        orig = str(tmp_path / "orig.pdf")
        base_tagger.cleanup_ocr_file(work, orig)  # must not raise

    def test_silent_on_oserror(self, tmp_path):
        work = tmp_path / "ocr.pdf"
        work.write_bytes(b"%PDF-")
        orig = str(tmp_path / "orig.pdf")
        with patch("base_tagger.os.remove", side_effect=OSError("locked")):
            base_tagger.cleanup_ocr_file(str(work), orig)  # must not raise


# ── group_words_into_lines ────────────────────────────────────────────

def _w(x0, y0, x1, y1, text):
    """Build a minimal fitz-style word tuple."""
    return (x0, y0, x1, y1, text)


class TestGroupWordsIntoLines:
    def test_empty_input(self):
        assert base_tagger.group_words_into_lines([]) == {}

    def test_returns_sorted_dict(self):
        words = [_w(0, 100, 10, 110, "c"), _w(0, 50, 10, 60, "a"), _w(0, 75, 10, 85, "b")]
        result = base_tagger.group_words_into_lines(words, tolerance=3)
        assert list(result.keys()) == sorted(result.keys())

    def test_top_edge_grouping_uses_round_y0(self):
        # Two words with y0=100.2 and y0=100.4 round to same int, group even at tolerance=1
        words = [_w(0, 100.2, 10, 110, "a"), _w(20, 100.4, 30, 110, "b")]
        result = base_tagger.group_words_into_lines(words, tolerance=1)
        assert len(result) == 1
        assert len(next(iter(result.values()))) == 2

    def test_midpoint_grouping(self):
        # Midpoints: (100+110)/2=105 and (104+114)/2=109 — distance 4, groups at tol=5
        words = [_w(0, 100, 10, 110, "a"), _w(20, 104, 30, 114, "b")]
        grouped = base_tagger.group_words_into_lines(words, tolerance=5, use_midpoint=True)
        assert len(grouped) == 1
        not_grouped = base_tagger.group_words_into_lines(words, tolerance=3, use_midpoint=True)
        assert len(not_grouped) == 2

    def test_tolerance_boundary_is_strict_less_than(self):
        # y-keys round to 100 and 110 — difference = 10, tolerance=10 should NOT group (strict <)
        words = [_w(0, 100, 10, 110, "a"), _w(20, 110, 30, 120, "b")]
        result = base_tagger.group_words_into_lines(words, tolerance=10)
        assert len(result) == 2

    def test_tolerance_5_top_edge_semantics(self):
        # One bank layout uses round(y0) with tol=5. Words at y0=100 and y0=104 group; y0=100 and y0=106 don't.
        close = [_w(0, 100, 10, 110, "a"), _w(20, 104, 30, 114, "b")]
        far = [_w(0, 100, 10, 110, "a"), _w(20, 106, 30, 116, "b")]
        assert len(base_tagger.group_words_into_lines(close, tolerance=5)) == 1
        assert len(base_tagger.group_words_into_lines(far, tolerance=5)) == 2

    def test_tolerance_4_midpoint_semantics(self):
        # Another bank layout uses midpoint with tol=4. Midpoints 100 and 103 group; 100 and 104 don't.
        close = [_w(0, 95, 10, 105, "a"), _w(0, 98, 10, 108, "b")]
        far = [_w(0, 95, 10, 105, "a"), _w(0, 99, 10, 109, "b")]
        assert len(base_tagger.group_words_into_lines(close, tolerance=4, use_midpoint=True)) == 1
        assert len(base_tagger.group_words_into_lines(far, tolerance=4, use_midpoint=True)) == 2
