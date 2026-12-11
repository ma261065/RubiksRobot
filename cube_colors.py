"""Recognize one roughly upright cube face from a cropped JPEG on MicroPython.

The face should be the main object in the crop, with visible gaps between
stickers. Results are three rows of W/O/R/Y/G/B or ?. Strong colour casts can
make pale stickers ambiguous, so check the result before use.
"""

import jpeg


def _foreground(r, g, b):
    high = max(r, g, b)
    low = min(r, g, b)
    return (high >= 65 and high - low >= 40) or (high >= 185 and low >= 145)


def _face_corners(rgb, width, height):
    # Work on a small mask so connected-component detection fits on the ESP32.
    step = max(1, (max(width, height) + 79) // 80)
    cols = (width + step - 1) // step
    rows = (height + step - 1) // step
    mask = bytearray(cols * rows)
    for y in range(rows):
        for x in range(cols):
            i = ((y * step) * width + x * step) * 3
            mask[y * cols + x] = _foreground(rgb[i], rgb[i + 1], rgb[i + 2])

    point_count = 0
    background_size = 0
    minimum = max(4, cols * rows // 300)
    for start in range(len(mask)):
        if mask[start] != 1:
            continue
        mask[start] = 2
        component = [start]
        index = 0
        while index < len(component):
            pos = component[index]
            index += 1
            x, y = pos % cols, pos // cols
            for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                nx, ny = x + dx, y + dy
                if 0 <= nx < cols and 0 <= ny < rows:
                    neighbour = ny * cols + nx
                    if mask[neighbour] == 1:
                        mask[neighbour] = 2
                        component.append(neighbour)
        edges = [0, 0, 0, 0]
        for pos in component:
            x, y = pos % cols, pos // cols
            if x == 0:
                edges[0] += 1
            if x == cols - 1:
                edges[1] += 1
            if y == 0:
                edges[2] += 1
            if y == rows - 1:
                edges[3] += 1
        background = (edges[0] * 4 >= rows * 3 and edges[1] * 4 >= rows * 3
                      and edges[2] * 4 >= cols * 3 and edges[3] * 4 >= cols * 3)
        if background:
            background_size = max(background_size, len(component))
        if len(component) >= minimum and not background:
            for pos in component:
                mask[pos] = 3
            point_count += len(component)

    if point_count < cols * rows // 12:
        # A coloured background can connect a tightly cropped face to every edge.
        if background_size * 4 >= cols * rows * 3:
            x, y = width // 40, height // 40
            corners = ((x, y), (width - 1 - x, y),
                       (x, height - 1 - y), (width - 1 - x, height - 1 - y))
            colours = set()
            for row in range(3):
                for col in range(3):
                    colour = _classify(_sample(rgb, width, height, corners, row, col),
                                       (1, 1, 1))
                    if colour != "?":
                        colours.add(colour)
            if len(colours) >= 3:
                return corners
        raise ValueError("Could not find a cube face; crop closer and use a plain background")

    row_counts = [0] * rows
    for pos in range(len(mask)):
        if mask[pos] == 3:
            row_counts[pos // cols] += 1
    cumulative = 0
    top = bottom = None
    for y, count in enumerate(row_counts):
        cumulative += count
        if top is None and cumulative > point_count // 100:
            top = y
        if cumulative > point_count * 99 // 100:
            bottom = y
            break
    if top is None or bottom is None:
        raise ValueError("Could not determine face corners")
    if bottom - top < rows // 4:
        raise ValueError("Could not find a complete cube face")
    band = max(1, (bottom - top) // 6)
    top_x = sorted(pos % cols for pos in range(top * cols, min(rows, top + band + 1) * cols)
                   if mask[pos] == 3)
    bottom_x = sorted(pos % cols for pos in range(max(0, bottom - band) * cols, (bottom + 1) * cols)
                      if mask[pos] == 3)
    if len(top_x) < 4 or len(bottom_x) < 4:
        raise ValueError("Could not determine face corners")

    def limits(values):
        return values[len(values) // 50] * step, values[len(values) * 49 // 50] * step

    left_top, right_top = limits(top_x)
    left_bottom, right_bottom = limits(bottom_x)
    if min(right_top - left_top, right_bottom - left_bottom) < width // 5:
        raise ValueError("Could not determine face corners")
    return ((left_top, top * step), (right_top, top * step),
            (left_bottom, bottom * step), (right_bottom, bottom * step))


def _sample(rgb, width, height, corners, row, col):
    tl, tr, bl, br = corners
    totals = [0, 0, 0]
    count = 0
    for dy in (-0.08, 0, 0.08):
        v = (row + 0.5 + dy) / 3
        for dx in (-0.08, 0, 0.08):
            u = (col + 0.5 + dx) / 3
            x = int((1-v) * ((1-u)*tl[0] + u*tr[0]) + v*((1-u)*bl[0] + u*br[0]))
            y = int((1-v) * ((1-u)*tl[1] + u*tr[1]) + v*((1-u)*bl[1] + u*br[1]))
            if not (0 <= x < width and 0 <= y < height):
                raise ValueError("Detected face is outside the image")
            i = (y * width + x) * 3
            for channel in range(3):
                totals[channel] += rgb[i + channel]
            count += 1
    return tuple(value / count for value in totals)


def _classify(rgb, balance):
    r, g, b = [min(255, rgb[i] * balance[i]) for i in range(3)]
    high, low = max(r, g, b), min(r, g, b)
    if high < 45:
        return "?"
    saturation = (high - low) / high
    if saturation < 0.25:
        return "W" if high >= 110 else "?"
    delta = high - low
    if high == r:
        hue = (60 * (g - b) / delta) % 360
    elif high == g:
        hue = 60 * ((b - r) / delta + 2)
    else:
        hue = 60 * ((r - g) / delta + 4)
    if hue < 3 or hue >= 330:
        return "R"
    if hue < 40:
        return "O"
    if hue < 95:
        if high == g and g - r >= 40 and hue >= 85:
            return "G"
        return "Y"
    if hue < 175:
        return "G"
    if hue < 270:
        return "B"
    return "?"


def recognize_rgb(rgb, width, height, saturation_boost=1):
    """Return a 3x3 list of colour letters from packed RGB888 pixels."""
    if width < 24 or height < 24 or len(rgb) != width * height * 3:
        raise ValueError("Expected a complete RGB888 image of at least 24x24 pixels")
    if saturation_boost < 1:
        raise ValueError("Saturation boost must be at least 1")
    corners = _face_corners(rgb, width, height)
    samples = [[_sample(rgb, width, height, corners, row, col)
                for col in range(3)] for row in range(3)]
    # Estimate the original white reference before the crop's saturation boost.
    flattened = []
    for row in samples:
        for sample in row:
            high = max(sample)
            flattened.append(tuple(high - (high - channel) / saturation_boost
                                   for channel in sample))
    whites = [sample for sample in flattened
              if max(sample) >= 145 and (max(sample) - min(sample)) / max(sample) < 0.28]
    if not whites:
        # A strong red cast can make white pink, but it should be less saturated than most stickers.
        pinks = [sample for sample in flattened
                 if sample[0] >= 245 and sample[0] >= sample[2] >= sample[1]
                 and (max(sample) - min(sample)) / max(sample) < 0.5]
        if pinks:
            candidate = min(pinks, key=lambda value: (max(value) - min(value)) / max(value))
            saturation = (max(candidate) - min(candidate)) / max(candidate)
            more_saturated = sum(1 for sample in flattened
                                 if max(sample) > 0 and
                                 (max(sample) - min(sample)) / max(sample) >= saturation + 0.12)
            if more_saturated >= 6:
                whites = [candidate]
    balance = (1, 1, 1)
    if whites:
        white = min(whites, key=lambda value: (max(value) - min(value)) / max(value))
        mean = sum(white) / 3
        balance = tuple(mean / value for value in white)
    return [[_classify(sample, balance) for sample in row] for row in samples]


def recognize_jpeg(data, saturation_boost=1):
    """Decode a JPEG and recognize one cube face."""
    decoder = jpeg.Decoder(pixel_format="RGB888")
    width, height = decoder.get_img_info(data)
    rgb = decoder.decode(data)
    return recognize_rgb(rgb, width, height, saturation_boost)
