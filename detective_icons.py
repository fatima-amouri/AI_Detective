"""Procedural Pygame vector icon library for AI Detective (4x supersampled)."""

import math
import pygame
import pygame.gfxdraw

# Color palette (dark navy, antique gold, glowing cyan accents)

GOLD_LIGHT = (242, 214, 146)
GOLD_WARM = (214, 178, 102)
GOLD_ANTIQUE = (196, 160, 88)
GOLD_BORDER = (166, 134, 72)
GOLD_SHADOW = (118, 88, 40)
GOLD_DARK_RIM = (92, 70, 34)

NAVY_DISC_TOP = (18, 28, 50)
NAVY_DISC_BOT = (6, 10, 20)
NAVY_DISC_HOVER_TOP = (28, 42, 72)
NAVY_DISC_HOVER_BOT = (10, 17, 34)
NAVY_DARK = (8, 13, 24)

ROBOT_SHELL_LIGHT = (232, 238, 246)
ROBOT_SHELL_MID = (176, 186, 204)
ROBOT_SHELL_DARK = (116, 128, 148)
ROBOT_VISOR_BG = (12, 22, 38)
ROBOT_EYE_GLOW = (158, 244, 255)
ROBOT_EYE_CORE = (232, 252, 255)

SOLVED_GREEN = (98, 178, 128)
CRIMSON_BADGE = (202, 108, 98)
MUTED_SLATE = (138, 142, 152)

_ICON_CACHE = {}


def clear_icon_cache():
    """Clear cached icon surfaces if dynamic palette changes are needed."""
    _ICON_CACHE.clear()


# ---------------------------------------------------------------------------
# COLOR & GEOMETRY HELPERS
# ---------------------------------------------------------------------------

def _clamp_rgb(rgb):
    return (
        max(0, min(255, int(round(rgb[0])))),
        max(0, min(255, int(round(rgb[1])))),
        max(0, min(255, int(round(rgb[2])))),
    )


def _mix_color(c1, c2, t):
    t = max(0.0, min(1.0, float(t)))
    return _clamp_rgb((
        c1[0] + (c2[0] - c1[0]) * t,
        c1[1] + (c2[1] - c1[1]) * t,
        c1[2] + (c2[2] - c1[2]) * t,
    ))


def _derive_palette(base_color):
    """Build highlight, midtone, and shadow stops from any user-supplied base RGB."""
    base = _clamp_rgb(base_color[:3])
    hi = _mix_color(base, (255, 244, 214), 0.42)
    mid = base
    lo = _mix_color(base, (46, 30, 10), 0.48)
    return hi, mid, lo


def _scale_pts(pts, scale, ox=0.0, oy=0.0):
    return [((x * scale) + ox, (y * scale) + oy) for (x, y) in pts]


def _int_pts(pts):
    return [(int(round(x)), int(round(y))) for (x, y) in pts]


def _sample_arc(cx, cy, rx, ry, deg_start, deg_end, steps=28):
    pts = []
    for i in range(steps + 1):
        deg = deg_start + (deg_end - deg_start) * (i / steps)
        rad = math.radians(deg)
        pts.append((cx + math.cos(rad) * rx, cy + math.sin(rad) * ry))
    return pts


def _sample_rounded_rect(x, y, w, h, r, closed=True):
    r = max(0.0, min(r, w / 2.0, h / 2.0))
    if r <= 0.05:
        pts = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
        return pts + [pts[0]] if closed else pts
    pts = []
    pts.extend(_sample_arc(x + w - r, y + r, r, r, -90, 0, steps=8))
    pts.extend(_sample_arc(x + w - r, y + h - r, r, r, 0, 90, steps=8))
    pts.extend(_sample_arc(x + r, y + h - r, r, r, 90, 180, steps=8))
    pts.extend(_sample_arc(x + r, y + r, r, r, 180, 270, steps=8))
    if closed:
        pts.append(pts[0])
    return pts


def _fill_aa_polygon(canvas, pts, color_rgba):
    ipts = _int_pts(pts)
    if len(ipts) < 3:
        return
    pygame.gfxdraw.filled_polygon(canvas, ipts, color_rgba)
    pygame.gfxdraw.aapolygon(canvas, ipts, color_rgba)


def _fill_gradient_polygon(canvas, pts, top_rgb, bot_rgb, alpha=255):
    """Fill a polygon with a vertical antique-gold metallic shading gradient."""
    ipts = _int_pts(pts)
    if len(ipts) < 3:
        return
    w, h = canvas.get_size()
    mask = pygame.Surface((w, h), pygame.SRCALPHA)
    pygame.gfxdraw.filled_polygon(mask, ipts, (255, 255, 255, 255))
    pygame.gfxdraw.aapolygon(mask, ipts, (255, 255, 255, 255))

    ys = [p[1] for p in ipts]
    y0 = max(0, min(ys))
    y1 = min(h - 1, max(ys))
    grad = pygame.Surface((w, h), pygame.SRCALPHA)
    span = max(1, y1 - y0)
    for y in range(y0, y1 + 1):
        t = (y - y0) / span
        rgb = _mix_color(top_rgb, bot_rgb, t)
        pygame.draw.line(grad, (*rgb, alpha), (0, y), (w, y))

    grad.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
    canvas.blit(grad, (0, 0))


def _stroke_polyline(canvas, pts, color_rgba, width_px, closed=False):
    if len(pts) < 2:
        return
    draw_pts = list(pts) + ([pts[0]] if closed else [])
    r = max(1.0, width_px * 0.5)
    step = max(0.5, r * 0.32)
    col = (*color_rgba[:3], color_rgba[3] if len(color_rgba) > 3 else 255)
    ri = max(1, int(round(r)))
    for i in range(len(draw_pts) - 1):
        x0, y0 = draw_pts[i]
        x1, y1 = draw_pts[i + 1]
        dist = math.hypot(x1 - x0, y1 - y0)
        n = max(1, int(math.ceil(dist / step)))
        for s in range(n + 1):
            t = s / n
            px = int(round(x0 + (x1 - x0) * t))
            py = int(round(y0 + (y1 - y0) * t))
            pygame.draw.circle(canvas, col, (px, py), ri)


def _fill_aa_circle(canvas, cx, cy, r, color_rgba):
    ix, iy, ir = int(round(cx)), int(round(cy)), max(1, int(round(r)))
    pygame.gfxdraw.filled_circle(canvas, ix, iy, ir, color_rgba)
    pygame.gfxdraw.aacircle(canvas, ix, iy, ir, color_rgba)


