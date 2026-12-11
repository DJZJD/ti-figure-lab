"""Pixel-based helpers for locally digitizing simple scientific figures.

These helpers do not identify axes or semantics. Callers must provide reviewed
plot bounds, tick centers, bar extents, or marker windows. The returned values
remain candidates until a human checks calibration and source attribution.
"""
from statistics import median


def linear_value(pixel, ticks, extrapolate=False):
    """Interpolate a value from reviewed (pixel, value) calibration ticks."""
    ordered = sorted(ticks)
    if len(ordered) < 2:
        raise ValueError("At least two calibration ticks are required.")
    if len({pixel for pixel, _ in ordered}) != len(ordered):
        raise ValueError("Calibration pixel positions must be unique.")
    if len({value for _, value in ordered}) != len(ordered):
        raise ValueError("Calibration values must be unique.")
    if not ordered[0][0] <= pixel <= ordered[-1][0] and not extrapolate:
        raise ValueError("Pixel lies outside the calibrated range.")
    if pixel < ordered[0][0]:
        (left_pixel, left_value), (right_pixel, right_value) = ordered[:2]
        fraction = (pixel - left_pixel) / (right_pixel - left_pixel)
        return left_value + fraction * (right_value - left_value)
    if pixel > ordered[-1][0]:
        (left_pixel, left_value), (right_pixel, right_value) = ordered[-2:]
        fraction = (pixel - left_pixel) / (right_pixel - left_pixel)
        return left_value + fraction * (right_value - left_value)
    for (left_pixel, left_value), (right_pixel, right_value) in zip(
        ordered, ordered[1:]
    ):
        if left_pixel <= pixel <= right_pixel:
            fraction = (pixel - left_pixel) / (right_pixel - left_pixel)
            return left_value + fraction * (right_value - left_value)
    raise ValueError("Pixel calibration interval was not found.")


def bar_top_row(
    image,
    left,
    right,
    top,
    bottom,
    target_rgb=None,
    color_tolerance=30,
    dark_threshold=80,
    coverage=0.8,
):
    """Find the first full-width bar edge in a reviewed rectangular extent."""
    left, right, top, bottom = map(int, (left, right, top, bottom))
    if not 0 <= left < right < image.width:
        raise ValueError("Bar horizontal extent is outside the image.")
    if not 0 <= top < bottom < image.height:
        raise ValueError("Bar vertical extent is outside the image.")
    if not 0 < coverage <= 1:
        raise ValueError("Coverage must be in (0, 1].")
    required = coverage * (right - left + 1)
    for y in range(top, bottom + 1):
        covered = 0
        for x in range(left, right + 1):
            pixel = image.getpixel((x, y))[:3]
            if min(pixel) <= 245:
                covered += 1
                continue
            if dark_threshold is not None and max(pixel) < dark_threshold:
                covered += 1
                continue
            if target_rgb is not None and sum(
                abs(pixel[index] - target_rgb[index]) for index in range(3)
            ) < color_tolerance:
                covered += 1
        if covered > required:
            return y
    raise ValueError("No full-width bar edge was detected.")


def marker_row_from_density(
    image,
    left,
    right,
    top,
    bottom,
    is_marker_pixel,
    radius=6,
):
    """Locate a marker row by maximizing local marker-pixel density."""
    if radius < 1:
        raise ValueError("Marker-density radius must be positive.")
    if not 0 <= left < right < image.width:
        raise ValueError("Marker horizontal window is outside the image.")
    if not 0 <= top < bottom < image.height:
        raise ValueError("Marker vertical window is outside the image.")
    scores = []
    for center_y in range(top, bottom + 1):
        score = 0
        for x in range(left, right + 1):
            for y in range(max(0, center_y - radius), min(image.height, center_y + radius + 1)):
                if is_marker_pixel(image.getpixel((x, y))[:3]):
                    score += 1
        scores.append((score, center_y))
    score, row = max(scores)
    if score == 0:
        raise ValueError("No marker pixels were detected.")
    peak_rows = [y for value, y in scores if value == score]
    return int(round(median(peak_rows)))


def marker_row_from_profile(
    image,
    left,
    right,
    top,
    bottom,
    is_marker_pixel,
):
    """Locate a marker row from the strongest horizontal color profile."""
    if not 0 <= left < right < image.width:
        raise ValueError("Marker horizontal window is outside the image.")
    if not 0 <= top < bottom < image.height:
        raise ValueError("Marker vertical window is outside the image.")
    scores = {}
    for y in range(top, bottom + 1):
        count = 0
        for x in range(left, right + 1):
            if is_marker_pixel(image.getpixel((x, y))[:3]):
                count += 1
        if count:
            scores[y] = count
    if not scores:
        raise ValueError("No marker pixels were detected.")
    peak = max(scores.values())
    rows = [y for y, count in scores.items() if count == peak]
    return int(round(median(rows)))
