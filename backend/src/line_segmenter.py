import numpy as np
from PIL import Image
from scipy import ndimage as ndi


def bands(active):
    edges = np.flatnonzero(np.diff(np.r_[False, active, False]))
    return list(zip(edges[::2], edges[1::2]))


def _estimate_skew_angle(gray: np.ndarray, max_angle: float = 4.5) -> float:
    """Estimate small tilt angle in [-max_angle, +max_angle] using PIL rotation so signs always agree."""
    h, w = gray.shape
    scale = min(1.0, 400.0 / max(w, 1))
    pil_small = Image.fromarray(gray.astype(np.uint8))
    if scale < 1.0:
        pil_small = pil_small.resize((max(64, round(w * scale)), max(32, round(h * scale))), Image.Resampling.BILINEAR)
    small = np.asarray(pil_small, dtype=np.float32)
    bg = ndi.uniform_filter1d(small, size=max(11, small.shape[1] // 20), axis=1)
    ink = np.clip(bg - small - 12.0, 0.0, 255.0)
    mx = max(6, small.shape[1] // 15)
    my = max(2, small.shape[0] // 20)
    ink[:my, :] = ink[-my:, :] = 0.0
    ink[:, :mx] = ink[:, -mx:] = 0.0
    if float(ink.max()) <= 0.0:
        return 0.0

    ink_img = Image.fromarray(ink.astype(np.uint8))
    best_angle, best_score = 0.0, -1.0
    steps = max(9, round(max_angle * 4) + 1)
    for angle in np.linspace(-max_angle, max_angle, steps):
        rotated = np.asarray(
            ink_img.rotate(float(angle), resample=Image.Resampling.BILINEAR, expand=False, fillcolor=0),
            dtype=np.float32,
        )
        score = float(np.var(rotated.sum(axis=1)))
        if score > best_score:
            best_score, best_angle = score, float(angle)
    return best_angle if abs(best_angle) >= 0.4 else 0.0


def _split_tall_spans(spans, detection, counts, min_line_h: int):
    """Split spans that merge two adjacent lines (including locally tilted top/bottom bands)."""
    if not spans:
        return [(top, stop, 0.0) for top, stop in spans]
    heights = sorted(stop - top for top, stop in spans)
    median_h = heights[len(heights) // 2]
    max_single = max(min_line_h * 4, round(median_h * 1.55))
    h_img, w_img = detection.shape
    l_col, r_col = round(w_img * 0.04), round(w_img * 0.94)

    out = []
    queue = list(spans)
    while queue:
        top, stop = queue.pop(0)
        span_h = stop - top
        if span_h > max_single and span_h >= 2 * min_line_h + 8:
            # First try local deskewing of just this band (handles bowed notebook pages).
            band_det = detection[top:stop, l_col:r_col].astype(np.float32) * 255.0
            band_pil = Image.fromarray(band_det.astype(np.uint8))
            best_ang, best_counts = 0.0, counts[top:stop]
            best_var = float(np.var(best_counts))
            for ang in np.linspace(-3.5, 3.5, 15):
                rot = np.asarray(
                    band_pil.rotate(float(ang), resample=Image.Resampling.BILINEAR, expand=False, fillcolor=0),
                    dtype=np.float32,
                )
                proj = ndi.uniform_filter1d((rot > 60).sum(axis=1).astype(float), size=5)
                v = float(np.var(proj))
                if v > best_var:
                    best_var, best_ang, best_counts = v, float(ang), proj

            margin = max(min_line_h, span_h // 4)
            inner = best_counts[margin : span_h - margin]
            if inner.size >= 3:
                rel_idx = int(np.argmin(inner))
                split_rel = margin + rel_idx
                peak_above = float(best_counts[:split_rel].max()) if split_rel > 0 else 0.0
                peak_below = float(best_counts[split_rel + 1 :].max()) if span_h > split_rel + 1 else 0.0
                valley = float(inner[rel_idx])
                if min(peak_above, peak_below) > 0 and valley <= 0.65 * min(peak_above, peak_below):
                    # Check if each half still needs splitting; apply band rotation when extracting crop.
                    out.append((top, top + split_rel, best_ang))
                    out.append((top + split_rel + 1, stop, best_ang))
                    continue
        out.append((top, stop, 0.0))
    return sorted(out, key=lambda item: item[0])


def segment_improved(image):
    """Detect horizontal lines of handwriting on a ruled scan while preserving +, -, =, and x.

    Memory-aware: downscale aggressively before any numpy conversion so scanned
    pages never exhaust RAM on low-memory hosts. On MemoryError returns [] so the
    caller can fall back gracefully instead of crashing the whole submission.
    """
    image = image.convert("RGB")
    if image.width > 1600:
        image = image.resize((1600, round(1600 * image.height / image.width)), Image.Resampling.LANCZOS)
    # Extra safety for very large / high-DPI pages on memory-constrained hosts.
    if image.width > 1000:
        image = image.resize((1000, round(1000 * image.height / image.width)), Image.Resampling.LANCZOS)

    try:
        gray0 = np.asarray(image.convert("L"), dtype=np.float32)
    except MemoryError:
        return []
    angle = _estimate_skew_angle(gray0)
    if angle != 0.0:
        image = image.rotate(angle, resample=Image.Resampling.BICUBIC, expand=False, fillcolor=(255, 255, 255))

    try:
        rgb = np.asarray(image, dtype=np.float32)
    except MemoryError:
        return []
    height, width = rgb.shape[:2]
    edge_x = max(14, round(width * 0.015))
    edge_y = max(8, round(height * 0.01))
    gray = np.asarray(image.convert("L"), dtype=np.float32)

    background = ndi.uniform_filter1d(gray, size=max(15, width // 25), axis=1)
    contrast = background - gray
    blue = rgb[:, :, 2] - np.minimum(rgb[:, :, 0], rgb[:, :, 1])
    blue -= ndi.uniform_filter1d(blue, size=max(15, width // 25), axis=1)
    signal = np.maximum(contrast, 1.35 * blue)

    ink = signal >= 17
    # Faint/neutral gray notebook ruling only: never erase strong blue ink strokes like '=' or '-' sitting on a rule!
    rule_cand = ink & (blue < 9.0) & (contrast < 42.0)
    horizontal = ndi.binary_opening(rule_cand, structure=np.ones((1, max(45, width // 28)), bool))
    vertical = ndi.binary_opening(ink & (blue < 9.0), structure=np.ones((max(24, width // 25), 1), bool))
    col_margin = (ink & (blue < 10.0)).sum(axis=0) > height * 0.28
    col_margin = ndi.binary_dilation(col_margin, iterations=3)
    rules_global = horizontal | vertical | col_margin[np.newaxis, :]

    ink_clean = ink & ~rules_global
    ink_clean[:, :edge_x] = ink_clean[:, width - max(edge_x, round(width * 0.052)) :] = False
    ink_clean[:edge_y, :] = ink_clean[height - edge_y :, :] = False

    labels, _ = ndi.label(ink_clean, structure=np.ones((3, 3), bool))
    detection = np.zeros_like(ink_clean)
    for obj in ndi.find_objects(labels):
        if obj is None:
            continue
        y, x = obj
        h, w = y.stop - y.start, x.stop - x.start
        if 6 <= h <= width * 0.055 and 3 <= w <= 6 * h and h <= 6 * w:
            detection[obj] |= ink_clean[obj]

    counts = ndi.uniform_filter1d(detection[:, edge_x : width - max(edge_x, round(width * 0.05))].sum(axis=1).astype(float), size=5)
    threshold = max(5.0, float(counts.max()) * 0.14)
    active = ndi.binary_closing(counts >= threshold, structure=np.ones(3, bool))
    min_line_h = max(12, round(width * 0.011))
    raw_spans = [(top, stop) for top, stop in bands(active) if stop - top >= min_line_h]
    spans = _split_tall_spans(raw_spans, detection, counts, min_line_h)

    crops = []
    min_core_area = max(45, round(width * 0.04))
    prox_struct = np.ones((max(11, round(width * 0.01)), max(95, round(width * 0.065))), bool)
    for index, (top, stop, local_angle) in enumerate(spans):
        prior = (spans[index - 1][1] + top) // 2 if index else 0
        following = (stop + spans[index + 1][0]) // 2 if index + 1 < len(spans) else height
        pad_y = max(6, round((stop - top) * 0.22))
        y0, y1 = max(prior, top - pad_y), min(following, stop + pad_y)

        if local_angle != 0.0:
            # Rotate local band cleanly so Q1 and Answer 1 do not bleed into each other.
            center_y = (y0 + y1) / 2.0
            win_y0, win_y1 = max(0, top - 35), min(height, stop + 35)
            band_rgb = image.crop((0, win_y0, width, win_y1)).rotate(
                local_angle, resample=Image.Resampling.BICUBIC, expand=False, fillcolor=(255, 255, 255)
            )
            rel_y0 = max(0, round(y0 - win_y0))
            rel_y1 = min(band_rgb.height, round(y1 - win_y0))
            band_slice = band_rgb.crop((0, rel_y0, width, rel_y1))
            b_rgb = np.asarray(band_slice, dtype=np.float32)
            b_gray = np.asarray(band_slice.convert("L"), dtype=np.float32)
            b_bg = ndi.uniform_filter1d(b_gray, size=max(15, width // 25), axis=1)
            b_con = b_bg - b_gray
            b_blue = b_rgb[:, :, 2] - np.minimum(b_rgb[:, :, 0], b_rgb[:, :, 1])
            b_blue -= ndi.uniform_filter1d(b_blue, size=max(15, width // 25), axis=1)
            crop_src_sig = np.maximum(b_con, 1.35 * b_blue)
            b_ink = crop_src_sig >= 17
            b_h = ndi.binary_opening(b_ink & (b_blue < 9.0) & (b_con < 42.0), structure=np.ones((1, max(45, width // 28)), bool))
            b_v = ndi.binary_opening(b_ink & (b_blue < 9.0), structure=np.ones((max(24, width // 25), 1), bool))
            band_rules = b_h | b_v | col_margin[np.newaxis, :]
            band_ink = b_ink & ~band_rules
            band_ink[:, :edge_x] = band_ink[:, width - max(edge_x, round(width * 0.052)) :] = False
        else:
            crop_src_sig = signal[y0:y1]
            band_rules = rules_global[y0:y1]
            band_ink = ink_clean[y0:y1]

        band_labels, _ = ndi.label(band_ink, structure=np.ones((3, 3), bool))
        tall_chars = np.zeros(band_ink.shape, dtype=bool)
        small_strokes = np.zeros(band_ink.shape, dtype=bool)
        char_min_h = max(6, round(width * 0.005))
        for component in ndi.find_objects(band_labels):
            if component is None:
                continue
            rows, cols = component
            h, w = rows.stop - rows.start, cols.stop - cols.start
            if h >= char_min_h and 2 <= w <= 8 * h and h <= width * 0.06:
                tall_chars[component] = True
            elif 2 <= h <= max(20, round(width * 0.018)) and 2 <= w <= max(45, round(width * 0.032)):
                small_strokes[component] = True

        tall_cols = np.flatnonzero(tall_chars.any(axis=0))
        if not tall_cols.size:
            continue
        # Drop small stray horizontal streaks near the left edge that sit >30px away from text.
        col_spans = bands(tall_chars.any(axis=0))
        if len(col_spans) >= 2 and col_spans[0][1] < round(width * 0.1) and col_spans[1][0] - col_spans[0][1] >= 28:
            first_slice = tall_chars[:, col_spans[0][0] : col_spans[0][1]]
            ys_first = np.flatnonzero(first_slice.any(axis=1))
            if ys_first.size and (ys_first[-1] - ys_first[0] + 1) <= 14:
                tall_chars[:, : col_spans[0][1]] = False
                tall_cols = np.flatnonzero(tall_chars.any(axis=0))
                if not tall_cols.size:
                    continue
        near_chars = ndi.binary_dilation(tall_chars, structure=prox_struct)
        core = tall_chars | (small_strokes & near_chars)
        # Exclude stray dashes before the first character or well past the last character.
        core[:, : max(0, int(tall_cols[0]) - 10)] = False
        core[:, min(width, int(tall_cols[-1]) + 11) :] = False

        if int(core.sum()) < min_core_area:
            continue
        columns = np.flatnonzero(core.any(axis=0))
        if not columns.size:
            continue
        span_w = int(columns[-1] - columns[0] + 1)
        if span_w < max(18, round(width * 0.015)):
            continue
        mid_l, mid_r = round(width * 0.12), round(width * 0.88)
        if span_w > round(width * 0.6) and int(core[:, mid_l:mid_r].sum()) < min_core_area:
            continue

        pad_x = max(12, pad_y)
        x0, x1 = max(0, int(columns[0]) - pad_x), min(width, int(columns[-1]) + pad_x + 1)
        crop_signal = crop_src_sig[:, x0:x1].copy()
        crop_signal[band_rules[:, x0:x1]] = 0
        kept = ndi.binary_dilation(core[:, x0:x1], structure=np.ones((3, 3), bool), iterations=1)
        crop_signal[~kept] = 0
        cleaned = 255 - np.clip((crop_signal - 14) * 4.5, 0, 255)
        crop_img = Image.fromarray(cleaned.astype(np.uint8)).convert("RGB")
        padded = Image.new("RGB", (crop_img.width + 16, crop_img.height + 12), (255, 255, 255))
        padded.paste(crop_img, (8, 6))
        crops.append(padded)
    return crops


def segment_lines(image, min_line_height=14, padding=8, analysis_width=1600):
    """Backend-compatible entry point using the V2 segmentation."""
    return segment_improved(image)