def _stroke_aa_circle(canvas, cx, cy, r, color_rgba, width_px):
    pts = _sample_arc(cx, cy, r, r, 0, 360, steps=56)
    _stroke_polyline(canvas, pts, color_rgba, width_px, closed=True)


# ---------------------------------------------------------------------------
# REFERENCE-ACCURATE VECTOR GLYPHS ON 24x24 VIRTUAL VIEWBOX
# ---------------------------------------------------------------------------

def _draw_home_glyph(canvas, scale, hi, mid, lo, filled=True):
    """Solid carved detective-gold house silhouette with gable eaves & arched doorway."""
    roof_pts = _scale_pts([
        (2.4, 11.4), (12.0, 3.2), (21.6, 11.4),
        (19.9, 12.9), (12.0, 6.1), (4.1, 12.9),
    ], scale)
    chimney_pts = _scale_pts([
        (15.6, 5.1), (18.0, 5.1), (18.0, 8.6), (15.6, 6.6),
    ], scale)
    body_pts = _scale_pts([
        (5.2, 11.3), (12.0, 5.6), (18.8, 11.3),
        (18.8, 20.1), (5.2, 20.1),
    ], scale)
    door_pts = _scale_pts(
        _sample_rounded_rect(9.85, 13.8, 4.3, 6.4, 1.8, closed=True),
        scale,
    )

    if filled:
        _fill_gradient_polygon(canvas, chimney_pts, hi, lo)
        _fill_gradient_polygon(canvas, body_pts, mid, lo)
        _fill_gradient_polygon(canvas, roof_pts, hi, mid)
        _stroke_polyline(canvas, roof_pts, (*hi, 230), 0.45 * scale, closed=True)
        _stroke_polyline(canvas, body_pts, (*lo, 220), 0.4 * scale, closed=True)
        _fill_aa_polygon(canvas, door_pts, (*NAVY_DARK, 255))
        _stroke_polyline(
            canvas,
            _scale_pts(_sample_arc(12.0, 15.6, 2.15, 1.8, 180, 360, steps=20), scale),
            (*hi, 190),
            0.45 * scale,
        )
    else:
        _stroke_polyline(canvas, _scale_pts([(3.2, 11.2), (12.0, 3.8), (20.8, 11.2)], scale), (*hi, 255), 1.9 * scale)
        _stroke_polyline(canvas, _scale_pts([(5.4, 9.8), (5.4, 20.0), (18.6, 20.0), (18.6, 9.8)], scale), (*mid, 255), 1.8 * scale)
        _stroke_polyline(canvas, _scale_pts([(9.8, 20.0), (9.8, 14.0), (14.2, 14.0), (14.2, 20.0)], scale), (*hi, 255), 1.6 * scale)


def _draw_journal_glyph(canvas, scale, hi, mid, lo):
    """Closed portrait leather case journal with left spine crease & brass cover lines."""
    cover_pts = _scale_pts(_sample_rounded_rect(4.8, 3.2, 14.4, 17.6, 1.8), scale)
    inner_pts = _scale_pts(_sample_rounded_rect(5.5, 3.9, 13.0, 16.2, 1.3), scale)
    _fill_gradient_polygon(canvas, cover_pts, hi, lo)
    _fill_aa_polygon(canvas, inner_pts, (26, 33, 50, 235))
    _stroke_polyline(canvas, cover_pts, (*hi, 255), 1.15 * scale, closed=True)

    spine_pts = _scale_pts(_sample_rounded_rect(5.0, 3.5, 2.6, 17.0, 0.9), scale)
    _fill_gradient_polygon(canvas, spine_pts, hi, lo)
    _stroke_polyline(canvas, _scale_pts([(7.7, 3.6), (7.7, 20.4)], scale), (*lo, 240), 0.7 * scale)

    _fill_aa_polygon(canvas, _scale_pts(_sample_rounded_rect(9.6, 7.1, 6.8, 1.65, 0.5), scale), (*hi, 245))
    _stroke_polyline(canvas, _scale_pts([(9.8, 11.4), (16.1, 11.4)], scale), (*mid, 225), 1.05 * scale)
    _stroke_polyline(canvas, _scale_pts([(9.8, 14.2), (14.6, 14.2)], scale), (*mid, 205), 1.05 * scale)
    _stroke_polyline(canvas, _scale_pts([(8.5, 19.6), (17.8, 19.6)], scale), (*hi, 140), 0.6 * scale)


def _draw_music_glyph(canvas, scale, hi, mid, lo, muted=False):
    """Paired beamed eighth notes in antique gold with optional mute slash."""
    beam = _scale_pts([(8.4, 5.6), (18.4, 3.7), (18.4, 6.4), (8.4, 8.3)], scale)
    _fill_gradient_polygon(canvas, beam, hi, mid)

    _stroke_polyline(canvas, _scale_pts([(9.1, 6.6), (9.1, 17.2)], scale), (*mid, 255), 1.65 * scale)
    _stroke_polyline(canvas, _scale_pts([(17.7, 4.8), (17.7, 15.2)], scale), (*mid, 255), 1.65 * scale)

    for ncx, ncy in ((7.3, 17.6), (15.9, 15.6)):
        oval = []
        ang = math.radians(-22)
        for i in range(28):
            a = 2.0 * math.pi * (i / 28)
            lx = 2.65 * math.cos(a)
            ly = 1.9 * math.sin(a)
            rx = lx * math.cos(ang) - ly * math.sin(ang) + ncx
            ry = lx * math.sin(ang) + ly * math.cos(ang) + ncy
            oval.append((rx, ry))
        _fill_gradient_polygon(canvas, _scale_pts(oval, scale), hi, lo)

    if muted:
        _stroke_polyline(canvas, _scale_pts([(4.2, 4.2), (19.8, 19.8)], scale), (*NAVY_DARK, 240), 3.1 * scale)
        _stroke_polyline(canvas, _scale_pts([(4.4, 4.4), (19.6, 19.6)], scale), (*hi, 255), 1.75 * scale)


