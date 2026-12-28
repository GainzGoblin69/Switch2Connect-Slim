# Switch 2 Connect Slim - smooth, colored Joy-Con 2 pictures for the player cards.
# Copyright (C) 2026 GainzGoblin69. Part of a modified version of Switch 2 Connect
# by TommyWabg. Licensed under the GNU General Public License v3 or later.
#
# The Joy-Cons are drawn as shapes, following the layout of the original app's
# joycon2left/right pictures (49 x 130 units each). They are drawn at 4x size and
# scaled down, so curves stay smooth at any display scaling, and the controller's
# own colors are drawn in directly.

from PIL import Image, ImageDraw

UNIT_W, UNIT_H = 49, 130          # one Joy-Con, in the original picture's units
PAIR_GAP = 12                     # gap between the halves of a pair
SUPERSAMPLE = 4

DEFAULT_SHELL = (0x30, 0x30, 0x30)
DEFAULT_ACCENT_LEFT = (0x8C, 0xE0, 0xE6)
DEFAULT_ACCENT_RIGHT = (0xFF, 0x8C, 0x69)
OUTLINE = (0xA0, 0xA0, 0xA0)
BUTTON = (0xA8, 0xA8, 0xA8)


def _shell_fill(shell):
    # A black shell would vanish on the dark card, so keep the usual dark gray.
    if shell is None or max(shell) < 0x40:
        return DEFAULT_SHELL
    return tuple(shell)


def _button_color(fill):
    # Light buttons on a dark shell, darker buttons on a light shell.
    return BUTTON if sum(fill) < 3 * 0x90 else (0x55, 0x55, 0x55)


def _draw_joycon(draw, ox, s, left, shell, accent):
    """Draw one vertical Joy-Con at x offset ox (in units), scale s px per unit."""
    def P(x, y):
        return (ox + x) * s, y * s

    def box(x0, y0, x1, y1):
        (a, b), (c, d) = P(x0, y0), P(x1, y1)
        return [a, b, c, d]

    fill = _shell_fill(shell)
    buttons = _button_color(fill)
    line = max(1, round(1.2 * s))
    # Body: long elliptical curves on the outer side, square on the rail side.
    import math
    body_x0, body_x1 = (1, 41) if left else (8, 48)
    rx, ry = 21, 32
    outer = body_x0 if left else body_x1
    inner = body_x1 if left else body_x0
    sign = 1 if left else -1          # direction from the outer edge toward the middle
    pts = [P(inner, 1)]
    for i in range(0, 25):            # top corner
        t = math.pi / 2 * i / 24
        pts.append(P(outer + sign * rx * (1 - math.sin(t)), 1 + ry * (1 - math.cos(t))))
    for i in range(0, 25):            # bottom corner
        t = math.pi / 2 * i / 24
        pts.append(P(outer + sign * rx * (1 - math.cos(t)), 129 - ry * (1 - math.sin(t))))
    pts.append(P(inner, 129))
    draw.polygon(pts, fill=fill)
    draw.line(pts + [pts[0]], fill=OUTLINE, width=line, joint="curve")
    # Rail strip in the accent color.
    rail = box(42, 8, 48, 122) if left else box(1, 8, 7, 122)
    draw.rectangle(rail, fill=accent)
    ring = max(1, round(2.0 * s))
    if left:
        draw.ellipse(box(9, 22, 31, 44), outline=accent, width=ring)          # stick
        draw.rectangle(box(29, 12, 37, 15), fill=buttons)                      # minus
        for dx, dy in ((0, -9), (-9, 0), (9, 0), (0, 9)):                      # arrows
            cx, cy = 20 + dx, 63 + dy
            draw.ellipse(box(cx - 4.5, cy - 4.5, cx + 4.5, cy + 4.5), fill=buttons)
        draw.rectangle(box(32, 85, 38, 91), fill=buttons)                      # capture
    else:
        draw.rectangle(box(11, 12, 20, 15), fill=buttons)                      # plus
        draw.rectangle(box(14, 8.5, 17, 18.5), fill=buttons)
        for dx, dy in ((0, -9), (-9, 0), (9, 0), (0, 9)):                      # ABXY
            cx, cy = 29 + dx, 32 + dy
            draw.ellipse(box(cx - 4.5, cy - 4.5, cx + 4.5, cy + 4.5), fill=buttons)
        draw.ellipse(box(18, 54, 40, 76), outline=accent, width=ring)          # stick
        draw.ellipse(box(12, 84, 20, 92), fill=buttons)                        # home
        draw.rectangle(box(12.5, 99, 19.5, 106), fill=buttons)                 # C button


def render(kind, height_px, left_colors=None, right_colors=None):
    """Draw a Joy-Con picture.

    kind: "pair", "left", "right", "left_h" or "right_h" (h = held sideways).
    height_px: final height of a vertical Joy-Con (sideways pictures are rotated).
    *_colors: (shell, accent) RGB tuples, or None for the default look.
    Returns an RGBA PIL image.
    """
    s = height_px * SUPERSAMPLE / UNIT_H
    lshell, laccent = left_colors or (None, DEFAULT_ACCENT_LEFT)
    rshell, raccent = right_colors or (None, DEFAULT_ACCENT_RIGHT)
    if kind == "pair":
        units_w = 2 * UNIT_W + PAIR_GAP
    else:
        units_w = UNIT_W
    big = Image.new("RGBA", (round(units_w * s) + 1, round(UNIT_H * s) + 1), (0, 0, 0, 0))
    draw = ImageDraw.Draw(big)
    if kind in ("pair", "left", "left_h"):
        _draw_joycon(draw, 0, s, True, lshell, laccent)
    if kind == "pair":
        _draw_joycon(draw, UNIT_W + PAIR_GAP, s, False, rshell, raccent)
    elif kind in ("right", "right_h"):
        _draw_joycon(draw, 0, s, False, rshell, raccent)
    out = big.resize((max(1, round(big.width / SUPERSAMPLE)), max(1, round(big.height / SUPERSAMPLE))),
                     Image.LANCZOS)
    if kind == "left_h":
        out = out.rotate(90, expand=True)     # rail on top
    elif kind == "right_h":
        out = out.rotate(-90, expand=True)
    return out