def _draw_ai_assistant_glyph(canvas, scale, hi, mid, lo, active=True):
    """Cute glowing detective robot head matching the reference screenshots."""
    _stroke_polyline(canvas, _scale_pts([(12.0, 5.4), (12.0, 3.1)], scale), (*ROBOT_SHELL_MID, 255), 1.25 * scale)
    if active:
        _fill_aa_circle(canvas, 12.0 * scale, 2.7 * scale, 1.9 * scale, (*ROBOT_EYE_GLOW, 90))
    _fill_aa_circle(canvas, 12.0 * scale, 2.7 * scale, 1.15 * scale, (*ROBOT_EYE_CORE, 255) if active else (*MUTED_SLATE, 255))

    left_ear = _scale_pts(_sample_rounded_rect(2.3, 10.1, 2.5, 5.4, 1.1), scale)
    right_ear = _scale_pts(_sample_rounded_rect(19.2, 10.1, 2.5, 5.4, 1.1), scale)
    _fill_gradient_polygon(canvas, left_ear, ROBOT_SHELL_LIGHT, ROBOT_SHELL_DARK)
    _fill_gradient_polygon(canvas, right_ear, ROBOT_SHELL_LIGHT, ROBOT_SHELL_DARK)

    neck = _scale_pts(_sample_rounded_rect(8.6, 18.2, 6.8, 2.7, 1.1), scale)
    _fill_gradient_polygon(canvas, neck, ROBOT_SHELL_MID, ROBOT_SHELL_DARK)

    helmet = _scale_pts(_sample_rounded_rect(4.1, 5.4, 15.8, 13.6, 5.6), scale)
    _fill_gradient_polygon(canvas, helmet, ROBOT_SHELL_LIGHT, ROBOT_SHELL_DARK)
    _stroke_polyline(canvas, helmet, (*GOLD_WARM, 210) if active else (*GOLD_DARK_RIM, 180), 0.85 * scale, closed=True)

    visor = _scale_pts(_sample_rounded_rect(5.7, 7.8, 12.6, 8.6, 3.4), scale)
    _fill_aa_polygon(canvas, visor, (*ROBOT_VISOR_BG, 255))
    _stroke_polyline(canvas, visor, (*ROBOT_SHELL_DARK, 210), 0.55 * scale, closed=True)

    eye_col = ROBOT_EYE_GLOW if active else MUTED_SLATE
    core_col = ROBOT_EYE_CORE if active else (175, 182, 194)
    for ex in (9.2, 14.8):
        if active:
            _fill_aa_circle(canvas, ex * scale, 11.7 * scale, 2.1 * scale, (*ROBOT_EYE_GLOW, 75))
        eye_pts = _scale_pts(_sample_rounded_rect(ex - 1.15, 10.2, 2.3, 3.0, 0.9), scale)
        _fill_aa_polygon(canvas, eye_pts, (*eye_col, 255))
        _fill_aa_circle(canvas, ex * scale, 11.4 * scale, 0.68 * scale, (*core_col, 255))

    smile_pts = _scale_pts(_sample_arc(12.0, 13.7, 1.7, 1.0, 18, 162, steps=16), scale)
    _stroke_polyline(canvas, smile_pts, (*eye_col, 220), 0.75 * scale)


def _draw_settings_glyph(canvas, scale, hi, mid, lo):
    """8-tooth precision mechanical gear with beveled collar & hollow axle."""
    pts = []
    teeth = 8
    steps = 192
    for i in range(steps):
        theta = (2.0 * math.pi * i) / steps
        phase = ((theta * teeth) / (2.0 * math.pi)) % 1.0
        if phase < 0.22:
            r = 9.5
        elif phase < 0.34:
            r = 9.5 - 2.4 * ((phase - 0.22) / 0.12)
        elif phase < 0.66:
            r = 7.1
        elif phase < 0.78:
            r = 7.1 + 2.4 * ((phase - 0.66) / 0.12)
        else:
            r = 9.5
        pts.append((12.0 + r * math.cos(theta), 12.0 + r * math.sin(theta)))

    scaled_outer = _scale_pts(pts, scale)
    _fill_gradient_polygon(canvas, scaled_outer, hi, lo)
    _stroke_polyline(canvas, scaled_outer, (*hi, 200), 0.45 * scale, closed=True)

    _fill_aa_circle(canvas, 12.0 * scale, 12.0 * scale, 4.7 * scale, (*lo, 220))
    _fill_aa_circle(canvas, 12.0 * scale, 12.0 * scale, 3.35 * scale, (*NAVY_DARK, 255))
    _stroke_aa_circle(canvas, 12.0 * scale, 12.0 * scale, 3.45 * scale, (*hi, 230), 0.65 * scale)


def _draw_vote_glyph(canvas, scale, hi, mid, lo):
    """Official ballot box + dropped checkmark ballot communicating Final Vote."""
    box_body = _scale_pts(_sample_rounded_rect(4.0, 12.2, 16.0, 8.6, 1.3), scale)
    _fill_gradient_polygon(canvas, box_body, mid, lo)
    _stroke_polyline(canvas, box_body, (*hi, 235), 0.75 * scale, closed=True)

    lid = _scale_pts([(3.2, 12.4), (4.8, 9.8), (19.2, 9.8), (20.8, 12.4)], scale)
    _fill_gradient_polygon(canvas, lid, hi, mid)
    _stroke_polyline(canvas, lid, (*hi, 240), 0.65 * scale, closed=True)

    slot = _scale_pts(_sample_rounded_rect(6.8, 10.6, 10.4, 1.2, 0.5), scale)
    _fill_aa_polygon(canvas, slot, (*NAVY_DARK, 255))

    card = _scale_pts([(7.9, 3.4), (16.1, 3.4), (16.1, 11.1), (7.9, 11.1)], scale)
    _fill_gradient_polygon(canvas, card, hi, GOLD_WARM)
    _stroke_polyline(canvas, card, (*NAVY_DARK, 230), 0.6 * scale, closed=True)

    check = _scale_pts([(9.7, 7.2), (11.3, 8.8), (14.4, 5.4)], scale)
    _stroke_polyline(canvas, check, (*NAVY_DARK, 255), 1.35 * scale)
    _stroke_polyline(canvas, _scale_pts([(7.5, 16.5), (16.5, 16.5)], scale), (*NAVY_DARK, 190), 1.1 * scale)


def _draw_suspects_glyph(canvas, scale, hi, mid, lo):
    """Formal detective dossier bust trio representing Suspects."""
    for sx in (6.2, 17.8):
        _fill_aa_circle(canvas, sx * scale, 9.4 * scale, 2.2 * scale, (*lo, 240))
        shoulders = _scale_pts([
            (sx - 3.3, 18.2), (sx - 3.0, 14.2), (sx, 12.8),
            (sx + 3.0, 14.2), (sx + 3.3, 18.2),
        ], scale)
        _fill_gradient_polygon(canvas, shoulders, mid, lo)

    _fill_aa_circle(canvas, 12.0 * scale, 7.8 * scale, 3.1 * scale, (*NAVY_DARK, 255))
    _fill_aa_circle(canvas, 12.0 * scale, 7.8 * scale, 2.75 * scale, (*hi, 255))
    fg_shoulders = _scale_pts([
        (6.4, 20.2), (6.9, 14.6), (12.0, 12.2), (17.1, 14.6), (17.6, 20.2),
    ], scale)
    _fill_aa_polygon(canvas, _scale_pts([
        (5.9, 20.4), (6.5, 14.3), (12.0, 11.7), (17.5, 14.3), (18.1, 20.4),
    ], scale), (*NAVY_DARK, 255))
    _fill_gradient_polygon(canvas, fg_shoulders, hi, lo)
    tie = _scale_pts([(11.1, 12.6), (12.9, 12.6), (12.5, 17.5), (12.0, 18.3), (11.5, 17.5)], scale)
    _fill_aa_polygon(canvas, tie, (*NAVY_DARK, 235))


def _draw_interrogation_glyph(canvas, scale, hi, mid, lo):
    """Noir interrogation spotlight cone over two facing suspect/detective profiles."""
    _stroke_polyline(canvas, _scale_pts([(12.0, 2.6), (12.0, 5.2)], scale), (*hi, 240), 1.1 * scale)
    lamp_shade = _scale_pts([(8.8, 6.8), (10.3, 5.0), (13.7, 5.0), (15.2, 6.8)], scale)
    _fill_gradient_polygon(canvas, lamp_shade, hi, mid)

    beam = _scale_pts([(9.4, 7.0), (14.6, 7.0), (19.6, 17.2), (4.4, 17.2)], scale)
    _fill_aa_polygon(canvas, beam, (*hi, 42))

    for fx, dir_x in ((6.8, 1), (17.2, -1)):
        _fill_aa_circle(canvas, fx * scale, 11.2 * scale, 2.05 * scale, (*hi, 255))
        torso = _scale_pts([
            (fx - 2.6, 17.4), (fx - 2.2, 14.5),
            (fx + dir_x * 1.6, 13.8), (fx + 2.4, 17.4),
        ], scale)
        _fill_gradient_polygon(canvas, torso, mid, lo)

    desk = _scale_pts(_sample_rounded_rect(3.4, 17.3, 17.2, 2.1, 0.7), scale)
    _fill_gradient_polygon(canvas, desk, hi, lo)


def _draw_chapter_selection_glyph(canvas, scale, hi, mid, lo):
    """Open detective case dossier with bookmark ribbon & spine for Chapter Selection."""
    left_page = _scale_pts([(3.2, 5.4), (11.7, 6.6), (11.7, 18.8), (3.2, 17.6)], scale)
    right_page = _scale_pts([(12.3, 6.6), (20.8, 5.4), (20.8, 17.6), (12.3, 18.8)], scale)
    cover = _scale_pts([
        (2.4, 4.8), (12.0, 6.1), (21.6, 4.8), (21.6, 18.6), (12.0, 19.9), (2.4, 18.6),
    ], scale)
    _fill_gradient_polygon(canvas, cover, mid, lo)
    _fill_aa_polygon(canvas, left_page, (*NAVY_DARK, 230))
    _fill_aa_polygon(canvas, right_page, (*NAVY_DARK, 230))
    _stroke_polyline(canvas, left_page, (*hi, 235), 0.9 * scale, closed=True)
    _stroke_polyline(canvas, right_page, (*hi, 235), 0.9 * scale, closed=True)

    ribbon = _scale_pts([(15.0, 6.2), (17.2, 6.0), (17.2, 12.6), (16.1, 11.4), (15.0, 12.6)], scale)
    _fill_gradient_polygon(canvas, ribbon, hi, mid)

    for ly in (9.2, 11.8, 14.4):
        _stroke_polyline(canvas, _scale_pts([(5.0, ly), (9.8, ly + 0.5)], scale), (*mid, 210), 0.95 * scale)


def _draw_case_shield_glyph(canvas, scale, hi, mid, lo):
    """Detective shield badge."""
    shield = _scale_pts([
        (12.0, 3.0), (19.0, 5.4), (18.4, 12.2), (15.6, 17.4),
        (12.0, 20.6), (8.4, 17.4), (5.6, 12.2), (5.0, 5.4),
    ], scale)
    inner = _scale_pts([
        (12.0, 4.6), (17.4, 6.5), (16.9, 12.0), (14.6, 16.2),
        (12.0, 18.8), (9.4, 16.2), (7.1, 12.0), (6.6, 6.5),
    ], scale)
    _fill_gradient_polygon(canvas, shield, hi, lo)
    _fill_aa_polygon(canvas, inner, (*NAVY_DARK, 225))
    _stroke_polyline(canvas, shield, (*hi, 255), 0.85 * scale, closed=True)
    _draw_star_glyph(canvas, scale * 0.52, hi, mid, lo, filled=True, offset=(12.0 * scale * 0.48, 12.0 * scale * 0.46))


def _draw_close_x_glyph(canvas, scale, hi, mid, lo):
    """Crisp beveled 45-degree Close X mark matching profile & settings modals."""
    _stroke_polyline(canvas, _scale_pts([(6.4, 6.4), (17.6, 17.6)], scale), (*hi, 255), 2.15 * scale)
    _stroke_polyline(canvas, _scale_pts([(17.6, 6.4), (6.4, 17.6)], scale), (*hi, 255), 2.15 * scale)


def _draw_back_glyph(canvas, scale, hi, mid, lo, curved=False):
    """Back chevron/arrow matching '< PREVIOUS CHAPTER' or curved Case Selection Back icon."""
    if curved:
        arc = _scale_pts(_sample_arc(13.0, 14.5, 6.8, 5.8, -90, 25, steps=24), scale)
        _stroke_polyline(canvas, arc, (*mid, 255), 2.4 * scale)
        head = _scale_pts([(4.2, 8.8), (11.2, 4.6), (11.2, 13.0)], scale)
        _fill_gradient_polygon(canvas, head, hi, mid)
    else:
        pts = _scale_pts([(15.4, 5.2), (7.4, 12.0), (15.4, 18.8)], scale)
        _fill_gradient_polygon(canvas, pts, hi, mid)
        _stroke_polyline(canvas, pts, (*hi, 240), 0.7 * scale, closed=True)


def _draw_forward_glyph(canvas, scale, hi, mid, lo):
    """Right-pointing chevron matching 'NEXT CHAPTER >' and 'SEND >'."""
    pts = _scale_pts([(8.6, 5.2), (16.6, 12.0), (8.6, 18.8)], scale)
    _fill_gradient_polygon(canvas, pts, hi, mid)
    _stroke_polyline(canvas, pts, (*hi, 240), 0.7 * scale, closed=True)


def _draw_lock_glyph(canvas, scale, hi, mid, lo):
    """Padlock icon for locked chapters and undiscovered journal clues."""
    shackle = _scale_pts(
        [(7.6, 10.6), (7.6, 7.6)]
        + _sample_arc(12.0, 7.6, 4.4, 4.2, 180, 360, steps=24)
        + [(16.4, 7.6), (16.4, 10.6)],
        scale,
    )
    _stroke_polyline(canvas, shackle, (*hi, 255), 1.9 * scale)
    body = _scale_pts(_sample_rounded_rect(5.2, 10.4, 13.6, 10.0, 1.9), scale)
    _fill_gradient_polygon(canvas, body, hi, lo)
    _fill_aa_circle(canvas, 12.0 * scale, 14.5 * scale, 1.35 * scale, (*NAVY_DARK, 255))
    _stroke_polyline(canvas, _scale_pts([(12.0, 14.8), (12.0, 17.6)], scale), (*NAVY_DARK, 255), 1.15 * scale)


def _draw_star_glyph(canvas, scale, hi, mid, lo, filled=True, offset=(0.0, 0.0)):
    """5-point antique-gold rating star used in Chapter Selection cards."""
    ox, oy = offset
    pts = []
    for i in range(10):
        ang = math.radians(-90 + i * 36)
        r = 9.2 if i % 2 == 0 else 4.0
        pts.append((12.0 + r * math.cos(ang), 12.0 + r * math.sin(ang)))
    spts = _scale_pts(pts, scale, ox=ox, oy=oy)
    if filled:
        _fill_gradient_polygon(canvas, spts, hi, lo)
        _stroke_polyline(canvas, spts, (*hi, 235), 0.5 * scale, closed=True)
    else:
        _stroke_polyline(canvas, spts, (*lo, 220), 1.25 * scale, closed=True)


def _draw_check_badge_glyph(canvas, scale, hi, mid, lo):
    """Glowing double-ring checkmark seal for Case Solved / Reviewed badges."""
    _fill_aa_circle(canvas, 12.0 * scale, 12.0 * scale, 9.6 * scale, (*SOLVED_GREEN, 55))
    _stroke_aa_circle(canvas, 12.0 * scale, 12.0 * scale, 9.2 * scale, (*hi, 255), 1.35 * scale)
    _stroke_aa_circle(canvas, 12.0 * scale, 12.0 * scale, 7.6 * scale, (*mid, 180), 0.55 * scale)
    chk = _scale_pts([(7.5, 12.4), (10.7, 15.6), (16.8, 8.8)], scale)
    _stroke_polyline(canvas, chk, (*hi, 255), 2.15 * scale)


def _draw_error_badge_glyph(canvas, scale, hi, mid, lo):
    """Double-ring crimson X seal for Incorrect Accusation result card."""
    _fill_aa_circle(canvas, 12.0 * scale, 12.0 * scale, 9.6 * scale, (*CRIMSON_BADGE, 55))
    _stroke_aa_circle(canvas, 12.0 * scale, 12.0 * scale, 9.2 * scale, (*CRIMSON_BADGE, 255), 1.35 * scale)
    _stroke_aa_circle(canvas, 12.0 * scale, 12.0 * scale, 7.6 * scale, (*hi, 160), 0.55 * scale)
    _stroke_polyline(canvas, _scale_pts([(8.2, 8.2), (15.8, 15.8)], scale), (*CRIMSON_BADGE, 255), 2.15 * scale)
    _stroke_polyline(canvas, _scale_pts([(15.8, 8.2), (8.2, 15.8)], scale), (*CRIMSON_BADGE, 255), 2.15 * scale)


def _draw_briefcase_glyph(canvas, scale, hi, mid, lo):
    """Antique-gold briefcase micro-icon from Key Evidence panel."""
    handle = _scale_pts(_sample_rounded_rect(9.0, 4.8, 6.0, 3.2, 1.0), scale)
    _stroke_polyline(canvas, handle, (*hi, 240), 1.3 * scale)
    body = _scale_pts(_sample_rounded_rect(3.6, 7.4, 16.8, 12.0, 1.8), scale)
    _fill_gradient_polygon(canvas, body, hi, lo)
    _stroke_polyline(canvas, _scale_pts([(3.8, 12.4), (20.2, 12.4)], scale), (*NAVY_DARK, 220), 0.9 * scale)
    clasp = _scale_pts(_sample_rounded_rect(10.6, 11.4, 2.8, 2.4, 0.5), scale)
    _fill_aa_polygon(canvas, clasp, (*hi, 255))


def _draw_envelope_glyph(canvas, scale, hi, mid, lo):
    """Sealed evidence message envelope micro-icon from Key Evidence panel."""
    env = _scale_pts(_sample_rounded_rect(3.2, 6.2, 17.6, 11.6, 1.4), scale)
    _fill_gradient_polygon(canvas, env, hi, lo)
    _stroke_polyline(canvas, _scale_pts([(3.6, 6.7), (12.0, 13.0), (20.4, 6.7)], scale), (*NAVY_DARK, 235), 1.15 * scale)


def _draw_gavel_glyph(canvas, scale, hi, mid, lo):
    """Detective/court contradiction gavel micro-icon."""
    _stroke_polyline(canvas, _scale_pts([(11.5, 10.5), (19.2, 18.2)], scale), (*mid, 255), 2.0 * scale)
    head = _scale_pts([(5.2, 9.6), (10.4, 4.4), (14.4, 8.4), (9.2, 13.6)], scale)
    _fill_gradient_polygon(canvas, head, hi, lo)
    base = _scale_pts(_sample_rounded_rect(4.0, 18.0, 9.6, 2.4, 0.9), scale)
    _fill_gradient_polygon(canvas, base, hi, lo)


def _draw_fingerprint_glyph(canvas, scale, hi, mid, lo):
    """Concentric evidence fingerprint ridges."""
    for r, a0, a1 in ((2.0, -40, 260), (4.1, -200, 110), (6.2, -160, 150), (8.2, -210, 40)):
        arc = _scale_pts(_sample_arc(12.0, 12.5, r * 0.85, r * 1.1, a0, a1, steps=28), scale)
        _stroke_polyline(canvas, arc, (*hi, 240), 1.15 * scale)


def _draw_fountain_pen_glyph(canvas, scale, hi, mid, lo):
    """Classic fountain pen nib + barrel illustration for Detective Notes parchment."""
    barrel = _scale_pts([(8.8, 15.2), (17.8, 3.6), (20.4, 5.6), (11.4, 17.2)], scale)
    _fill_gradient_polygon(canvas, barrel, (42, 48, 62), (18, 22, 32))
    _stroke_polyline(canvas, barrel, (*hi, 230), 0.7 * scale, closed=True)
    ring = _scale_pts([(9.4, 14.5), (11.9, 16.5)], scale)
    _stroke_polyline(canvas, ring, (*hi, 255), 1.5 * scale)
    nib = _scale_pts([(8.6, 15.4), (11.2, 17.4), (5.0, 20.6)], scale)
    _fill_gradient_polygon(canvas, nib, hi, mid)
    _stroke_polyline(canvas, _scale_pts([(5.2, 20.4), (9.4, 16.8)], scale), (*NAVY_DARK, 230), 0.55 * scale)


def _draw_settings_section_glyph(canvas, kind, scale, hi, mid, lo):
    """Procedural Settings category and row glyphs (zero font or emoji reliance)."""
    col = (*hi, 255)
    sw = 1.7 * scale
    if kind == "headphones":
        _stroke_polyline(canvas, _scale_pts(_sample_arc(12.0, 13.0, 8.2, 8.2, 180, 360, 28), scale), col, sw)
        _fill_gradient_polygon(canvas, _scale_pts(_sample_rounded_rect(3.2, 13.2, 3.6, 6.2, 1.3), scale), hi, lo)
        _fill_gradient_polygon(canvas, _scale_pts(_sample_rounded_rect(17.2, 13.2, 3.6, 6.2, 1.3), scale), hi, lo)
    elif kind == "speaker":
        cone = _scale_pts([(4.0, 9.2), (7.6, 9.2), (12.4, 5.2), (12.4, 18.8), (7.6, 14.8), (4.0, 14.8)], scale)
        _fill_gradient_polygon(canvas, cone, hi, lo)
        _stroke_polyline(canvas, _scale_pts(_sample_arc(12.5, 12.0, 3.8, 4.2, -52, 52, 18), scale), col, sw)
        _stroke_polyline(canvas, _scale_pts(_sample_arc(13.0, 12.0, 6.8, 7.2, -54, 54, 22), scale), col, sw)
    elif kind == "monitor":
        _stroke_polyline(canvas, _scale_pts(_sample_rounded_rect(3.0, 4.2, 18.0, 12.4, 1.8), scale), col, sw, closed=True)
        _stroke_polyline(canvas, _scale_pts([(12.0, 16.6), (12.0, 20.0)], scale), col, sw)
        _stroke_polyline(canvas, _scale_pts([(8.0, 20.0), (16.0, 20.0)], scale), col, sw)
    elif kind == "expand":
        _stroke_polyline(canvas, _scale_pts([(14.8, 4.0), (20.0, 4.0), (20.0, 9.2)], scale), col, sw)
        _stroke_polyline(canvas, _scale_pts([(14.2, 9.8), (19.8, 4.2)], scale), col, sw)
        _stroke_polyline(canvas, _scale_pts([(9.2, 20.0), (4.0, 20.0), (4.0, 14.8)], scale), col, sw)
        _stroke_polyline(canvas, _scale_pts([(4.2, 19.8), (9.8, 14.2)], scale), col, sw)
    elif kind == "text_scale":
        # Geometric capital 'A' + smaller serif bar indicating Text Size (no font rendering)
        _stroke_polyline(canvas, _scale_pts([(4.2, 18.4), (9.2, 5.6), (14.2, 18.4)], scale), col, sw)
        _stroke_polyline(canvas, _scale_pts([(6.0, 14.0), (12.4, 14.0)], scale), col, sw)
        _stroke_polyline(canvas, _scale_pts([(16.0, 18.4), (18.2, 11.4), (20.4, 18.4)], scale), col, sw * 0.85)
        _stroke_polyline(canvas, _scale_pts([(16.8, 15.8), (19.6, 15.8)], scale), col, sw * 0.85)
    elif kind == "gamepad":
        _stroke_polyline(canvas, _scale_pts(_sample_rounded_rect(3.0, 7.0, 18.0, 10.2, 4.8), scale), col, sw, closed=True)
        _stroke_polyline(canvas, _scale_pts([(6.6, 12.1), (10.2, 12.1)], scale), col, sw)
        _stroke_polyline(canvas, _scale_pts([(8.4, 10.3), (8.4, 13.9)], scale), col, sw)
        _fill_aa_circle(canvas, 15.2 * scale, 12.8 * scale, 1.0 * scale, col)
        _fill_aa_circle(canvas, 17.6 * scale, 11.0 * scale, 1.0 * scale, col)
    elif kind == "bubble":
        bpts = _scale_pts([(4.0, 5.0), (20.0, 5.0), (20.0, 15.6), (9.2, 15.6), (5.0, 19.6), (5.0, 15.6), (4.0, 15.6)], scale)
        _stroke_polyline(canvas, bpts, col, sw, closed=True)
        for dx in (9.0, 12.0, 15.0):
            _fill_aa_circle(canvas, dx * scale, 10.3 * scale, 0.9 * scale, col)
    elif kind == "bulb":
        _stroke_polyline(canvas, _scale_pts(_sample_arc(12.0, 9.2, 5.6, 5.6, -215, 35, 24), scale), col, sw)
        _stroke_polyline(canvas, _scale_pts([(7.4, 12.6), (9.2, 15.6), (14.8, 15.6), (16.6, 12.6)], scale), col, sw)
        _stroke_polyline(canvas, _scale_pts([(9.4, 18.0), (14.6, 18.0)], scale), col, sw)
        _stroke_polyline(canvas, _scale_pts([(10.4, 20.4), (13.6, 20.4)], scale), col, sw)
    elif kind == "globe":
        _stroke_aa_circle(canvas, 12.0 * scale, 12.0 * scale, 8.6 * scale, col, sw)
        _stroke_polyline(canvas, _scale_pts(_sample_arc(12.0, 12.0, 3.8, 8.6, 0, 360, 28), scale), col, sw * 0.85, closed=True)
        _stroke_polyline(canvas, _scale_pts([(3.6, 12.0), (20.4, 12.0)], scale), col, sw * 0.85)
    elif kind == "rotate_ccw":
        _stroke_polyline(canvas, _scale_pts(_sample_arc(12.2, 12.2, 7.6, 7.6, -140, 135, 28), scale), col, sw)
        _fill_gradient_polygon(canvas, _scale_pts([(3.6, 4.6), (3.6, 10.2), (9.2, 10.2)], scale), hi, mid)
    elif kind == "check":
        _stroke_polyline(canvas, _scale_pts([(5.2, 12.4), (10.0, 17.2), (18.8, 7.0)], scale), (*mid, 255), sw * 1.25)
    elif kind == "chevron_up":
        _stroke_polyline(canvas, _scale_pts([(6.0, 14.8), (12.0, 8.8), (18.0, 14.8)], scale), col, sw * 1.1)
    elif kind == "chevron_down":
        _stroke_polyline(canvas, _scale_pts([(6.0, 9.2), (12.0, 15.2), (18.0, 9.2)], scale), col, sw * 1.1)


def _draw_vector_status_pill(canvas, cx, cy, pill_w, pill_h, is_on):
    """Draw the small rounded ON / OFF badge pill procedurally (zero font dependency)."""
    x = cx - pill_w / 2.0
    y = cy - pill_h / 2.0
    pill = _sample_rounded_rect(x, y, pill_w, pill_h, pill_h / 2.0)
    if is_on:
        _fill_gradient_polygon(canvas, pill, GOLD_LIGHT, GOLD_WARM)
        _stroke_polyline(canvas, pill, (*GOLD_LIGHT, 255), max(1.0, pill_h * 0.09), closed=True)
        txt_col = (*NAVY_DARK, 255)
    else:
        _fill_aa_polygon(canvas, pill, (*NAVY_DISC_BOT, 248))
        _stroke_polyline(canvas, pill, (*GOLD_BORDER, 225), max(1.0, pill_h * 0.09), closed=True)
        txt_col = (*GOLD_ANTIQUE, 240)

    sw = max(1.1, pill_h * 0.13)
    lh = pill_h * 0.44
    top_y = cy - lh * 0.5
    bot_y = cy + lh * 0.5

    def _draw_O(ox, w_o):
        o_pts = _sample_rounded_rect(ox - w_o * 0.5, top_y, w_o, lh, w_o * 0.45)
        _stroke_polyline(canvas, o_pts, txt_col, sw, closed=True)

    if is_on:
        w_o = pill_w * 0.22
        _draw_O(cx - pill_w * 0.17, w_o)
        nx0, nx1 = cx + pill_w * 0.06, cx + pill_w * 0.27
        _stroke_polyline(canvas, [(nx0, bot_y), (nx0, top_y), (nx1, bot_y), (nx1, top_y)], txt_col, sw)
    else:
        w_o = pill_w * 0.16
        _draw_O(cx - pill_w * 0.25, w_o)
        for fx in (cx - pill_w * 0.04, cx + pill_w * 0.19):
            fw = pill_w * 0.14
            _stroke_polyline(canvas, [(fx, bot_y), (fx, top_y), (fx + fw, top_y)], txt_col, sw)
            _stroke_polyline(canvas, [(fx, cy), (fx + fw * 0.85, cy)], txt_col, sw)


_SIMPLE_GLYPH_DISPATCH = {
    "journal": _draw_journal_glyph,
    "settings": _draw_settings_glyph,
    "vote": _draw_vote_glyph,
    "suspects": _draw_suspects_glyph,
    "interrogation": _draw_interrogation_glyph,
    "chapter_selection": _draw_chapter_selection_glyph,
    "close": _draw_close_x_glyph,
    "forward": _draw_forward_glyph,
    "case_shield": _draw_case_shield_glyph,
    "lock": _draw_lock_glyph,
    "check_badge": _draw_check_badge_glyph,
    "error_badge": _draw_error_badge_glyph,
    "briefcase": _draw_briefcase_glyph,
    "envelope": _draw_envelope_glyph,
    "gavel": _draw_gavel_glyph,
    "fingerprint": _draw_fingerprint_glyph,
    "fountain_pen": _draw_fountain_pen_glyph,
}

_SETTINGS_GLYPH_NAMES = frozenset({
    "headphones", "speaker", "monitor", "expand", "text_scale",
    "gamepad", "bubble", "bulb", "globe", "rotate_ccw", "check",
    "chevron_up", "chevron_down",
})


def _render_glyph_layer(name, g_surf, g_scale, hi, mid, lo, *, filled, muted, active, curved_back):
    if name == "home":
        _draw_home_glyph(g_surf, g_scale, hi, mid, lo, filled=filled)
    elif name == "music":
        _draw_music_glyph(g_surf, g_scale, hi, mid, lo, muted=muted)
    elif name == "ai_assistant":
        _draw_ai_assistant_glyph(g_surf, g_scale, hi, mid, lo, active=active)
    elif name == "back":
        _draw_back_glyph(g_surf, g_scale, hi, mid, lo, curved=curved_back)
    elif name == "star":
        _draw_star_glyph(g_surf, g_scale, hi, mid, lo, filled=filled)
    elif name in _SIMPLE_GLYPH_DISPATCH:
        _SIMPLE_GLYPH_DISPATCH[name](g_surf, g_scale, hi, mid, lo)
    elif name in _SETTINGS_GLYPH_NAMES:
        _draw_settings_section_glyph(g_surf, name, g_scale, hi, mid, lo)
    else:
        g_int = g_surf.get_width()
        _stroke_aa_circle(g_surf, g_int * 0.5, g_int * 0.5, g_int * 0.35, (*mid, 255), 1.8 * g_scale)


def render_icon_surface(
    name,
    size=36,
    color=GOLD_ANTIQUE,
    *,
    with_medallion=True,
    hover=False,
    active=True,
    muted=False,
    curved_back=False,
    show_status_pill=False,
    filled=True,
):
    """Build and cache a 4x-supersampled transparent SRCALPHA surface for an icon."""
    size = max(12, int(size))
    base_rgb = _clamp_rgb(color[:3])
    key = (
        name, size, base_rgb, bool(with_medallion), bool(hover),
        bool(active), bool(muted), bool(curved_back), bool(show_status_pill), bool(filled),
    )
    cached = _ICON_CACHE.get(key)
    if cached is not None:
        return cached
    hi, mid, lo = _derive_palette(base_rgb)
    ss = 4
    pad = int(round(size * 0.24)) if (hover or (name == "ai_assistant" and (active or show_status_pill))) else 2
    out_w = size + pad * 2
    out_h = size + pad * 2
    cw = out_w * ss
    ch = out_h * ss
    canvas = pygame.Surface((cw, ch), pygame.SRCALPHA)
    cx = cw * 0.5
    cy = ch * 0.5
    med_r = (size * 0.47) * ss
    if with_medallion:
        if hover or (name == "ai_assistant" and active):
            glow_col = GOLD_LIGHT if active else mid
            for step_r, alpha in ((1.26, 20), (1.16, 34), (1.07, 52)):
                _fill_aa_circle(canvas, cx, cy, med_r * step_r, (*glow_col, alpha))
        disc = pygame.Surface((cw, ch), pygame.SRCALPHA)
        mask = pygame.Surface((cw, ch), pygame.SRCALPHA)
        _fill_aa_circle(mask, cx, cy, med_r, (255, 255, 255, 255))
        top_c = NAVY_DISC_HOVER_TOP if hover else NAVY_DISC_TOP
        bot_c = NAVY_DISC_HOVER_BOT if hover else NAVY_DISC_BOT
        y_start = max(0, int(cy - med_r))
        y_end = min(ch - 1, int(cy + med_r))
        span = max(1, y_end - y_start)
        for y in range(y_start, y_end + 1):
            row_col = _mix_color(top_c, bot_c, (y - y_start) / span)
            pygame.draw.line(disc, (*row_col, 240), (0, y), (cw, y))
        disc.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
        canvas.blit(disc, (0, 0))
        outer_col = hi if (hover or (name == "ai_assistant" and active)) else mid
        _stroke_aa_circle(canvas, cx, cy, med_r, (*outer_col, 238), max(1.4, size * 0.042 * ss))
        _stroke_aa_circle(canvas, cx, cy, med_r * 0.87, (*lo, 165), max(1.0, size * 0.022 * ss))
        glyph_dim = size * 0.58 * ss
    else:
        glyph_dim = size * 0.88 * ss
    g_int = max(16, int(round(glyph_dim)))
    g_surf = pygame.Surface((g_int, g_int), pygame.SRCALPHA)
    g_scale = g_int / 24.0
    _render_glyph_layer(
        name,
        g_surf,
        g_scale,
        hi,
        mid,
        lo,
        filled=filled,
        muted=muted,
        active=active,
        curved_back=curved_back,
    )
    canvas.blit(g_surf, g_surf.get_rect(center=(int(round(cx)), int(round(cy)))))
    if name == "ai_assistant" and show_status_pill:
        pill_w = size * 0.58 * ss
        pill_h = size * 0.34 * ss
        px = cx + med_r * 0.68
        py = cy - med_r * 0.72
        _draw_vector_status_pill(canvas, px, py, pill_w, pill_h, is_on=active)

    final_surf = pygame.transform.smoothscale(canvas, (out_w, out_h))
    _ICON_CACHE[key] = final_surf
    return final_surf


def get_ai_status_pill_rect(center, size=36):
    """Exact clickable rect of the independent ON/OFF badge pill on the AI Assistant icon."""
    size = max(12, int(size))
    med_r = size * 0.47
    pill_w = int(round(size * 0.64))
    pill_h = int(round(size * 0.40))
    px = int(round(center[0] + med_r * 0.68))
    py = int(round(center[1] - med_r * 0.72))
    return pygame.Rect(px - pill_w // 2, py - pill_h // 2, pill_w, pill_h)


def draw_icon(surface, name, center, size=36, color=GOLD_ANTIQUE, **kwargs):
    """Draw any icon centered at (x, y) and return its clickable pygame.Rect."""
    surf = render_icon_surface(name, size=size, color=color, **kwargs)
    rect = surf.get_rect(center=(int(round(center[0])), int(round(center[1]))))
    surface.blit(surf, rect)
    return pygame.Rect(
        int(round(center[0] - size * 0.5)),
        int(round(center[1] - size * 0.5)),
        int(size),
        int(size),
    )


# ---------------------------------------------------------------------------
# NAMED CONVENIENCE FUNCTIONS FOR EVERY GAME ICON
# ---------------------------------------------------------------------------

def draw_home_icon(surface, center, size=36, color=GOLD_ANTIQUE, hover=False, with_medallion=True):
    return draw_icon(surface, "home", center, size=size, color=color, hover=hover, with_medallion=with_medallion)


def draw_case_journal_icon(surface, center, size=36, color=GOLD_ANTIQUE, hover=False, with_medallion=True):
    return draw_icon(surface, "journal", center, size=size, color=color, hover=hover, with_medallion=with_medallion)


def draw_music_icon(surface, center, size=36, color=GOLD_ANTIQUE, hover=False, muted=False, with_medallion=True):
    return draw_icon(surface, "music", center, size=size, color=color, hover=hover, muted=muted, with_medallion=with_medallion)


def draw_ai_assistant_icon(surface, center, size=36, color=GOLD_ANTIQUE, hover=False, active=True, show_status_pill=True, with_medallion=True):
    return draw_icon(
        surface, "ai_assistant", center, size=size, color=color,
        hover=hover, active=active, show_status_pill=show_status_pill, with_medallion=with_medallion,
    )


def draw_settings_icon(surface, center, size=36, color=GOLD_ANTIQUE, hover=False, with_medallion=True):
    return draw_icon(surface, "settings", center, size=size, color=color, hover=hover, with_medallion=with_medallion)


def draw_vote_icon(surface, center, size=36, color=GOLD_ANTIQUE, hover=False, with_medallion=True):
    return draw_icon(surface, "vote", center, size=size, color=color, hover=hover, with_medallion=with_medallion)


def draw_suspects_icon(surface, center, size=36, color=GOLD_ANTIQUE, hover=False, with_medallion=True):
    return draw_icon(surface, "suspects", center, size=size, color=color, hover=hover, with_medallion=with_medallion)


def draw_interrogation_icon(surface, center, size=36, color=GOLD_ANTIQUE, hover=False, with_medallion=True):
    return draw_icon(surface, "interrogation", center, size=size, color=color, hover=hover, with_medallion=with_medallion)


def draw_chapter_selection_icon(surface, center, size=36, color=GOLD_ANTIQUE, hover=False, with_medallion=True):
    return draw_icon(surface, "chapter_selection", center, size=size, color=color, hover=hover, with_medallion=with_medallion)


def draw_close_icon(surface, center, size=32, color=GOLD_ANTIQUE, hover=False, with_medallion=True):
    return draw_icon(surface, "close", center, size=size, color=color, hover=hover, with_medallion=with_medallion)


def draw_back_icon(surface, center, size=36, color=GOLD_ANTIQUE, hover=False, curved=False, with_medallion=True):
    return draw_icon(surface, "back", center, size=size, color=color, hover=hover, curved_back=curved, with_medallion=with_medallion)


def draw_lock_icon(surface, center, size=20, color=GOLD_ANTIQUE, with_medallion=False):
    return draw_icon(surface, "lock", center, size=size, color=color, with_medallion=with_medallion)


def draw_star_icon(surface, center, size=18, color=GOLD_WARM, filled=True):
    return draw_icon(surface, "star", center, size=size, color=color, filled=filled, with_medallion=False)


def draw_check_badge_icon(surface, center, size=44, color=GOLD_LIGHT):
    return draw_icon(surface, "check_badge", center, size=size, color=color, with_medallion=False)
