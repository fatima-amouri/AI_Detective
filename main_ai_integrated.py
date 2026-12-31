import array
from collections import Counter
import concurrent.futures
import copy
from datetime import datetime
import hashlib
import inspect
import json
import math
import os
import queue
import re
import shutil
import threading
import time
import pygame

import ai_suspects
import cloudflare_images
import detective_icons

pygame.init()
pygame.key.set_repeat(400, 35)

WIDTH = 1000
HEIGHT = 650


SETTINGS_FILE = "settings.json"
DEFAULT_SETTINGS = {
    "master_volume": 0.7,
    "music_enabled": True,
    "music_volume": 0.6,
    "sfx_enabled": True,
    "sfx_volume": 0.7,
    "fullscreen": False,
    "resolution": [1000, 650],
    "text_size": "Normal",
    "dialogue_speed": 0.7,
    "ai_hints_enabled": True,
    "language": "English",
}


def _get_supported_resolutions():
    try:
        modes = pygame.display.list_modes()
        info = pygame.display.Info()
        max_w = info.current_w if getattr(info, "current_w", 0) > 0 else 1920
        max_h = info.current_h if getattr(info, "current_h", 0) > 0 else 1080
    except Exception:
        modes = None
        max_w, max_h = 1920, 1080

    valid = []
    if modes and modes != -1:
        for w, h in modes:
            if w >= 800 and h >= 600 and w <= max_w and h <= max_h:
                if [w, h] not in valid:
                    valid.append([w, h])
    else:
        for w, h in ([1920, 1080], [1600, 900], [1366, 768], [1280, 720], [1024, 768]):
            if w <= max_w and h <= max_h:
                valid.append([w, h])

    if [WIDTH, HEIGHT] not in valid and WIDTH <= max_w and HEIGHT <= max_h:
        valid.append([WIDTH, HEIGHT])
    valid.sort(key=lambda r: (r[0], r[1]), reverse=True)
    res_list = valid[:6] if valid else [[WIDTH, HEIGHT]]
    if [WIDTH, HEIGHT] not in res_list:
        res_list = (valid[:5] + [[WIDTH, HEIGHT]]) if valid else [[WIDTH, HEIGHT]]
    return res_list


SUPPORTED_RESOLUTIONS = _get_supported_resolutions()
TEXT_SIZE_OPTIONS = ["Small", "Normal", "Large"]


def load_settings():
    data = json.loads(json.dumps(DEFAULT_SETTINGS))
    if os.path.isfile(SETTINGS_FILE):
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                for key in DEFAULT_SETTINGS:
                    if key in loaded:
                        data[key] = loaded[key]
        except Exception as exc:
            print(f"Could not read {SETTINGS_FILE}: {exc}")

    data["master_volume"] = max(0.0, min(1.0, float(data["master_volume"])))
    data["music_volume"] = max(0.0, min(1.0, float(data["music_volume"])))
    data["sfx_volume"] = max(0.0, min(1.0, float(data["sfx_volume"])))
    data["dialogue_speed"] = max(0.1, min(1.0, float(data["dialogue_speed"])))
    data["music_enabled"] = bool(data["music_enabled"])
    data["sfx_enabled"] = bool(data["sfx_enabled"])
    data["fullscreen"] = bool(data["fullscreen"])
    data["ai_hints_enabled"] = bool(data["ai_hints_enabled"])

    if data["text_size"] not in TEXT_SIZE_OPTIONS:
        data["text_size"] = "Normal"
    data["language"] = "English"
    res = data.get("resolution")
    if not isinstance(res, list) or len(res) != 2 or list(res) not in SUPPORTED_RESOLUTIONS:
        data["resolution"] = (
            [WIDTH, HEIGHT] if [WIDTH, HEIGHT] in SUPPORTED_RESOLUTIONS else SUPPORTED_RESOLUTIONS[0]
        )
    return data


def save_settings(settings_dict):
    try:
        clean = json.loads(json.dumps(settings_dict))
        clean["language"] = "English"
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(clean, f, indent=2)
    except Exception as exc:
        print(f"Could not save {SETTINGS_FILE}: {exc}")


game_settings = load_settings()
pending_settings = json.loads(json.dumps(game_settings))


display_screen = None
screen = None
_present_rect = pygame.Rect(0, 0, WIDTH, HEIGHT)


def _update_present_rect(win_w, win_h):
    global _present_rect
    scale = min(win_w / WIDTH, win_h / HEIGHT)
    draw_w = max(1, int(round(WIDTH * scale)))
    draw_h = max(1, int(round(HEIGHT * scale)))
    ox = (win_w - draw_w) // 2
    oy = (win_h - draw_h) // 2
    _present_rect = pygame.Rect(ox, oy, draw_w, draw_h)


def apply_display_settings():
    global display_screen, screen
    req_w, req_h = game_settings["resolution"]
    flags = pygame.FULLSCREEN if game_settings["fullscreen"] else 0
    if game_settings["fullscreen"]:
        modes = pygame.display.list_modes()
        if modes and modes != -1 and (req_w, req_h) not in modes:
            req_w, req_h = modes[0]
            game_settings["resolution"] = [req_w, req_h]
    try:
        display_screen = pygame.display.set_mode((req_w, req_h), flags)
    except pygame.error as exc:
        print(f"Display mode ({req_w}x{req_h}, fs={game_settings['fullscreen']}) failed: {exc}")
        display_screen = pygame.display.set_mode((WIDTH, HEIGHT), 0)
        game_settings["fullscreen"] = False
        game_settings["resolution"] = [WIDTH, HEIGHT]
    _update_present_rect(*display_screen.get_size())
    if screen is not None:
        screen = screen.convert()
    pygame.event.pump()


def _present_screen_to_display():
    if display_screen is None or screen is None:
        return
    display_screen.fill((0, 0, 0))
    if _present_rect.size == (WIDTH, HEIGHT):
        display_screen.blit(screen, _present_rect.topleft)
    else:
        display_screen.blit(
            pygame.transform.smoothscale(screen, _present_rect.size),
            _present_rect.topleft,
        )
    pygame.display.flip()


def window_to_game_pos(pos):
    if _present_rect.width <= 0 or _present_rect.height <= 0:
        return pos
    gx = int((pos[0] - _present_rect.x) * WIDTH / _present_rect.width)
    gy = int((pos[1] - _present_rect.y) * HEIGHT / _present_rect.height)
    return (max(0, min(WIDTH, gx)), max(0, min(HEIGHT, gy)))


def get_mouse_pos():
    return window_to_game_pos(pygame.mouse.get_pos())


apply_display_settings()
screen = pygame.Surface((WIDTH, HEIGHT)).convert()
pygame.display.set_caption("AI Detective")
clock = pygame.time.Clock()

_clipboard_initialized = False
_internal_clipboard = ""


def _ensure_clipboard():
    global _clipboard_initialized
    if _clipboard_initialized:
        return True
    try:
        if hasattr(pygame, "scrap") and hasattr(pygame.scrap, "init"):
            pygame.scrap.init()
            _clipboard_initialized = True
            return True
    except Exception:
        pass
    return False


def _clipboard_set_text(txt):
    global _internal_clipboard
    value = str(txt or "")
    _internal_clipboard = value
    if _ensure_clipboard():
        try:
            scrap_type = getattr(pygame, "SCRAP_TEXT", "text/plain")
            pygame.scrap.put(scrap_type, value.encode("utf-8"))
        except Exception:
            pass
    try:
        import tkinter as tk
        root = tk.Tk()
        root.withdraw()
        root.clipboard_clear()
        root.clipboard_append(value)
        root.update()
        root.destroy()
    except Exception:
        pass


def _clipboard_get_text():
    if _ensure_clipboard():
        try:
            scrap_type = getattr(pygame, "SCRAP_TEXT", "text/plain")
            raw = pygame.scrap.get(scrap_type)
            if raw:
                if isinstance(raw, bytes):
                    cleaned = raw.decode("utf-8", errors="ignore").replace("\x00", "")
                else:
                    cleaned = str(raw).replace("\x00", "")
                if cleaned:
                    return cleaned
        except Exception:
            pass
    try:
        import tkinter as tk
        root = tk.Tk()
        root.withdraw()
        val = root.clipboard_get()
        root.destroy()
        if val:
            return str(val)
    except Exception:
        pass
    return _internal_clipboard


BG_DARK_NAVY = (4, 8, 17)
PANEL_NAVY = (9, 14, 27)
PANEL_NAVY_DEEP = (6, 10, 20)
PANEL_OVERLAY_ALPHA = 242
CARD_NAVY = (10, 16, 30)
CARD_NAVY_HOVER = (16, 25, 45)
CARD_NAVY_SELECTED = (20, 32, 58)
INPUT_NAVY = (10, 16, 29)

GOLD_ANTIQUE = (196, 162, 92)
GOLD_WARM = (212, 176, 102)
GOLD_LIGHT = (234, 200, 126)
GOLD_BORDER = (164, 134, 74)
GOLD_BORDER_INNER = (106, 86, 48)
GOLD_GRAD_TOP = (236, 204, 132)
GOLD_GRAD_MID = (206, 168, 96)
GOLD_GRAD_BOT = (154, 118, 56)

TEXT_SOFT_WHITE = (236, 230, 214)
TEXT_MUTED = (166, 162, 152)
TEXT_DARK = (26, 20, 12)

NAVY = BG_DARK_NAVY
PANEL = PANEL_NAVY
PANEL_DEEP = PANEL_NAVY_DEEP
GOLD = GOLD_ANTIQUE
LIGHT_GOLD = GOLD_LIGHT
WHITE = TEXT_SOFT_WHITE
MUTED = TEXT_MUTED
INPUT_BG = INPUT_NAVY

GREEN = (98, 178, 128)
GREEN_CARD_BG = (12, 34, 28)
CRIMSON_CARD_BG = (38, 16, 20)
RED = (202, 108, 98)
CYAN = GOLD_LIGHT

PARCHMENT_TOP = (232, 218, 184)
PARCHMENT_BOT = (204, 184, 144)
INK_DARK = (46, 36, 24)
INK_MID = (92, 74, 50)

BORDER_THIN = 1
BORDER_MEDIUM = 2
ICON_SIZE_SM = 18
ICON_SIZE_MD = 36
NOTCH_OUTER = 10
NOTCH_INNER = 7

SCENE_VIEW_RECT = pygame.Rect(24, 96, 722, 524)


_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ASSETS_FOLDER = "assets" if os.path.isdir("assets") else os.path.join(_SCRIPT_DIR, "assets")
DEFAULT_SCENE_PATH = os.path.join(ASSETS_FOLDER, "crime_scene.jpg")
GENERATED_SCENES_DIR = os.path.join(ASSETS_FOLDER, "generated_scenes")
GENERATED_STORY_DIR = os.path.join(ASSETS_FOLDER, "generated_story")
GENERATED_SUSPECTS_DIR = os.path.join(ASSETS_FOLDER, "generated_suspects")

pending_scene_image_path = None
pending_scene_surface = None
pending_scene_source_size = (SCENE_VIEW_RECT.width, SCENE_VIEW_RECT.height)
pending_story_image_paths = [None, None, None, None]
_case_generation_seq = 0
crime_scene_source_size = (SCENE_VIEW_RECT.width, SCENE_VIEW_RECT.height)


def _build_procedural_office_backdrop():
    """Fallback moody noir office canvas used when bitmap backdrops are absent."""
    surf = pygame.Surface((WIDTH, HEIGHT))
    for y in range(HEIGHT):
        t = y / HEIGHT
        r = int(6 + 10 * t)
        g = int(11 + 14 * t)
        b = int(22 + 18 * t)
        pygame.draw.line(surf, (r, g, b), (0, y), (WIDTH, y))

    for wx in (210, 560):
        win = pygame.Rect(wx, 40, 190, 320)
        pygame.draw.rect(surf, (14, 24, 42), win)
        pygame.draw.rect(surf, (8, 13, 24), win, 4)
        pygame.draw.line(surf, (8, 13, 24), (win.centerx, win.top), (win.centerx, win.bottom), 4)
        pygame.draw.line(surf, (8, 13, 24), (win.left, win.centery), (win.right, win.centery), 4)
        for rx in range(win.left + 12, win.right - 8, 26):
            pygame.draw.line(surf, (44, 66, 98), (rx, win.top + 10), (rx - 10, win.bottom - 14), 1)

    glow = pygame.Surface((320, 320), pygame.SRCALPHA)
    for r, a in ((150, 14), (105, 22), (65, 34)):
        pygame.draw.circle(glow, (214, 170, 92, a), (160, 160), r)
    surf.blit(glow, (580, 210))
    pygame.draw.rect(surf, (8, 12, 22), (0, 460, WIDTH, 190))
    return surf.convert()


def _draw_clue_prop_at_pixel(surf, clue, px, py):
    """Render a subtle, atmospheric noir physical prop centered at (px, py)
    when fallback room scenes or vision-missing anchors need guaranteed visibility.
    Never draws text, numbers, or UI markers.
    """
    cname = str((clue or {}).get("clue_name") or (clue or {}).get("name") or "").lower()
    expected = str((clue or {}).get("expected_visible_object") or "").lower()
    desc_hint = f"{cname} {expected}"

    shadow = pygame.Surface((68, 44), pygame.SRCALPHA)
    pygame.draw.ellipse(shadow, (4, 6, 12, 140), (4, 12, 60, 26))
    surf.blit(shadow, (px - 34, py - 12))

    if any(k in desc_hint for k in ("box", "jewelry", "case")):
        pygame.draw.rect(surf, (38, 28, 26), (px - 18, py - 10, 36, 22), border_radius=3)
        pygame.draw.rect(surf, (88, 66, 44), (px - 18, py - 16, 36, 10), border_radius=2)
        pygame.draw.rect(surf, (198, 164, 96), (px - 4, py - 6, 8, 5), border_radius=1)
        pygame.draw.rect(surf, (148, 118, 68), (px - 18, py - 16, 36, 28), 1, border_radius=3)
    elif any(k in desc_hint for k in ("glass", "shard", "crystal")):
        for pts in (
            [(px - 14, py + 4), (px - 4, py - 9), (px + 2, py + 3)],
            [(px + 2, py + 8), (px + 13, py - 6), (px + 17, py + 6)],
            [(px - 8, py + 10), (px + 4, py + 2), (px + 8, py + 12)],
        ):
            pygame.draw.polygon(surf, (182, 206, 226), pts)
            pygame.draw.polygon(surf, (236, 244, 255), pts, 1)
    elif any(k in desc_hint for k in ("footprint", "boot", "mud", "shoe", "track")):
        for dx, dy in ((-9, -4), (9, 5)):
            pygame.draw.ellipse(surf, (36, 26, 20), (px + dx - 6, py + dy - 10, 12, 16))
            pygame.draw.ellipse(surf, (26, 18, 14), (px + dx - 5, py + dy + 5, 10, 7))
            pygame.draw.ellipse(surf, (92, 72, 54), (px + dx - 6, py + dy - 10, 12, 16), 1)
    elif any(k in desc_hint for k in ("cup", "tea", "mug")):
        pygame.draw.ellipse(surf, (206, 198, 182), (px - 16, py - 4, 32, 16))
        pygame.draw.polygon(surf, (226, 218, 204), [(px - 10, py - 12), (px + 10, py - 12), (px + 7, py + 4), (px - 7, py + 4)])
        pygame.draw.ellipse(surf, (76, 46, 26), (px - 8, py - 13, 16, 5))
    elif any(k in desc_hint for k in ("vial", "bottle", "medicine")):
        pygame.draw.rect(surf, (34, 62, 68), (px - 7, py - 10, 14, 24), border_radius=3)
        pygame.draw.rect(surf, (186, 152, 92), (px - 4, py - 15, 8, 6), border_radius=1)
        pygame.draw.rect(surf, (162, 204, 208), (px - 5, py - 4, 10, 8), 1)
    elif any(k in desc_hint for k in ("lighter", "locket", "key", "brass")):
        pygame.draw.circle(surf, (212, 178, 102), (px - 6, py), 7, 2)
        pygame.draw.line(surf, (212, 178, 102), (px + 1, py), (px + 16, py), 3)
        pygame.draw.line(surf, (212, 178, 102), (px + 11, py), (px + 11, py + 6), 2)
        pygame.draw.line(surf, (212, 178, 102), (px + 15, py), (px + 15, py + 5), 2)
    elif any(k in desc_hint for k in ("wire", "cable", "camera", "pad", "stamp")):
        pygame.draw.rect(surf, (44, 52, 68), (px - 12, py - 12, 24, 16), border_radius=2)
        pygame.draw.arc(surf, (176, 156, 112), (px - 8, py + 2, 20, 18), 3.1, 6.2, 2)
        pygame.draw.circle(surf, (214, 178, 96), (px + 12, py + 11), 3)
    else:
        pts = [(px - 16, py - 10), (px + 14, py - 13), (px + 18, py + 9), (px - 12, py + 12)]
        pygame.draw.polygon(surf, (218, 204, 172), pts)
        pygame.draw.polygon(surf, (148, 124, 82), pts, 1)
        pygame.draw.line(surf, (96, 80, 58), (px - 10, py - 4), (px + 9, py - 6), 2)
        pygame.draw.line(surf, (96, 80, 58), (px - 9, py + 2), (px + 10, py), 2)


def _image_point_to_surface_pixel(nx, ny, src_size, target_w, target_h):
    iw, ih = src_size if src_size and src_size[0] > 0 and src_size[1] > 0 else (target_w, target_h)
    scale = max(target_w / iw, target_h / ih)
    new_w = max(1, int(round(iw * scale)))
    new_h = max(1, int(round(ih * scale)))
    sx = max(0, (new_w - target_w) // 2)
    sy = max(0, (new_h - target_h) // 2)
    px = int(round(float(nx) * new_w - sx))
    py = int(round(float(ny) * new_h - sy))
    return px, py, min(new_w, new_h)


def _build_procedural_scene_surface(w, h, room_template=None, clues_list=None):
    """Build an atmospheric template-matched room canvas with props placed at anchor points."""
    surf = pygame.Surface((w, h))
    for y in range(h):
        t = y / max(1, h - 1)
        pygame.draw.line(surf, (int(9 + 8 * t), int(14 + 10 * t), int(26 + 12 * t)), (0, y), (w, y))

    pygame.draw.rect(surf, (13, 18, 30), (0, int(h * 0.64), w, int(h * 0.36)))
    pygame.draw.line(surf, (44, 38, 32), (0, int(h * 0.64)), (w, int(h * 0.64)), 2)

    pygame.draw.rect(surf, (40, 29, 21), (int(w * 0.06), int(h * 0.56), int(w * 0.25), int(h * 0.30)), border_radius=4)
    pygame.draw.rect(surf, (18, 30, 52), (int(w * 0.28), int(h * 0.22), int(w * 0.18), int(h * 0.38)), border_radius=4)
    pygame.draw.rect(surf, (46, 26, 28), (int(w * 0.42), int(h * 0.66), int(w * 0.30), int(h * 0.22)), border_radius=8)
    pygame.draw.rect(surf, (36, 27, 21), (int(w * 0.70), int(h * 0.48), int(w * 0.22), int(h * 0.36)), border_radius=4)

    for c in (clues_list or []):
        if isinstance(c, dict) and isinstance(c.get("x"), (int, float)) and isinstance(c.get("y"), (int, float)):
            px = max(24, min(w - 24, int(round(float(c["x"]) * w))))
            py = max(24, min(h - 24, int(round(float(c["y"]) * h))))
            _draw_clue_prop_at_pixel(surf, c, px, py)

    return surf.convert()


def _check_scene_surface_integrity(raw_surf, clues_list):
    """Verify minimum scene resolution, non-blank scene contrast, and local texture around anchors."""
    if raw_surf is None:
        return False, []
    iw, ih = raw_surf.get_size()
    if iw < 256 or ih < 256:
        return False, []

    step_x = max(1, iw // 16)
    step_y = max(1, ih // 16)
    lums = []
    for sx in range(step_x // 2, iw, step_x):
        for sy in range(step_y // 2, ih, step_y):
            c = raw_surf.get_at((sx, sy))
            lums.append(0.299 * c.r + 0.587 * c.g + 0.114 * c.b)
    if not lums or (max(lums) - min(lums)) < 14.0:
        return False, []

    flat_anchors = []
    for clue in (clues_list or []):
        nx = clue.get("x")
        ny = clue.get("y")
        if not isinstance(nx, (int, float)) or not isinstance(ny, (int, float)):
            continue
        cx = max(12, min(iw - 13, int(round(float(nx) * iw))))
        cy = max(12, min(ih - 13, int(round(float(ny) * ih))))
        patch_vals = []
        rad = max(10, int(min(iw, ih) * 0.04))
        for dx in (-rad, -rad // 2, 0, rad // 2, rad):
            for dy in (-rad, -rad // 2, 0, rad // 2, rad):
                px = max(0, min(iw - 1, cx + dx))
                py = max(0, min(ih - 1, cy + dy))
                col = raw_surf.get_at((px, py))
                patch_vals.append(0.299 * col.r + 0.587 * col.g + 0.114 * col.b)
        if not patch_vals or (max(patch_vals) - min(patch_vals)) < 6.0:
            aid = clue.get("anchor_id")
            if aid:
                flat_anchors.append(aid)

    return True, flat_anchors


def _composite_missing_anchors_onto_scene(scene_surf, clues_list, missing_anchor_ids, src_size):
    """Composite crisp noir clue props cleanly at specific anchor pixels if absent or occluded."""
    if scene_surf is None or not missing_anchor_ids:
        return scene_surf
    w, h = scene_surf.get_size()
    target_ids = set(missing_anchor_ids)
    out = scene_surf.copy()
    for clue in (clues_list or []):
        if clue.get("anchor_id") not in target_ids:
            continue
        nx, ny = clue.get("x"), clue.get("y")
        if not isinstance(nx, (int, float)) or not isinstance(ny, (int, float)):
            continue
        px, py, _ = _image_point_to_surface_pixel(nx, ny, src_size, w, h)
        px = max(24, min(w - 24, px))
        py = max(24, min(h - 24, py))
        _draw_clue_prop_at_pixel(out, clue, px, py)
    return out


def load_image_any_format(path, size=None):
    if not path:
        return None
    try:
        img = pygame.image.load(path).convert_alpha()
    except (pygame.error, FileNotFoundError, OSError):
        return None
    if size:
        img = pygame.transform.smoothscale(img, size)
    return img


def _prepare_rounded_cover_surface(raw_img, target_w, target_h, radius=8):
    if raw_img is None:
        return None
    iw, ih = raw_img.get_size()
    if iw <= 0 or ih <= 0:
        return None
    scale = max(target_w / iw, target_h / ih)
    new_w = max(1, int(round(iw * scale)))
    new_h = max(1, int(round(ih * scale)))
    scaled = pygame.transform.smoothscale(raw_img, (new_w, new_h))
    sx = max(0, (new_w - target_w) // 2)
    sy = max(0, (new_h - target_h) // 2)
    cropped = scaled.subsurface(pygame.Rect(sx, sy, target_w, target_h)).copy().convert_alpha()

    if radius <= 0:
        return cropped

    mask = pygame.Surface((target_w, target_h), pygame.SRCALPHA)
    pygame.draw.rect(mask, (255, 255, 255, 255), (0, 0, target_w, target_h), border_radius=radius)
    rounded = pygame.Surface((target_w, target_h), pygame.SRCALPHA)
    rounded.blit(cropped, (0, 0))
    rounded.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
    return rounded


def _find_asset_path(*candidates):
    for p in candidates:
        if p and os.path.isfile(p):
            return p
    return None


def _load_scene_surface_with_meta(path, size=(SCENE_VIEW_RECT.width, SCENE_VIEW_RECT.height), case_data=None, missing_anchors=None):
    raw = load_image_any_format(path, None)
    if raw is not None:
        src_size = raw.get_size()
        cov = _prepare_rounded_cover_surface(raw, size[0], size[1], radius=8)
        if cov is not None:
            if missing_anchors and case_data:
                cov = _composite_missing_anchors_onto_scene(cov, case_data.get("clues", []), missing_anchors, src_size)
            return cov, src_size
    clues_list = (case_data or {}).get("clues", [])
    room_tmpl = ai_suspects.get_room_template((case_data or {}).get("room_type"))
    return _build_procedural_scene_surface(size[0], size[1], room_template=room_tmpl, clues_list=clues_list), size


crime_scene_image, crime_scene_source_size = _load_scene_surface_with_meta(DEFAULT_SCENE_PATH)
story_scene_image = _prepare_rounded_cover_surface(
    load_image_any_format(DEFAULT_SCENE_PATH, None), 316, 200, radius=6
)
story_page_images = [story_scene_image, story_scene_image, None, None]

CHAPTER_THUMB_W = 160
CHAPTER_THUMB_H = 82
CHAPTER_IMAGE_FILES = {
    1: "chapter_1.png",
    2: "chapter_2.png",
    3: "chapter_3.png",
    4: "chapter_4.png",
}

CHAPTER_IMAGES = {}
for _cid, _fname in CHAPTER_IMAGE_FILES.items():
    _raw = load_image_any_format(os.path.join(ASSETS_FOLDER, _fname), None)
    CHAPTER_IMAGES[_cid] = (
        _prepare_rounded_cover_surface(_raw, CHAPTER_THUMB_W, CHAPTER_THUMB_H, radius=6)
        if _raw is not None else None
    )

START_BG_PATH = _find_asset_path(
    os.path.join(ASSETS_FOLDER, "start.webp"),
    "start.webp",
)
START_BG_RAW = load_image_any_format(START_BG_PATH, None)
OFFICE_FALLBACK_BG = _build_procedural_office_backdrop()

MENU_BG_SURFACE = (
    _prepare_rounded_cover_surface(START_BG_RAW, WIDTH, HEIGHT, radius=0)
    if START_BG_RAW is not None else OFFICE_FALLBACK_BG
)
OFFICE_BG_SURFACE = (
    _prepare_rounded_cover_surface(
        load_image_any_format(DEFAULT_SCENE_PATH, None) or START_BG_RAW,
        WIDTH,
        HEIGHT,
        radius=0,
    )
    if (START_BG_RAW is not None or os.path.isfile(DEFAULT_SCENE_PATH))
    else OFFICE_FALLBACK_BG
)

MENU_OVERLAY_SURFACE = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
MENU_OVERLAY_SURFACE.fill((4, 7, 15, 76))

GAMEPLAY_BG_OVERLAY = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
GAMEPLAY_BG_OVERLAY.fill((4, 8, 17, 198))

SETTINGS_BG_OVERLAY = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
SETTINGS_BG_OVERLAY.fill((4, 7, 15, 212))

CASE_SELECT_BG_OVERLAY = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
CASE_SELECT_BG_OVERLAY.fill((4, 7, 15, 182))

_PROFILE_BG_PATH = _find_asset_path(
    os.path.join(ASSETS_FOLDER, "background_2.webp"),
    os.path.join(ASSETS_FOLDER, "background_2_465c3046.webp"),
    "background_2.webp",
    os.path.join("public", "assets", "aistudio", "background_2_465c3046.webp"),
)
PROFILE_BG_RAW = load_image_any_format(_PROFILE_BG_PATH, None)
PROFILE_BG_SURFACE = (
    _prepare_rounded_cover_surface(PROFILE_BG_RAW, WIDTH, HEIGHT, radius=0)
    if PROFILE_BG_RAW is not None else MENU_BG_SURFACE
)
PROFILE_BG_OVERLAY = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
PROFILE_BG_OVERLAY.fill((4, 7, 15, 62))


MUSIC_FILENAME = "detective_music.mp3"
MUSIC_PATH = os.path.join(ASSETS_FOLDER, MUSIC_FILENAME)

music_available = False
music_on = game_settings["music_enabled"]
music_started = False
_sfx_sounds = {}


def _make_tone_sound(freq_hz, duration_sec, decay=6.0):
    mixer_cfg = pygame.mixer.get_init()
    if not mixer_cfg:
        return None
    sample_rate, _fmt, channels = mixer_cfg
    count = max(1, int(sample_rate * duration_sec))
    buf = array.array("h")
    amp = 7800
    for i in range(count):
        t = i / sample_rate
        env = math.exp(-decay * t)
        val = int(amp * env * math.sin(2.0 * math.pi * freq_hz * t))
        val = max(-32767, min(32767, val))
        if channels >= 2:
            buf.append(val)
            buf.append(val)
        else:
            buf.append(val)
    return pygame.mixer.Sound(buffer=buf.tobytes())


def init_audio():
    global music_available
    try:
        if not pygame.mixer.get_init():
            pygame.mixer.init()
        if os.path.isfile(MUSIC_PATH):
            pygame.mixer.music.load(MUSIC_PATH)
            music_available = True
        _sfx_sounds["click"] = _make_tone_sound(620, 0.045, decay=45.0)
        _sfx_sounds["clue"] = _make_tone_sound(880, 0.16, decay=14.0)
        _sfx_sounds["error"] = _make_tone_sound(240, 0.14, decay=12.0)
    except Exception as exc:
        print(f"Audio init notice: {exc}")


def apply_audio_settings():
    global music_on, music_started
    master = game_settings["master_volume"]
    music_on = game_settings["music_enabled"]
    effective_music_vol = master * game_settings["music_volume"] if music_on else 0.0
    effective_sfx_vol = master * game_settings["sfx_volume"] if game_settings["sfx_enabled"] else 0.0

    if music_available:
        try:
            pygame.mixer.music.set_volume(effective_music_vol)
            if music_on and master > 0.0:
                if not music_started:
                    pygame.mixer.music.play(-1)
                    music_started = True
                else:
                    pygame.mixer.music.unpause()
            else:
                if music_started:
                    pygame.mixer.music.pause()
        except Exception:
            pass

    for snd in _sfx_sounds.values():
        if snd is not None:
            try:
                snd.set_volume(effective_sfx_vol)
            except Exception:
                pass


def toggle_music():
    if not music_available:
        game_settings["music_enabled"] = not game_settings["music_enabled"]
        pending_settings["music_enabled"] = game_settings["music_enabled"]
        save_settings(game_settings)
        return
    game_settings["music_enabled"] = not game_settings["music_enabled"]
    pending_settings["music_enabled"] = game_settings["music_enabled"]
    apply_audio_settings()
    save_settings(game_settings)


def play_sfx(name):
    if not game_settings["sfx_enabled"] or game_settings["master_volume"] <= 0.0:
        return
    snd = _sfx_sounds.get(name)
    if snd is not None:
        try:
            snd.play()
        except Exception:
            pass


init_audio()
apply_audio_settings()


NAV_ICON_SIZE = 34
NAV_HOME_CENTER = (766, 38)
NAV_JOURNAL_CENTER = (824, 38)
NAV_AI_CENTER = (884, 38)
NAV_SETTINGS_CENTER = (944, 38)

NAV_HOME_BTN = pygame.Rect(NAV_HOME_CENTER[0] - 20, NAV_HOME_CENTER[1] - 20, 40, 48)
NAV_JOURNAL_BTN = pygame.Rect(NAV_JOURNAL_CENTER[0] - 20, NAV_JOURNAL_CENTER[1] - 20, 40, 48)
NAV_AI_BTN = pygame.Rect(NAV_AI_CENTER[0] - 20, NAV_AI_CENTER[1] - 20, 40, 48)
NAV_SETTINGS_BTN = pygame.Rect(NAV_SETTINGS_CENTER[0] - 20, NAV_SETTINGS_CENTER[1] - 20, 40, 48)
NAV_AI_PILL_RECT = detective_icons.get_ai_status_pill_rect(NAV_AI_CENTER, size=NAV_ICON_SIZE)

GAMEPLAY_NAV_STATES = {
    "investigation",
    "chapter_select",
    "crime_scene",
    "suspects",
    "profile",
    "interrogation_select",
    "interrogation_dialogue",
    "accusation",
    "result",
    "journal",
    "robot_chat",
}


menu_title_font = pygame.font.SysFont("georgia", 62, bold=True)
menu_subtitle_font = pygame.font.SysFont("arial", 16)
menu_version_font = pygame.font.SysFont("arial", 12)
settings_title_font = pygame.font.SysFont("georgia", 38, bold=True)
settings_head_font = pygame.font.SysFont("georgia", 18, bold=True)
settings_label_font = pygame.font.SysFont("arial", 15)
settings_small_font = pygame.font.SysFont("arial", 13)
reset_title_font = pygame.font.SysFont("georgia", 30, bold=True)
case_card_title_font = pygame.font.SysFont("georgia", 18, bold=True)
case_card_desc_font = pygame.font.SysFont("arial", 13)
profile_title_font = pygame.font.SysFont("georgia", 36, bold=True)
profile_role_font = pygame.font.SysFont("georgia", 21, bold=True)
profile_desc_font = pygame.font.SysFont("arial", 13)
profile_identity_font = pygame.font.SysFont("georgia", 21, bold=True)
profile_input_font = pygame.font.SysFont("arial", 15)
profile_nav_label_font = pygame.font.SysFont("arial", 10, bold=True)

title_font = None
heading_font = None
subheading_font = None
interrogation_title_font = None
dialogue_font = None
dialogue_speaker_font = None
text_font = None
small_font = None
tiny_font = None
icon_label_font = None
button_font = None
book_title_font = None
book_heading_font = None
book_body_font = None
ink_font = None


def apply_text_size_settings():
    global title_font, heading_font, subheading_font, interrogation_title_font, dialogue_font, dialogue_speaker_font
    global text_font, small_font, tiny_font
    global icon_label_font, button_font, book_title_font, book_heading_font, book_body_font, ink_font
    delta = {"Small": -2, "Normal": 0, "Large": 2}.get(game_settings["text_size"], 0)
    title_font = pygame.font.SysFont("georgia", 34 + delta, bold=True)
    heading_font = pygame.font.SysFont("georgia", 25 + delta, bold=True)
    subheading_font = pygame.font.SysFont("georgia", 18 + max(-1, delta // 2), bold=True)
    interrogation_title_font = pygame.font.SysFont("georgia", 22 + max(-1, delta // 2), bold=True)
    dialogue_font = pygame.font.SysFont(["segoeui", "verdana", "arial"], 16 + delta)
    dialogue_speaker_font = pygame.font.SysFont(["segoeui", "arial"], 11 + max(-1, delta // 2), bold=True)
    text_font = pygame.font.SysFont("arial", 17 + delta)
    small_font = pygame.font.SysFont("arial", 14 + delta)
    tiny_font = pygame.font.SysFont("arial", 11 + max(-1, delta // 2), bold=True)
    icon_label_font = pygame.font.SysFont("arial", 9, bold=True)
    button_font = pygame.font.SysFont("arial", 15 + max(-1, delta // 2), bold=True)
    book_title_font = pygame.font.SysFont("georgia", 22 + max(-1, delta // 2), bold=True)
    book_heading_font = pygame.font.SysFont("georgia", 17 + max(-1, delta // 2), bold=True)
    book_body_font = pygame.font.SysFont("georgia", 14 + delta)
    ink_font = pygame.font.SysFont("georgia", 13 + max(-1, delta // 2), italic=True)


apply_text_size_settings()


start_menu_btn = pygame.Rect(388, 382, 224, 38)
select_case_menu_btn = pygame.Rect(388, 432, 224, 38)
load_menu_btn = pygame.Rect(388, 482, 224, 38)
exit_menu_btn = pygame.Rect(388, 532, 224, 38)

menu_music_button = pygame.Rect(892, 34, ICON_SIZE_MD, ICON_SIZE_MD)
menu_settings_button = pygame.Rect(938, 34, ICON_SIZE_MD, ICON_SIZE_MD)

SETTINGS_PANEL_RECT = pygame.Rect(145, 96, 710, 500)
SETTINGS_CLOSE_X_BTN = pygame.Rect(938, 34, ICON_SIZE_MD, ICON_SIZE_MD)
SLIDER_MASTER_RECT = pygame.Rect(318, 166, 144, 5)
TOGGLE_MUSIC_RECT = pygame.Rect(398, 218, 64, 24)
SLIDER_MUSIC_RECT = pygame.Rect(184, 266, 278, 5)
TOGGLE_SFX_RECT = pygame.Rect(398, 312, 64, 24)
SLIDER_SFX_RECT = pygame.Rect(184, 360, 278, 5)

TOGGLE_FULLSCREEN_RECT = pygame.Rect(754, 150, 64, 24)
DROPDOWN_RES_RECT = pygame.Rect(674, 190, 144, 28)
DROPDOWN_TEXT_RECT = pygame.Rect(674, 232, 144, 28)
SLIDER_SPEED_RECT = pygame.Rect(680, 330, 138, 5)
TOGGLE_HINTS_RECT = pygame.Rect(754, 366, 64, 24)
DROPDOWN_LANG_RECT = pygame.Rect(674, 450, 144, 28)

SETTINGS_RESET_BTN = pygame.Rect(310, 532, 170, 42)
SETTINGS_APPLY_BTN = pygame.Rect(520, 532, 170, 42)

RESET_MODAL_RECT = pygame.Rect(265, 195, 470, 260)
RESET_CANCEL_BTN = pygame.Rect(315, 384, 160, 42)
RESET_CONFIRM_BTN = pygame.Rect(525, 384, 160, 42)

CASE_PANEL_RECT = pygame.Rect(156, 28, 796, 594)
CASE_LIST_RECT = pygame.Rect(210, 100, 676, 404)
CASE_SCROLL_TRACK = pygame.Rect(910, 114, 6, 376)
CASE_SCROLL_UP_BTN = pygame.Rect(901, 94, 24, 18)
CASE_SCROLL_DN_BTN = pygame.Rect(901, 494, 24, 18)
CASE_SELECT_BTN = pygame.Rect(448, 540, 212, 44)
CASE_BACK_BTN = pygame.Rect(32, 24, 68, 66)
CASE_SETTINGS_BTN = pygame.Rect(32, 108, 68, 66)

BOOK_COVER_RECT = pygame.Rect(316, 118, 368, 442)
BOOK_START_BTN = pygame.Rect(410, 458, 180, 42)
BOOK_SPREAD_RECT = pygame.Rect(96, 112, 808, 448)
BOOK_PREV_BTN = pygame.Rect(518, 498, 106, 36)
BOOK_NEXT_BTN = pygame.Rect(694, 498, 180, 38)

CHAPTER_LIST_CARDS = [
    pygame.Rect(155, 114, 690, 100),
    pygame.Rect(155, 228, 690, 100),
    pygame.Rect(155, 342, 690, 100),
    pygame.Rect(155, 456, 690, 100),
]
STORY_INTRO_REOPEN_BTN = pygame.Rect(48, 580, 188, 38)
NEXT_CASE_BTN = pygame.Rect(796, 578, 166, 42)

CS_EXAMINE_SCENE_BTN = pygame.Rect(768, 108, 198, 40)
CS_EVIDENCE_LOG_BTN = pygame.Rect(768, 158, 198, 40)
CS_NOTES_BTN = pygame.Rect(768, 208, 198, 40)
CS_PROGRESS_RECT = pygame.Rect(768, 266, 198, 86)
CS_HINT_BOX_RECT = pygame.Rect(768, 366, 198, 194)
CS_NEXT_CHAPTER_BTN = pygame.Rect(768, 576, 198, 42)

CLUE_MODAL_RECT = pygame.Rect(140, 146, 592, 344)
CLUE_EXAMINE_BTN = pygame.Rect(184, 428, 224, 40)
CLUE_COLLECT_BTN = pygame.Rect(464, 428, 224, 40)
CLUE_MODAL_CLOSE_X = pygame.Rect(690, 160, 28, 28)

GALLERY_CARDS = [
    pygame.Rect(71, 136, 270, 404),
    pygame.Rect(365, 136, 270, 404),
    pygame.Rect(659, 136, 270, 404),
]
GALLERY_CARD_BTNS = [
    pygame.Rect(c.x + 24, c.bottom - 46, c.width - 48, 34) for c in GALLERY_CARDS
]
PREV_CHAPTER_BTN = pygame.Rect(40, 578, 200, 40)
NEXT_CHAPTER_BTN = pygame.Rect(760, 578, 200, 40)

PROFILE_LEFT_CARD = pygame.Rect(128, 134, 238, 428)
PROFILE_RIGHT_CARD = pygame.Rect(384, 134, 488, 428)
PROFILE_CLOSE_X_BTN = pygame.Rect(PROFILE_RIGHT_CARD.right - 44, PROFILE_RIGHT_CARD.y + 14, 30, 30)

CHAT_PANEL_RECT = pygame.Rect(112, 92, 776, 456)
CHAT_BACK_TO_BTN = pygame.Rect(38, 570, 196, 42)
CHAT_INPUT_BAR_RECT = pygame.Rect(246, 570, 536, 42)
CHAT_SEND_BTN = pygame.Rect(796, 570, 152, 42)

VOTE_INFO_CARD = pygame.Rect(42, 150, 206, 202)
VOTE_CARDS = [
    pygame.Rect(272, 150, 212, 348),
    pygame.Rect(504, 150, 212, 348),
    pygame.Rect(736, 150, 212, 348),
]
VOTE_CONFIRM_BTN = pygame.Rect(496, 520, 228, 42)

RESULT_VERDICT_CARD = pygame.Rect(42, 148, 306, 376)
RESULT_CULPRIT_CARD = pygame.Rect(366, 148, 222, 376)
RESULT_SUMMARY_CARD = pygame.Rect(606, 148, 352, 376)
RESULT_END_CASE_BTN = pygame.Rect(760, 578, 200, 40)

JNAV_BACK_CENTER = (44, 34)
JNAV_HOME_CENTER = (102, 34)
JNAV_JOURNAL_CENTER = (164, 34)
JNAV_AI_CENTER = (882, 34)
JNAV_SETTINGS_CENTER = (946, 34)
JNAV_BACK_BTN = pygame.Rect(JNAV_BACK_CENTER[0] - 22, JNAV_BACK_CENTER[1] - 20, 44, 50)
JNAV_HOME_BTN = pygame.Rect(JNAV_HOME_CENTER[0] - 22, JNAV_HOME_CENTER[1] - 20, 44, 50)
JNAV_JOURNAL_BTN = pygame.Rect(JNAV_JOURNAL_CENTER[0] - 28, JNAV_JOURNAL_CENTER[1] - 20, 56, 50)
JNAV_AI_BTN = pygame.Rect(JNAV_AI_CENTER[0] - 24, JNAV_AI_CENTER[1] - 20, 48, 50)
JNAV_SETTINGS_BTN = pygame.Rect(JNAV_SETTINGS_CENTER[0] - 22, JNAV_SETTINGS_CENTER[1] - 20, 44, 50)
JNAV_AI_PILL_RECT = detective_icons.get_ai_status_pill_rect(JNAV_AI_CENTER, size=NAV_ICON_SIZE)

JOURNAL_LEFT_PANEL = pygame.Rect(24, 92, 376, 536)
JOURNAL_RIGHT_PANEL = pygame.Rect(414, 92, 562, 536)
JOURNAL_PARCHMENT_RECT = pygame.Rect(38, 138, 348, 476)
JOURNAL_INPUT_RECT = pygame.Rect(50, 146, 324, 118)
JOURNAL_CANCEL_EDIT_BTN = pygame.Rect(172, 270, 72, 28)
JOURNAL_ADD_BTN = pygame.Rect(252, 270, 120, 28)
JOURNAL_NOTES_LIST_RECT = pygame.Rect(48, 326, 320, 278)
JOURNAL_NOTES_SCROLL_TRACK = pygame.Rect(374, 328, 5, 274)
JOURNAL_THEORY_RECT = pygame.Rect(430, 140, 524, 404)
JOURNAL_THEORY_SCROLL_TRACK = pygame.Rect(958, 142, 5, 400)
JOURNAL_CLEAR_BTN = pygame.Rect(508, 556, 154, 34)
JOURNAL_ANALYZE_BTN = pygame.Rect(676, 554, 206, 38)

clues_close_button = pygame.Rect(872, 58, 34, 34)

profile_home_button = pygame.Rect(28, 22, ICON_SIZE_MD, ICON_SIZE_MD)
profile_music_button = pygame.Rect(890, 22, ICON_SIZE_MD, ICON_SIZE_MD)
profile_settings_button = pygame.Rect(938, 22, ICON_SIZE_MD, ICON_SIZE_MD)

DETECTIVE_ROLES = [
    {
        "id": "analyst",
        "title": "THE ANALYST",
        "description": "Observant and logical.",
        "rect": pygame.Rect(68, 76, 258, 376),
        "portrait_file": "picture_1.jpg",
    },
    {
        "id": "shadow",
        "title": "THE SHADOW",
        "description": "Quiet and mysterious.",
        "rect": pygame.Rect(371, 76, 258, 376),
        "portrait_file": "picture_2.jpg",
    },
    {
        "id": "veteran",
        "title": "THE VETERAN",
        "description": "Experienced and fearless.",
        "rect": pygame.Rect(674, 76, 258, 376),
        "portrait_file": "picture_2.jpg",
    },
]

profile_name_rect = pygame.Rect(184, 546, 404, 42)
profile_submit_btn = pygame.Rect(604, 546, 212, 42)


def draw_text(text, font, color, center):
    img = font.render(str(text), True, color)
    screen.blit(img, img.get_rect(center=center))


def draw_text_left(text, font, color, pos):
    img = font.render(str(text), True, color)
    screen.blit(img, pos)


def _break_long_word(word, font, max_width):
    if font.size(word)[0] <= max_width or max_width <= 12:
        return [word]
    parts = []
    chunk = ""
    for ch in word:
        candidate = chunk + ch
        if font.size(candidate)[0] <= max_width:
            chunk = candidate
        else:
            if chunk:
                parts.append(chunk)
            chunk = ch
    if chunk:
        parts.append(chunk)
    return parts or [word]


def wrap_text(text, font, max_width):
    lines = []
    safe_width = max(40, int(max_width))
    for paragraph in str(text).split("\n"):
        paragraph = paragraph.strip()
        if not paragraph:
            lines.append("")
            continue
        words = paragraph.split(" ")
        current = ""
        for word in words:
            if not word:
                continue
            if font.size(word)[0] > safe_width:
                if current:
                    lines.append(current)
                    current = ""
                broken = _break_long_word(word, font, safe_width)
                lines.extend(broken[:-1])
                current = broken[-1]
                continue
            test = (current + " " + word).strip()
            if font.size(test)[0] <= safe_width:
                current = test
            else:
                if current:
                    lines.append(current)
                current = word
        if current:
            lines.append(current)
    return lines


def _ellipsize_to_width(text, font, max_w):
    txt = str(text or "").strip()
    if not txt or font.size(txt)[0] <= max_w:
        return txt
    ell = "..."
    if font.size(ell)[0] >= max_w:
        return ell
    words = txt.split(" ")
    while len(words) > 1:
        candidate = " ".join(words[:-1]).rstrip(" ,.;:-") + ell
        if font.size(candidate)[0] <= max_w:
            return candidate
        words.pop()
    trimmed = txt
    while len(trimmed) > 1 and font.size(trimmed + ell)[0] > max_w:
        trimmed = trimmed[:-1]
    return (trimmed.rstrip() + ell) if trimmed else ell


def _fit_wrapped_lines(text, font_list, max_w, max_h, extra_gap=3, max_lines=None):
    """Wrap text using the largest font in font_list that fits inside (max_w, max_h),
    falling back cleanly with word-boundary ellipsis only if even the smallest font overflows.
    """
    clean = " ".join(str(text or "").split()).strip()
    if not font_list:
        return small_font, [clean] if clean else [], small_font.get_linesize() + extra_gap

    chosen_font = font_list[-1]
    chosen_lines = []
    chosen_lh = chosen_font.get_linesize() + extra_gap

    for idx, fnt in enumerate(font_list):
        lh = fnt.get_linesize() + extra_gap
        lines = wrap_text(clean, fnt, max_w) if clean else []
        fit_count = len(lines) <= (max_lines if max_lines is not None else 10**6)
        fit_height = (len(lines) * lh) <= max_h
        if fit_count and fit_height:
            return fnt, lines, lh
        if idx == len(font_list) - 1:
            chosen_font = fnt
            chosen_lines = lines
            chosen_lh = lh

    cap = max(1, max_h // max(1, chosen_lh))
    if max_lines is not None:
        cap = min(cap, max_lines)
    if len(chosen_lines) > cap:
        kept = chosen_lines[:cap]
        kept[-1] = _ellipsize_to_width(kept[-1], chosen_font, max_w)
        return chosen_font, kept, chosen_lh
    return chosen_font, chosen_lines, chosen_lh


def _draw_notched_gold_border(rect, color=GOLD_BORDER, notch=NOTCH_OUTER, width=BORDER_THIN):
    l, t, r, b = rect.left, rect.top, rect.right, rect.bottom
    pts = [
        (l + notch, t), (r - notch, t),
        (r - notch, t + notch), (r, t + notch),
        (r, b - notch), (r - notch, b - notch),
        (r - notch, b), (l + notch, b),
        (l + notch, b - notch), (l, b - notch),
        (l, t + notch), (l + notch, t + notch),
    ]
    pygame.draw.polygon(screen, color, pts, width)


def _draw_antique_panel(rect, alpha=PANEL_OVERLAY_ALPHA, fill_rgb=PANEL_NAVY):
    panel_bg = pygame.Surface(rect.size, pygame.SRCALPHA)
    panel_bg.fill((*fill_rgb, alpha))
    screen.blit(panel_bg, rect.topleft)
    _draw_notched_gold_border(rect, GOLD_BORDER, notch=NOTCH_OUTER, width=BORDER_THIN)
    _draw_notched_gold_border(rect.inflate(-10, -10), GOLD_BORDER_INNER, notch=NOTCH_INNER, width=BORDER_THIN)


def _draw_ornamental_divider(cx, y, half_w=120):
    pygame.draw.line(screen, GOLD_BORDER, (cx - half_w, y), (cx - 14, y), 1)
    pygame.draw.line(screen, GOLD_BORDER, (cx + 14, y), (cx + half_w, y), 1)
    pygame.draw.circle(screen, GOLD_LIGHT, (cx, y), 2)
    pygame.draw.arc(screen, GOLD_BORDER, (cx - 14, y - 4, 12, 8), 0, math.pi, 1)
    pygame.draw.arc(screen, GOLD_BORDER, (cx + 2, y - 4, 12, 8), 0, math.pi, 1)


def _draw_menu_frame():
    _draw_notched_gold_border(pygame.Rect(14, 14, WIDTH - 28, HEIGHT - 28), GOLD_BORDER, notch=12, width=BORDER_THIN)


def _make_vertical_gradient(w, h, top_rgb, bottom_rgb):
    surf = pygame.Surface((w, h))
    denom = max(1, h - 1)
    for y in range(h):
        t = y / denom
        r = int(top_rgb[0] + (bottom_rgb[0] - top_rgb[0]) * t)
        g = int(top_rgb[1] + (bottom_rgb[1] - top_rgb[1]) * t)
        b = int(top_rgb[2] + (bottom_rgb[2] - top_rgb[2]) * t)
        pygame.draw.line(surf, (r, g, b), (0, y), (w, y))
    return surf


def _build_gold_title_surfaces(text, font):
    white_text = font.render(text, True, (255, 255, 255)).convert_alpha()
    w, h = white_text.get_size()
    grad = pygame.Surface((w, h))
    mid = max(1, h // 2)
    grad.blit(_make_vertical_gradient(w, mid, GOLD_GRAD_TOP, GOLD_GRAD_MID), (0, 0))
    grad.blit(_make_vertical_gradient(w, max(1, h - mid), GOLD_GRAD_MID, GOLD_GRAD_BOT), (0, mid))
    white_text.blit(grad, (0, 0), special_flags=pygame.BLEND_RGB_MULT)

    shadow = font.render(text, True, (8, 10, 18)).convert_alpha()
    shadow.set_alpha(185)
    return white_text, shadow


def _build_pill_button_surface(rect, text, primary=False, hovered=False, dark_text_on_primary=True, disabled=False):
    pad = 10
    scale = 2
    sw = (rect.width + pad * 2) * scale
    sh = (rect.height + pad * 2) * scale
    bw = rect.width * scale
    bh = rect.height * scale
    bx = pad * scale
    by = pad * scale
    br = bh // 2

    canvas = pygame.Surface((sw, sh), pygame.SRCALPHA)

    if disabled:
        top_c, bot_c = (14, 20, 34), (8, 12, 22)
        border_c = (*GOLD_BORDER_INNER, 180)
        txt_color = TEXT_MUTED
    elif primary:
        glow_alpha = 68 if hovered else 46
        for i in range(4):
            g_rect = pygame.Rect(bx - (4 - i) * 3, by - (4 - i) * 3, bw + (4 - i) * 6, bh + (4 - i) * 6)
            pygame.draw.rect(canvas, (*GOLD_LIGHT, glow_alpha // (i + 1)), g_rect, border_radius=br + 12)
        top_c = GOLD_GRAD_TOP if hovered else (224, 188, 114)
        bot_c = (182, 140, 70) if hovered else GOLD_GRAD_BOT
        border_c = (*GOLD_GRAD_TOP, 235)
        txt_color = TEXT_DARK if dark_text_on_primary else (252, 248, 236)
    else:
        pygame.draw.rect(canvas, (0, 0, 0, 95), pygame.Rect(bx, by + 4, bw, bh), border_radius=br)
        if hovered:
            pygame.draw.rect(canvas, (*GOLD_ANTIQUE, 32), pygame.Rect(bx - 4, by - 4, bw + 8, bh + 8), border_radius=br + 4)
        top_c = (21, 32, 54) if hovered else (12, 19, 34)
        bot_c = (11, 18, 32) if hovered else (6, 10, 20)
        border_c = (*GOLD_LIGHT, 220) if hovered else (*GOLD_BORDER, 200)
        txt_color = GOLD_LIGHT if hovered else TEXT_SOFT_WHITE

    grad = _make_vertical_gradient(bw, bh, top_c, bot_c).convert_alpha()
    mask = pygame.Surface((bw, bh), pygame.SRCALPHA)
    pygame.draw.rect(mask, (255, 255, 255, 255), (0, 0, bw, bh), border_radius=br)
    pill = pygame.Surface((bw, bh), pygame.SRCALPHA)
    pill.blit(grad, (0, 0))
    pill.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)

    pygame.draw.rect(
        pill,
        (255, 245, 215, 45 if (primary and not disabled) else 18),
        (4, 2, bw - 8, bh - 4),
        2,
        border_radius=br,
    )
    canvas.blit(pill, (bx, by))
    pygame.draw.rect(canvas, border_c, (bx, by, bw, bh), 2, border_radius=br)

    hi_font = pygame.font.SysFont("arial", 28, bold=(primary or disabled))
    txt_img = hi_font.render(text, True, txt_color).convert_alpha()
    tx = bx + (bw - txt_img.get_width()) // 2
    ty = by + (bh - txt_img.get_height()) // 2
    if not (primary and dark_text_on_primary and not disabled):
        shadow_img = hi_font.render(text, True, (15, 12, 8)).convert_alpha()
        shadow_img.set_alpha(120)
        canvas.blit(shadow_img, (tx, ty + 2))
    canvas.blit(txt_img, (tx, ty))
    return pygame.transform.smoothscale(canvas, (rect.width + pad * 2, rect.height + pad * 2))


_PILL_SURF_CACHE = {}


def draw_gold_pill(rect, text, *, primary=False, enabled=True, dark_text_on_primary=True, locked_icon=False):
    hover = enabled and rect.collidepoint(get_mouse_pos())
    key = (rect.width, rect.height, text, primary, hover, enabled, dark_text_on_primary, locked_icon)
    surf = _PILL_SURF_CACHE.get(key)
    if surf is None:
        label = ("   " + text) if locked_icon else text
        surf = _build_pill_button_surface(
            rect,
            label,
            primary=primary,
            hovered=hover,
            dark_text_on_primary=dark_text_on_primary,
            disabled=(not enabled),
        )
        _PILL_SURF_CACHE[key] = surf
    screen.blit(surf, (rect.x - 10, rect.y - 10))
    if locked_icon and not enabled:
        detective_icons.draw_lock_icon(screen, (rect.x + 26, rect.centery), size=14, color=TEXT_MUTED)


def draw_gameplay_backdrop():
    screen.blit(OFFICE_BG_SURFACE, (0, 0))
    screen.blit(GAMEPLAY_BG_OVERLAY, (0, 0))
    _draw_menu_frame()


def draw_gameplay_header(left_label, center_title, subtitle=None, title_font_override=None, max_title_w=520, compact=False):
    if left_label:
        draw_text_left(left_label, heading_font, GOLD_WARM, (34, 24 if compact else 26))
    if center_title:
        use_font = title_font_override or title_font
        title_surf, shadow_surf = _build_gold_title_surfaces(center_title, use_font)
        if title_surf.get_width() > max_title_w and max_title_w > 80:
            scale = max_title_w / title_surf.get_width()
            new_size = (max(1, int(title_surf.get_width() * scale)), max(1, int(title_surf.get_height() * scale)))
            title_surf = pygame.transform.smoothscale(title_surf, new_size)
            shadow_surf = pygame.transform.smoothscale(shadow_surf, new_size)
        tr = title_surf.get_rect(center=(500, 28 if compact else 36))
        screen.blit(shadow_surf, (tr.x + 2, tr.y + 2))
        screen.blit(title_surf, tr.topleft)
    if subtitle:
        draw_text(subtitle, small_font, GOLD_ANTIQUE, (500, 52 if compact else 66))
        _draw_ornamental_divider(500, 72 if compact else 84, half_w=136)
    else:
        _draw_ornamental_divider(500, 56 if compact else 68, half_w=136)


def draw_global_top_nav():
    """Draw the exact 4 antique-gold top-right medallions in order:
    HOME | JOURNAL | AI ASSISTANT (w/ independent ON/OFF pill) | SETTINGS.
    """
    mpos = get_mouse_pos()

    h_hover = NAV_HOME_BTN.collidepoint(mpos)
    detective_icons.draw_home_icon(screen, NAV_HOME_CENTER, size=NAV_ICON_SIZE, hover=h_hover)
    draw_text("HOME", icon_label_font, GOLD_LIGHT if h_hover else TEXT_MUTED, (NAV_HOME_CENTER[0], NAV_HOME_CENTER[1] + 24))

    j_hover = NAV_JOURNAL_BTN.collidepoint(mpos)
    detective_icons.draw_case_journal_icon(screen, NAV_JOURNAL_CENTER, size=NAV_ICON_SIZE, hover=j_hover)
    draw_text("JOURNAL", icon_label_font, GOLD_LIGHT if j_hover else TEXT_MUTED, (NAV_JOURNAL_CENTER[0], NAV_JOURNAL_CENTER[1] + 24))

    ai_on = bool(game_settings["ai_hints_enabled"])
    pill_hover = NAV_AI_PILL_RECT.collidepoint(mpos)
    ai_hover = NAV_AI_BTN.collidepoint(mpos) and not pill_hover
    detective_icons.draw_ai_assistant_icon(
        screen,
        NAV_AI_CENTER,
        size=NAV_ICON_SIZE,
        hover=(ai_hover or pill_hover),
        active=ai_on,
        show_status_pill=True,
    )
    ai_label = "AI ASSISTANT"
    draw_text(ai_label, icon_label_font, GOLD_LIGHT if (ai_hover or ai_on) else TEXT_MUTED, (NAV_AI_CENTER[0], NAV_AI_CENTER[1] + 24))

    s_hover = NAV_SETTINGS_BTN.collidepoint(mpos)
    detective_icons.draw_settings_icon(screen, NAV_SETTINGS_CENTER, size=NAV_ICON_SIZE, hover=s_hover)
    draw_text("SETTINGS", icon_label_font, GOLD_LIGHT if s_hover else TEXT_MUTED, (NAV_SETTINGS_CENTER[0], NAV_SETTINGS_CENTER[1] + 24))


MENU_TITLE_SURF, MENU_TITLE_SHADOW = _build_gold_title_surfaces("AI DETECTIVE", menu_title_font)
SETTINGS_TITLE_SURF, SETTINGS_TITLE_SHADOW = _build_gold_title_surfaces("SETTINGS", settings_title_font)
RESET_TITLE_SURF, RESET_TITLE_SHADOW = _build_gold_title_surfaces("RESET SETTINGS", reset_title_font)
CASE_SEL_TITLE_SURF, CASE_SEL_TITLE_SHADOW = _build_gold_title_surfaces("CASE SELECTION", settings_title_font)
PROFILE_TITLE_SURF, PROFILE_TITLE_SHADOW = _build_gold_title_surfaces("CHOOSE YOUR DETECTIVE", profile_title_font)
IDENTITY_TITLE_SURF, IDENTITY_TITLE_SHADOW = _build_gold_title_surfaces("CREATE YOUR IDENTITY", profile_identity_font)

MENU_SUB_TEXT = "EVERY CLUE HIDES A SECRET"
MENU_SUB_SHADOW = menu_subtitle_font.render(MENU_SUB_TEXT, True, (8, 10, 18)).convert_alpha()
MENU_SUB_SHADOW.set_alpha(180)
MENU_SUB_SURF = menu_subtitle_font.render(MENU_SUB_TEXT, True, TEXT_SOFT_WHITE).convert_alpha()


class MultilineInput:
    def __init__(self, rect, font, placeholder="", max_length=1500):
        self.rect = pygame.Rect(rect)
        self.font = font
        self.placeholder = placeholder
        self.max_length = max_length
        self.text = ""
        self.active = False
        self.cursor = 0
        self.scroll_offset = 0
        self.caret_blink = 0.0

    def _inner_rect(self):
        return self.rect.inflate(-16, -12)

    def _wrap(self):
        inner = self._inner_rect()
        if not self.text:
            return [""]
        lines = []
        for raw_line in self.text.split("\n"):
            words = raw_line.split(" ")
            current = ""
            for word in words:
                test = (current + " " + word) if current else word
                if self.font.size(test)[0] <= inner.width:
                    current = test
                else:
                    if current:
                        lines.append(current)
                    current = word
            lines.append(current if current else "")
        return lines if lines else [""]

    def _line_height(self):
        return self.font.get_linesize() + 2

    def _total_text_height(self):
        return max(1, len(self._wrap())) * self._line_height()

    def _cursor_to_line_col(self, index):
        if index <= 0:
            return 0, 0
        consumed = 0
        raw_lines = self.text.split("\n")
        for line_idx, line in enumerate(raw_lines):
            if consumed + len(line) >= index:
                return line_idx, index - consumed
            consumed += len(line) + 1
        return len(raw_lines) - 1, len(raw_lines[-1]) if raw_lines else 0

    def _index_from_line_col(self, line_idx, col):
        raw_lines = self.text.split("\n")
        line_idx = max(0, min(line_idx, len(raw_lines) - 1))
        consumed = sum(len(l) + 1 for l in raw_lines[:line_idx])
        return consumed + max(0, min(col, len(raw_lines[line_idx])))

    def insert(self, s):
        remaining = self.max_length - len(self.text)
        if remaining <= 0:
            return
        s = s[:remaining]
        self.text = self.text[:self.cursor] + s + self.text[self.cursor:]
        self.cursor += len(s)

    def backspace(self):
        if self.cursor > 0:
            self.text = self.text[:self.cursor - 1] + self.text[self.cursor:]
            self.cursor -= 1

    def delete(self):
        if self.cursor < len(self.text):
            self.text = self.text[:self.cursor] + self.text[self.cursor + 1:]

    def click(self, pos):
        return self.rect.collidepoint(pos)

    def handle_keydown(self, event):
        mods = getattr(event, "mod", 0) or pygame.key.get_mods()
        ctrl = bool(mods & (pygame.KMOD_CTRL | getattr(pygame, "KMOD_META", 0)))
        if ctrl and event.key == pygame.K_c:
            if self.text:
                _clipboard_set_text(self.text)
            return True
        if ctrl and event.key == pygame.K_x:
            if self.text:
                _clipboard_set_text(self.text)
                self.text = ""
                self.cursor = 0
            return True
        if ctrl and event.key == pygame.K_v:
            pasted = _clipboard_get_text().replace("\r\n", "\n").replace("\r", "\n")
            if pasted:
                self.insert(pasted)
            return True
        if ctrl and event.key == pygame.K_a:
            self.cursor = len(self.text)
            return True
        if event.key == pygame.K_BACKSPACE:
            self.backspace()
        elif event.key == pygame.K_DELETE:
            self.delete()
        elif event.key == pygame.K_LEFT:
            self.cursor = max(0, self.cursor - 1)
        elif event.key == pygame.K_RIGHT:
            self.cursor = min(len(self.text), self.cursor + 1)
        elif event.key == pygame.K_HOME:
            li, _ = self._cursor_to_line_col(self.cursor)
            self.cursor = self._index_from_line_col(li, 0)
        elif event.key == pygame.K_END:
            li, _ = self._cursor_to_line_col(self.cursor)
            raw_lines = self.text.split("\n")
            self.cursor = self._index_from_line_col(li, len(raw_lines[li]))
        elif event.key == pygame.K_RETURN:
            self.insert("\n")
        else:
            return False
        return True

    def handle_textinput(self, text):
        self.insert(text)

    def draw(self, target_surf):
        pygame.draw.rect(target_surf, INPUT_NAVY, self.rect, border_radius=8)
        border = GOLD_LIGHT if self.active else GOLD_BORDER_INNER
        pygame.draw.rect(target_surf, border, self.rect, 1 if not self.active else 2, border_radius=8)

        inner = self._inner_rect()
        target_surf.set_clip(inner)
        if not self.text and not self.active:
            draw_text_left(self.placeholder, self.font, TEXT_MUTED, (inner.x + 2, inner.y + 2))
        else:
            wrapped = self._wrap()
            lh = self._line_height()
            max_lines = max(1, inner.height // lh)
            visible_lines = wrapped[-max_lines:]
            y = inner.y + 2
            for line in visible_lines:
                draw_text_left(line, self.font, TEXT_SOFT_WHITE, (inner.x + 2, y))
                y += lh
            if self.active and (pygame.time.get_ticks() // 500) % 2 == 0:
                last_line = visible_lines[-1] if visible_lines else ""
                cx = min(inner.right - 3, inner.x + 2 + self.font.size(last_line)[0])
                cy = inner.y + 2 + max(0, len(visible_lines) - 1) * lh
                pygame.draw.line(target_surf, GOLD_LIGHT, (cx, cy), (cx, cy + self.font.get_height()), 2)
        target_surf.set_clip(None)


detective_profile = {"name": "", "age": "", "gender": None, "role_id": None, "role_title": ""}
profile_name_text = ""
profile_active_field = None
profile_error = ""
profile_confirm_message = ""
profile_confirm_timer = 0.0
profile_confirm_locked = False
profile_launch_on_confirm = False
case_select_return_state = "menu"
case_select_launch_on_confirm = False

CASE_TYPE_DEFINITIONS = [
    {
        "id": "theft",
        "name": "theft",
        "description": "Investigate stolen valuables, hidden motives, and insider access.",
        "filenames": ["theft.png"],
    },
    {
        "id": "murder",
        "name": "murder",
        "description": "Uncover the truth behind a suspicious death and conflicting alibis.",
        "filenames": ["murder.png"],
    },
    {
        "id": "arson",
        "name": "arson",
        "description": "Trace the origin of a suspicious fire and who gained from the ashes.",
        "filenames": ["arson.png"],
    },
    {
        "id": "missing_person",
        "name": "missing_person",
        "description": "Follow the last known timeline and clues left behind by someone missing.",
        "filenames": ["missing_pesson.png", "missing_person.png"],
    },
    {
        "id": "blackmail",
        "name": "blackmail",
        "description": "Expose secret threats, hidden letters, and what someone paid to hide.",
        "filenames": ["blackmail.png"],
    },
    {
        "id": "fraud",
        "name": "fraud",
        "description": "Examine altered records, forged signatures, and financial lies.",
        "filenames": ["fraud.png"],
    },
]

selected_case_type = None
pending_case_type = None
case_select_scroll = 0
case_select_notice = ""
dragging_case_scroll = False


def has_selected_case():
    return selected_case_type in {item["id"] for item in CASE_TYPE_DEFINITIONS}


def open_case_selection_screen(return_state="menu", launch_on_confirm=False):
    global pending_case_type, case_select_notice, case_select_scroll
    global case_select_return_state, case_select_launch_on_confirm, game_state
    pending_case_type = selected_case_type if has_selected_case() else None
    case_select_notice = ""
    case_select_scroll = 0
    case_select_return_state = return_state
    case_select_launch_on_confirm = launch_on_confirm
    game_state = "case_select"


CASE_THUMB_W = 152
CASE_THUMB_H = 56


def _find_actual_case_png(candidate_filenames):
    for directory in (ASSETS_FOLDER, os.path.join(ASSETS_FOLDER, "cases"), "."):
        if not os.path.isdir(directory):
            continue
        for fname in candidate_filenames:
            direct_path = os.path.join(directory, fname)
            if os.path.isfile(direct_path):
                return direct_path
        try:
            entries = os.listdir(directory)
        except OSError:
            entries = []
        lowered_map = {e.lower(): e for e in entries}
        for fname in candidate_filenames:
            match = lowered_map.get(fname.lower())
            if match:
                full = os.path.join(directory, match)
                if os.path.isfile(full):
                    return full
    return None


def _load_case_thumbnail(item):
    path = _find_actual_case_png(item["filenames"])
    if not path:
        return None
    raw = load_image_any_format(path, None)
    return _prepare_rounded_cover_surface(raw, CASE_THUMB_W, CASE_THUMB_H, radius=0) if raw else None


CASE_THUMBNAILS = {item["id"]: _load_case_thumbnail(item) for item in CASE_TYPE_DEFINITIONS}


current_case = ai_suspects._case_fallback(case_type="theft")
current_story_book = ai_suspects._build_offline_story_book_intro(current_case)
case_file_number = 1

SUSPECT_COLORS = [(125, 54, 68), (55, 85, 115), (100, 100, 105)]
SUSPECT_IMAGES = ["emma.png", "daniel.png", "victor.png"]
suspects = []
clues = []


def _norm_hotspot_to_rect(hotspot):
    nx, ny, nw, nh = hotspot
    rx = int(round(SCENE_VIEW_RECT.x + nx * SCENE_VIEW_RECT.width))
    ry = int(round(SCENE_VIEW_RECT.y + ny * SCENE_VIEW_RECT.height))
    rw = max(56, int(round(nw * SCENE_VIEW_RECT.width)))
    rh = max(56, int(round(nh * SCENE_VIEW_RECT.height)))
    return pygame.Rect(rx, ry, rw, rh).clamp(SCENE_VIEW_RECT.inflate(-16, -16))


def _image_anchor_to_scene_rect(clue, src_size=None):
    nx = clue.get("x")
    ny = clue.get("y")
    radius = clue.get("hotspot_radius", 0.085)
    if isinstance(nx, (int, float)) and isinstance(ny, (int, float)):
        use_src = src_size or crime_scene_source_size or (SCENE_VIEW_RECT.width, SCENE_VIEW_RECT.height)
        px, py, min_dim = _image_point_to_surface_pixel(nx, ny, use_src, SCENE_VIEW_RECT.width, SCENE_VIEW_RECT.height)
        rad_px = max(32, int(round(float(radius) * min_dim)))
        rect = pygame.Rect(
            SCENE_VIEW_RECT.x + px - rad_px,
            SCENE_VIEW_RECT.y + py - rad_px,
            rad_px * 2,
            rad_px * 2,
        )
        return rect.clamp(SCENE_VIEW_RECT.inflate(-14, -14))
    hs = clue.get("hotspot") or list(ai_suspects.SCENE_ZONE_PRESETS.get(clue.get("zone", "left_desk"), (0.10, 0.51, 0.18, 0.22)))
    return _norm_hotspot_to_rect(hs)


def _sync_suspects_and_clues(case_data, suspect_image_paths=None):
    global suspects, clues
    suspects.clear()
    for i, cs in enumerate(case_data.get("suspects", [])[:3]):
        gen_path = suspect_image_paths[i] if (suspect_image_paths and i < len(suspect_image_paths)) else None
        raw = load_image_any_format(gen_path, None) if gen_path else None
        if raw is None and i < len(SUSPECT_IMAGES):
            raw = load_image_any_format(os.path.join(ASSETS_FOLDER, SUSPECT_IMAGES[i]), None)
        portrait = _prepare_rounded_cover_surface(raw, 180, 196, radius=8) if raw else None
        suspects.append({
            "name": cs.get("name", f"Suspect {i + 1}"),
            "age": cs.get("age", 36),
            "role": cs.get("role", "Associate"),
            "occupation": cs.get("occupation", cs.get("role", "Associate")),
            "relationship": cs.get("relationship", "Connected to the case"),
            "personality": cs.get("personality", ""),
            "background": cs.get("background", ""),
            "first_impression": cs.get("first_impression", ""),
            "description": cs.get("description", []),
            "color": SUSPECT_COLORS[i % len(SUSPECT_COLORS)],
            "image": portrait,
        })

    clues.clear()
    ai_suspects.validate_case_hotspots(case_data)
    ai_suspects.build_scene_layout(case_data)
    for i, cc in enumerate(case_data.get("clues", [])[:4]):
        cname = cc.get("clue_name") or cc.get("name") or f"Clue {i + 1}"
        zone = cc.get("zone") or ai_suspects.ZONE_ORDER[i % 4]
        hs = cc.get("hotspot") or list(ai_suspects.SCENE_ZONE_PRESETS.get(zone, (0.10, 0.51, 0.18, 0.22)))
        rect = _image_anchor_to_scene_rect(cc, src_size=crime_scene_source_size)
        thumb = None
        rel_rect = pygame.Rect(
            max(0, rect.x - SCENE_VIEW_RECT.x),
            max(0, rect.y - SCENE_VIEW_RECT.y),
            min(rect.width, SCENE_VIEW_RECT.width),
            min(rect.height, SCENE_VIEW_RECT.height),
        )
        try:
            clipped = rel_rect.clip(crime_scene_image.get_rect())
            if clipped.width > 12 and clipped.height > 12:
                thumb = pygame.transform.smoothscale(
                    crime_scene_image.subsurface(clipped).copy(),
                    (200, 146),
                )
        except Exception:
            thumb = None
        clues.append({
            "clue_id": cc.get("clue_id", f"clue_{i + 1}"),
            "name": cname,
            "clue_name": cname,
            "description": cc.get("description", []),
            "examine_detail": cc.get(
                "examine_detail",
                "Closer inspection confirms this object is directly tied to tonight's timeline.",
            ),
            "room": cc.get("room", ""),
            "anchor_id": cc.get("anchor_id", ""),
            "anchor_name": cc.get("anchor_name", ""),
            "x": cc.get("x"),
            "y": cc.get("y"),
            "hotspot_radius": cc.get("hotspot_radius", 0.085),
            "expected_visible_object": cc.get("expected_visible_object", cname),
            "zone": zone,
            "hotspot": hs,
            "rect": rect,
            "thumb": thumb,
        })


def _build_triptych_surface(suspect_items, w=316, h=200):
    """Fallback composite of the exact 3 active suspects for Story Page 3 when image API is offline."""
    panel = pygame.Surface((w, h), pygame.SRCALPHA)
    panel.fill((12, 18, 32, 255))
    count = max(1, min(3, len(suspect_items or [])))
    gap = 6
    slot_w = max(40, (w - gap * (count + 1)) // count)
    slot_h = h - 12
    for idx in range(count):
        s = suspect_items[idx] if idx < len(suspect_items) else {}
        sx = gap + idx * (slot_w + gap)
        sy = 6
        img = s.get("image")
        if img is not None:
            cov = _prepare_rounded_cover_surface(img, slot_w, slot_h, radius=4)
            if cov is not None:
                panel.blit(cov, (sx, sy))
        else:
            pygame.draw.rect(panel, CARD_NAVY, (sx, sy, slot_w, slot_h), border_radius=4)
        pygame.draw.rect(panel, GOLD_BORDER_INNER, (sx, sy, slot_w, slot_h), 1, border_radius=4)
    return _prepare_rounded_cover_surface(panel, w, h, radius=6) or panel


def _build_story_page_fallback(pg_idx, scene_surf, suspect_items):
    """Build a page-distinct safe fallback illustration (316x200) if a Cloudflare page fails."""
    w, h = 316, 200
    if pg_idx == 2:
        if suspect_items and any(s.get("image") is not None for s in suspect_items[:3]):
            return _build_triptych_surface(suspect_items, w, h)
        if CHAPTER_IMAGES.get(2) is not None:
            return _prepare_rounded_cover_surface(CHAPTER_IMAGES[2], w, h, radius=6)
    elif pg_idx == 3:
        if CHAPTER_IMAGES.get(3) is not None:
            return _prepare_rounded_cover_surface(CHAPTER_IMAGES[3], w, h, radius=6)
        if CHAPTER_IMAGES.get(1) is not None:
            return _prepare_rounded_cover_surface(CHAPTER_IMAGES[1], w, h, radius=6)
    if scene_surf is not None:
        return _prepare_rounded_cover_surface(scene_surf, w, h, radius=6)
    return _prepare_rounded_cover_surface(_build_procedural_scene_surface(w, h), w, h, radius=6)


def _load_story_page_surfaces(paths, scene_surf, suspect_items):
    result = []
    paths_list = list(paths) if paths else []
    for pg_idx in range(4):
        if pg_idx == 1 and result:
            result.append(result[0])
            continue
        p = paths_list[pg_idx] if pg_idx < len(paths_list) else None
        raw = load_image_any_format(p, None) if p else None
        cov = _prepare_rounded_cover_surface(raw, 316, 200, radius=6) if raw is not None else None
        if cov is None:
            cov = _build_story_page_fallback(pg_idx, scene_surf, suspect_items)
        result.append(cov)
    return result


if not os.path.isfile(DEFAULT_SCENE_PATH):
    crime_scene_image, crime_scene_source_size = _load_scene_surface_with_meta(
        DEFAULT_SCENE_PATH, case_data=current_case
    )
_sync_suspects_and_clues(current_case)
story_page_images = _load_story_page_surfaces(
    [DEFAULT_SCENE_PATH, None, None, None],
    crime_scene_image,
    suspects,
)
story_scene_image = story_page_images[0]
pygame.event.pump()


def draw_avatar(suspect, center, size, border_color=GOLD_BORDER):
    img = suspect.get("image")
    w, h = size
    rect = pygame.Rect(0, 0, w, h)
    rect.center = center
    if img is not None:
        scaled = _prepare_rounded_cover_surface(img, w, h, radius=8)
        if scaled is not None:
            screen.blit(scaled, rect.topleft)
            pygame.draw.rect(screen, border_color, rect, 2, border_radius=8)
            return
    pygame.draw.rect(screen, CARD_NAVY, rect, border_radius=8)
    pygame.draw.rect(screen, border_color, rect, 2, border_radius=8)
    cx, cy = center
    head_r = max(12, min(w, h) // 5)
    pygame.draw.circle(screen, suspect.get("color", GOLD_BORDER), (cx, cy - head_r // 2), head_r)
    pygame.draw.ellipse(
        screen,
        suspect.get("color", GOLD_BORDER),
        (cx - head_r * 1.45, cy + head_r // 2, int(head_r * 2.9), int(head_r * 1.6)),
    )
    pygame.draw.circle(screen, GOLD_LIGHT, (cx, cy - head_r // 2), head_r, 1)


CHAPTER_DEFINITIONS = [
    {
        "id": 1,
        "title": "CHAPTER 01 — CRIME SCENE",
        "description": "Explore the room, examine key objects, and uncover four physical clues hidden at the scene.",
        "target_state": "crime_scene",
    },
    {
        "id": 2,
        "title": "CHAPTER 02 — MEET THE SUSPECTS",
        "description": "Open each suspect's confidential dossier to review their background, occupation, and timeline.",
        "target_state": "suspects",
    },
    {
        "id": 3,
        "title": "CHAPTER 03 — INTERROGATION",
        "description": "Question each suspect with at least one meaningful exchange and compare their alibis.",
        "target_state": "interrogation_select",
    },
    {
        "id": 4,
        "title": "CHAPTER 04 — FINAL VOTE",
        "description": "Weigh all evidence and suspect contradictions to submit your final verdict.",
        "target_state": "accusation",
    },
]

active_chapter = 1
visited_chapters = {1}
completed_chapters = set()
chapter_notice = ""


game_state = "menu"
case_generation_thread = None
case_generation_done = False
case_generation_error = None
pending_case = None
pending_story_book = None
pending_suspect_image_paths = []
loading_progress = 0.0
loading_target_progress = 0.0
loading_stage_key = "preparing"
loading_status_text = "Preparing the case..."
loading_stage_elapsed = 0.0

selected_suspect = 0
selected_clue = None
clue_examined = False
examine_scene_timer = 0.0
discovered_clues = set()
examined_clues = set()
met_suspects = set()

hint_message = ""
hint_count = 0

show_clues_panel = False
show_options_panel = False
show_reset_confirm = False
open_dropdown = None
dragging_slider = None
clues_scroll_offset = 0

story_book_open = False
story_book_opening = False
story_book_anim = 0.0
story_book_page = 0

theory_chat_history = []
theory_chat_waiting = False
theory_wait_elapsed = 0.0
theory_chat_queue = queue.Queue()
theory_chat_input = ""
theory_cursor_pos = 0
theory_select_all = False
theory_chat_input_active = False
theory_chat_scroll_offset = 0
assistant_reveal_chars = 10**6
robot_return_state = "chapter_select"
selected_theory_msg_idx = None
last_theory_question = ""
theory_retry_available = False

journal_note_field = None
journal_saved_notes = ""
journal_entries = []
journal_next_note_id = 1
journal_editing_note_id = None
journal_notes_scroll = 0
journal_notes_max_scroll = 0
journal_note_hitboxes = []
journal_theory_scroll = 0
journal_theory_max_scroll = 0
journal_analysis_result = None
journal_analysis_fingerprint = ""
journal_last_analyzed = ""
journal_case_signature = ""
journal_notes_by_case = {}
journal_status_message = ""
journal_status_timer = 0.0
journal_return_state = "chapter_select"

interrogated_suspects = set()
successfully_interrogated_suspects = set()
chat_histories = {0: [], 1: [], 2: []}
chat_input = ""
chat_cursor_pos = 0
chat_select_all = False
chat_waiting = False
chat_waiting_suspect = None
chat_wait_elapsed = 0.0
chat_scroll_offset = 0
chat_scroll_offsets = {0: 10**6, 1: 10**6, 2: 10**6}
chat_result_queue = queue.Queue()
chat_input_active = False
suspect_reveal_chars = {0: 10**6, 1: 10**6, 2: 10**6}
suspect_trust = {0: 100, 1: 100, 2: 100}
selected_chat_msg_idx = None
last_chat_question = {0: "", 1: "", 2: ""}
chat_retry_available = {0: False, 1: False, 2: False}

_chat_bubble_hitboxes = []
_chat_scroll_track_rect = None
_chat_scroll_thumb_rect = None
_chat_max_scroll = 0
_chat_scroll_latest_btn = None
_chat_copy_btn = None
_chat_retry_btn = None
dragging_chat_scroll = False
chat_copy_feedback = ""
chat_copy_timer = 0.0
profile_select_all = False

CULPRIT_INDEX = current_case["culprit_index"]
pending_vote_suspect = None
accused_suspect = None
wrong_accusations = set()
correct_accusations = set()
current_case_voted = False

pending_new_story = False
new_story_error = ""
running = True


def _all_clues_discovered():
    required_names = [c["name"] for c in clues]
    return bool(required_names) and all(name in discovered_clues for name in required_names)


def _all_suspects_met():
    return set(range(len(suspects))).issubset(met_suspects) if suspects else True


def _sync_interrogation_completion():
    progress = ai_suspects.get_interrogation_progress()
    successfully_interrogated_suspects.clear()
    for sid, info in progress.items():
        if info.get("completed"):
            successfully_interrogated_suspects.add(sid)


def _all_suspects_interrogated():
    _sync_interrogation_completion()
    return set(range(len(suspects))).issubset(successfully_interrogated_suspects) if suspects else True


def evaluate_chapter_progression():
    global active_chapter
    if _all_clues_discovered():
        completed_chapters.add(1)
    if 1 in completed_chapters and _all_suspects_met():
        completed_chapters.add(2)
    if 2 in completed_chapters and _all_suspects_interrogated():
        completed_chapters.add(3)
    for ch_id in (1, 2, 3, 4):
        if ch_id not in completed_chapters:
            active_chapter = ch_id
            break
    else:
        active_chapter = 4


def is_chapter_available(ch_id):
    if ch_id == 1:
        return True
    if ch_id in (2, 3, 4):
        return (ch_id - 1) in completed_chapters
    return False


def get_chapter_status(ch_id):
    if ch_id in completed_chapters:
        return "COMPLETED"
    if not is_chapter_available(ch_id):
        return "LOCKED"
    return "AVAILABLE"


def get_chapter_stars(ch_id):
    if ch_id == 1:
        if 1 in completed_chapters:
            return 3
        return min(2, len(discovered_clues) // 2)
    if ch_id == 2:
        if 2 in completed_chapters:
            return 3
        return min(2, len(met_suspects))
    if ch_id == 3:
        _sync_interrogation_completion()
        if 3 in completed_chapters:
            return 3
        return min(2, len(successfully_interrogated_suspects))
    if ch_id == 4:
        if 4 in completed_chapters:
            return 3 if accused_suspect == CULPRIT_INDEX else 1
        return 0
    return 0


def open_chapter(ch_id):
    global active_chapter, game_state, chapter_notice, pending_vote_suspect, chat_input_active
    evaluate_chapter_progression()
    if not is_chapter_available(ch_id):
        chapter_notice = f"Chapter {ch_id:02d} is locked. Complete Chapter {ch_id - 1:02d} first."
        play_sfx("error")
        return
    chapter_notice = ""
    visited_chapters.add(ch_id)
    if ch_id not in completed_chapters:
        active_chapter = ch_id
    target = CHAPTER_DEFINITIONS[ch_id - 1]["target_state"]
    if target == "accusation":
        if current_case_voted:
            game_state = "result"
            return
        pending_vote_suspect = None
    chat_input_active = False
    game_state = target


def _clean_detective_name(raw_name):
    cleaned = " ".join(str(raw_name or "").split()).strip()
    cleaned = re.sub(r"^(?:detective\s+)+", "", cleaned, flags=re.IGNORECASE).strip()
    cleaned = re.sub(r"(?:\s+detective)+$", "", cleaned, flags=re.IGNORECASE).strip()
    return cleaned


def _format_person_name(cleaned):
    words = []
    for w in cleaned.split():
        if w.islower() or w.isupper():
            words.append(w[0].upper() + w[1:].lower())
        else:
            words.append(w[0].upper() + w[1:])
    return " ".join(words)


def detective_label():
    clean = _clean_detective_name(detective_profile.get("name", ""))
    return f"DETECTIVE {clean.upper()}" if clean else "DETECTIVE"


def detective_title():
    clean = _clean_detective_name(detective_profile.get("name", ""))
    return f"Detective {_format_person_name(clean)}" if clean else "Detective"


def has_valid_character():
    return bool(detective_profile.get("name", "").strip()) and detective_profile.get("role_id") in (
        "analyst",
        "shadow",
        "veteran",
    )


def open_profile_creation(launch_after_confirm=False):
    global profile_active_field, profile_error, profile_confirm_message
    global profile_confirm_timer, profile_confirm_locked, profile_launch_on_confirm
    global profile_name_text, game_state
    if detective_profile.get("name", "").strip() and not profile_name_text.strip():
        profile_name_text = detective_profile["name"].strip()
    profile_active_field = "name"
    profile_error = ""
    profile_confirm_message = ""
    profile_confirm_timer = 0.0
    profile_confirm_locked = False
    profile_launch_on_confirm = launch_after_confirm
    game_state = "profile_creation"


def validate_profile():
    global profile_error
    name = profile_name_text.strip()
    role_id = detective_profile.get("role_id")
    if not name and role_id not in ("analyst", "shadow", "veteran"):
        profile_error = "Please select a detective character and enter your name."
        return False
    if role_id not in ("analyst", "shadow", "veteran"):
        profile_error = "Please select one of the three detectives."
        return False
    if not name:
        profile_error = "Please enter your detective name."
        return False
    profile_error = ""
    return True


def proceed_after_identity_confirmation():
    global profile_confirm_locked, profile_launch_on_confirm, game_state
    profile_confirm_locked = False
    should_launch = profile_launch_on_confirm
    profile_launch_on_confirm = False
    if not should_launch:
        game_state = "menu"
        return
    if has_selected_case():
        start_case_generation(is_next_story=False)
    else:
        open_case_selection_screen(return_state="profile_creation", launch_on_confirm=True)


def launch_game_from_menu():
    """Validate character and case category before loading a game directly."""
    if not has_valid_character():
        open_profile_creation(launch_after_confirm=True)
        return
    if not has_selected_case():
        open_case_selection_screen(return_state="menu", launch_on_confirm=True)
        return
    start_case_generation(is_next_story=False)


def confirm_detective_identity():
    global profile_confirm_message, profile_confirm_timer, profile_confirm_locked, profile_active_field
    if profile_confirm_locked:
        return
    if not validate_profile():
        play_sfx("error")
        return
    raw_name = profile_name_text.strip()
    clean_name = _clean_detective_name(raw_name) or raw_name
    role_id = detective_profile["role_id"]
    role_obj = next((r for r in DETECTIVE_ROLES if r["id"] == role_id), DETECTIVE_ROLES[0])
    detective_profile["name"] = clean_name
    detective_profile["role_title"] = role_obj["title"]
    detective_profile["gender"] = "Female" if role_id == "analyst" else "Male"
    profile_active_field = None
    profile_confirm_locked = True
    profile_confirm_message = f"Identity confirmed: {detective_title()}"
    profile_confirm_timer = 0.45
    play_sfx("clue")


def _build_profile_card_fade(w, h):
    fade = pygame.Surface((w, h), pygame.SRCALPHA)
    fade_h = 185
    start_y = max(0, h - fade_h)
    for y in range(start_y, h):
        t = (y - start_y) / max(1, h - start_y - 1)
        alpha = int(218 * (t ** 1.15))
        pygame.draw.line(fade, (4, 8, 17, alpha), (0, y), (w, y))
    return fade


_PROFILE_CARD_FADE = _build_profile_card_fade(
    DETECTIVE_ROLES[0]["rect"].width,
    DETECTIVE_ROLES[0]["rect"].height,
)


def _draw_detective_role_card(role, mouse_pos):
    rect = role["rect"]
    selected = detective_profile.get("role_id") == role["id"]
    hovering = rect.collidepoint(mouse_pos)

    if selected:
        for i, alpha in enumerate((46, 32, 18, 10)):
            pad = (4 - i) * 3
            g_rect = pygame.Rect(rect.x - pad, rect.y - pad, rect.width + pad * 2, rect.height + pad * 2)
            glow = pygame.Surface(g_rect.size, pygame.SRCALPHA)
            pygame.draw.rect(glow, (*GOLD_LIGHT, alpha), glow.get_rect(), border_radius=8)
            screen.blit(glow, g_rect.topleft)

    screen.blit(_PROFILE_CARD_FADE, rect.topleft)

    if selected:
        _draw_notched_gold_border(rect, GOLD_LIGHT, notch=6, width=2)
        _draw_notched_gold_border(rect.inflate(-6, -6), GOLD_WARM, notch=4, width=1)
        title_col = GOLD_LIGHT
    elif hovering:
        _draw_notched_gold_border(rect, GOLD_WARM, notch=6, width=1)
        _draw_notched_gold_border(rect.inflate(-6, -6), GOLD_BORDER, notch=4, width=1)
        title_col = GOLD_LIGHT
    else:
        _draw_notched_gold_border(rect, GOLD_BORDER, notch=6, width=1)
        _draw_notched_gold_border(rect.inflate(-6, -6), GOLD_BORDER_INNER, notch=4, width=1)
        title_col = GOLD_WARM

    draw_text(role["title"], profile_role_font, title_col, (rect.centerx, rect.bottom - 96))
    desc_lines = wrap_text(role["description"], profile_desc_font, rect.width - 28)
    dy = rect.bottom - 68
    for line in desc_lines[:2]:
        draw_text(line, profile_desc_font, TEXT_SOFT_WHITE if (selected or hovering) else TEXT_MUTED, (rect.centerx, dy))
        dy += 18

    if selected:
        draw_text("SELECTED", tiny_font, GOLD_LIGHT, (rect.centerx, rect.bottom + 14))


def calculate_case_rating():
    _sync_interrogation_completion()
    score = 0
    score += len(discovered_clues) * 15
    score += len(successfully_interrogated_suspects) * 10
    if accused_suspect == CULPRIT_INDEX:
        score += 30
    score += max(0, 15 - hint_count * 5)
    if score >= 100:
        return "S", score
    if score >= 80:
        return "A", score
    if score >= 60:
        return "B", score
    return "C", score


def _resolve_local_fallback_scene_path(case_data):
    case_room = (case_data.get("clues") or [{}])[0].get("room", "")
    room_candidate = os.path.join(ASSETS_FOLDER, "rooms", f"{case_room}.jpg")
    if os.path.isfile(room_candidate):
        return room_candidate
    if os.path.isfile(DEFAULT_SCENE_PATH):
        return DEFAULT_SCENE_PATH
    return None


LOADING_STAGE_BOUNDS = {
    "preparing":     (0.02, 0.16, "Preparing the case..."),
    "story":         (0.16, 0.28, "Writing the case chronicle..."),
    "scene":         (0.28, 0.48, "Generating the crime scene..."),
    "illustrations": (0.48, 0.74, "Illustrating the story pages..."),
    "suspects":      (0.74, 0.93, "Preparing suspect portraits..."),
    "finalizing":    (0.93, 0.97, "Finalizing the case..."),
}


def _set_loading_stage(stage_key, status_text=None, target_progress=None):
    global loading_stage_key, loading_status_text, loading_stage_elapsed, loading_target_progress
    loading_stage_key = stage_key
    stage_floor, _ceil, default_msg = LOADING_STAGE_BOUNDS.get(stage_key, (0.02, 0.20, "Preparing the case..."))
    loading_status_text = status_text or default_msg
    loading_stage_elapsed = 0.0
    desired = stage_floor if target_progress is None else float(target_progress)
    loading_target_progress = max(loading_target_progress, desired)


def _cleanup_old_generated_assets(keep_tag=None):
    for root_dir in (GENERATED_SCENES_DIR, GENERATED_STORY_DIR, GENERATED_SUSPECTS_DIR):
        if not os.path.isdir(root_dir):
            continue
        try:
            for entry in os.listdir(root_dir):
                if keep_tag and entry == keep_tag:
                    continue
                full = os.path.join(root_dir, entry)
                if os.path.isdir(full):
                    shutil.rmtree(full, ignore_errors=True)
                else:
                    try:
                        os.remove(full)
                    except OSError:
                        pass
        except OSError:
            pass


def _generate_and_validate_scene(case_data, scene_dir, fallback_path):
    """Generate crime scene aligned with room_type anchors, validate integrity + Vision layout,
    retry once on mismatch, and ensure missing anchors are safely composited or replaced cleanly.
    """
    ai_suspects.validate_case_hotspots(case_data)
    ai_suspects.build_scene_layout(case_data)
    room_tmpl = ai_suspects.get_room_template(case_data.get("room_type"))
    scene_out = os.path.join(scene_dir, "crime_scene.jpg")
    gen_kw = {}
    try:
        sig = inspect.signature(cloudflare_images.generate_scene_image)
        has_varkw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
        if "room_template" in sig.parameters or has_varkw:
            gen_kw["room_template"] = room_tmpl
    except Exception:
        pass

    cf_scene = cloudflare_images.generate_scene_image(case_data, scene_out, **gen_kw)
    _set_loading_stage("scene", "Inspecting crime scene layout...", target_progress=0.38)

    missing_to_composite = []
    if cf_scene:
        raw_surf = load_image_any_format(cf_scene, None)
        pix_ok, flat_anchors = _check_scene_surface_integrity(raw_surf, case_data.get("clues", []))
        vis_res = ai_suspects.validate_scene_with_vision(cf_scene, case_data)
        vision_missing = list(vis_res.get("missing_anchors") or [])
        all_missing = list(dict.fromkeys(flat_anchors + vision_missing))

        if not pix_ok or not vis_res.get("valid", True) or bool(all_missing):
            _set_loading_stage("scene", "Refining crime scene composition...", target_progress=0.41)
            retry_out = os.path.join(scene_dir, "crime_scene_v2.jpg")
            retry_kw = dict(gen_kw)
            try:
                sig = inspect.signature(cloudflare_images.generate_scene_image)
                has_varkw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
                if "emphasize_anchors" in sig.parameters or has_varkw:
                    retry_kw["emphasize_anchors"] = all_missing
            except Exception:
                pass
            cf_retry = cloudflare_images.generate_scene_image(case_data, retry_out, **retry_kw)
            if cf_retry:
                raw_retry = load_image_any_format(cf_retry, None)
                r_pix_ok, r_flat = _check_scene_surface_integrity(raw_retry, case_data.get("clues", []))
                r_vis = ai_suspects.validate_scene_with_vision(cf_retry, case_data)
                r_missing = list(dict.fromkeys(r_flat + list(r_vis.get("missing_anchors") or [])))
                r_room_ok = bool(r_vis.get("room_matches", True))
                orig_room_ok = bool(vis_res.get("room_matches", True))
                if r_pix_ok and r_room_ok and (
                    not pix_ok
                    or not orig_room_ok
                    or len(r_missing) <= len(all_missing)
                ):
                    cf_scene = cf_retry
                    pix_ok = True
                    vis_res = r_vis
                    all_missing = r_missing
                elif not pix_ok or not orig_room_ok:
                    cf_scene = None
            elif not pix_ok or not vis_res.get("room_matches", True):
                cf_scene = None

        if cf_scene and pix_ok:
            missing_to_composite = all_missing
        else:
            cf_scene = None

    chosen_path = cf_scene if cf_scene else fallback_path
    surf, src_size = _load_scene_surface_with_meta(
        chosen_path,
        case_data=case_data,
        missing_anchors=missing_to_composite if cf_scene else None,
    )
    return chosen_path, surf, src_size


def generate_case_in_background(is_next_story=False):
    global pending_case, pending_story_book, pending_scene_surface, pending_scene_source_size
    global pending_scene_image_path, pending_story_image_paths, pending_suspect_image_paths
    global case_generation_done, case_generation_error, _case_generation_seq

    try:
        _set_loading_stage("preparing", "Preparing the case...", target_progress=0.03)
        exclude_title = current_case.get("title") if is_next_story else None
        gen_kwargs = {"exclude_title": exclude_title}
        if has_selected_case():
            try:
                sig = inspect.signature(ai_suspects.generate_case)
                if "case_type" in sig.parameters or any(
                    p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
                ):
                    gen_kwargs["case_type"] = selected_case_type
                if "stage_callback" in sig.parameters or any(
                    p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
                ):
                    gen_kwargs["stage_callback"] = lambda msg: _set_loading_stage(
                        "preparing",
                        msg,
                        target_progress=0.11 if "2/2" in str(msg) else 0.06,
                    )
            except Exception:
                pass

        generated = ai_suspects.generate_case(**gen_kwargs)
        if not generated or not isinstance(generated, dict):
            raise ValueError("Case generator returned invalid data.")
        if is_next_story and generated.get("title") == exclude_title:
            generated = ai_suspects._case_fallback(
                "Avoid duplicate case title",
                exclude_title=exclude_title,
                case_type=selected_case_type or generated.get("category"),
            )

        _set_loading_stage("story", "Writing the case chronicle...", target_progress=0.18)
        hotspots_ok = ai_suspects.validate_case_hotspots(generated)
        generated["_hotspots_verified"] = hotspots_ok

        story_book = ai_suspects.generate_story_book_intro(
            generated, case_type=generated.get("category")
        )
        _set_loading_stage("story", "Case chronicle ready.", target_progress=0.26)

        _case_generation_seq += 1
        case_tag = f"case_{int(time.time() * 1000)}_{_case_generation_seq}"
        _cleanup_old_generated_assets(keep_tag=case_tag)

        scene_dir = os.path.join(GENERATED_SCENES_DIR, case_tag)
        story_dir = os.path.join(GENERATED_STORY_DIR, case_tag)
        suspect_dir = os.path.join(GENERATED_SUSPECTS_DIR, case_tag)
        os.makedirs(scene_dir, exist_ok=True)
        os.makedirs(story_dir, exist_ok=True)
        os.makedirs(suspect_dir, exist_ok=True)

        _set_loading_stage("scene", "Generating the crime scene...", target_progress=0.30)
        fallback_path = _resolve_local_fallback_scene_path(generated)
        scene_path, scene_surf, scene_src_size = _generate_and_validate_scene(generated, scene_dir, fallback_path)
        _set_loading_stage("scene", "Crime scene verified.", target_progress=0.46)

        _set_loading_stage("illustrations", "Illustrating story pages (0/3)...", target_progress=0.48)
        story_pages = list((story_book or {}).get("pages", []))
        story_paths = [None, None, None, None]
        pages_done = 0
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            story_futures = {
                pool.submit(
                    cloudflare_images.generate_story_page_image,
                    generated,
                    idx,
                    story_pages[idx] if idx < len(story_pages) else {},
                    os.path.join(story_dir, f"page_{idx}.jpg"),
                    1,
                ): idx
                for idx in (0, 2, 3)
            }
            for fut in concurrent.futures.as_completed(story_futures):
                pidx = story_futures[fut]
                try:
                    story_paths[pidx] = fut.result()
                except Exception as story_exc:
                    print(f"Story page {pidx + 1} image worker error: {story_exc}")
                    story_paths[pidx] = None
                pages_done += 1
                _set_loading_stage(
                    "illustrations",
                    f"Illustrating story pages ({pages_done}/3)...",
                    target_progress=0.48 + 0.25 * (pages_done / 3.0),
                )
        story_paths[1] = story_paths[0]

        _set_loading_stage("suspects", "Preparing suspect portraits...", target_progress=0.74)
        suspect_list = generated.get("suspects", [])[:3]
        suspect_paths = [None] * len(suspect_list)
        suspects_done = 0
        if suspect_list:
            with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
                futures = {
                    pool.submit(
                        cloudflare_images.generate_suspect_image,
                        suspect,
                        os.path.join(suspect_dir, f"suspect_{i}.jpg"),
                    ): i
                    for i, suspect in enumerate(suspect_list)
                }
                for fut in concurrent.futures.as_completed(futures):
                    idx = futures[fut]
                    try:
                        suspect_paths[idx] = fut.result()
                    except Exception as img_exc:
                        print(f"Suspect portrait worker {idx} error: {img_exc}")
                        suspect_paths[idx] = None
                    suspects_done += 1
                    _set_loading_stage(
                        "suspects",
                        f"Preparing suspect portraits ({suspects_done}/{len(suspect_list)})...",
                        target_progress=0.74 + 0.18 * (suspects_done / len(suspect_list)),
                    )

        _set_loading_stage("finalizing", "Finalizing case assets...", target_progress=0.95)
        pending_case = generated
        pending_story_book = story_book
        pending_scene_image_path = scene_path
        pending_scene_surface = scene_surf
        pending_scene_source_size = scene_src_size
        pending_story_image_paths = story_paths
        pending_suspect_image_paths = suspect_paths
    except Exception as exc:
        pending_case = None
        pending_story_book = None
        pending_scene_image_path = None
        pending_scene_surface = None
        pending_scene_source_size = (SCENE_VIEW_RECT.width, SCENE_VIEW_RECT.height)
        pending_story_image_paths = [None, None, None, None]
        pending_suspect_image_paths = []
        case_generation_error = str(exc)
    finally:
        case_generation_done = True


def start_case_generation(is_next_story=False):
    global case_generation_thread, case_generation_done, case_generation_error
    global pending_case, pending_story_book, pending_scene_image_path, pending_scene_surface
    global pending_scene_source_size, pending_story_image_paths, pending_suspect_image_paths
    global loading_progress, loading_target_progress, pending_new_story, new_story_error, game_state
    if not is_next_story:
        if not has_valid_character():
            open_profile_creation(launch_after_confirm=True)
            return
        if not has_selected_case():
            open_case_selection_screen(return_state="menu", launch_on_confirm=True)
            return
    if case_generation_thread is not None and case_generation_thread.is_alive():
        return
    case_generation_done = False
    case_generation_error = None
    pending_case = None
    pending_story_book = None
    pending_scene_image_path = None
    pending_scene_surface = None
    pending_scene_source_size = (SCENE_VIEW_RECT.width, SCENE_VIEW_RECT.height)
    pending_story_image_paths = [None, None, None, None]
    pending_suspect_image_paths = []
    loading_progress = 0.0
    loading_target_progress = 0.0
    _set_loading_stage("preparing", "Preparing the case...", target_progress=0.02)
    pending_new_story = is_next_story
    new_story_error = ""
    game_state = "loading"
    case_generation_thread = threading.Thread(
        target=generate_case_in_background,
        args=(is_next_story,),
        daemon=True,
    )
    case_generation_thread.start()


def reset_case(new_case=None, new_story_book=None, suspect_paths=None, story_image_paths=None, increment_file=False):
    global selected_suspect, selected_clue, clue_examined, examine_scene_timer
    global hint_message, hint_count
    global pending_vote_suspect, accused_suspect, wrong_accusations, correct_accusations
    global current_case, current_story_book, CULPRIT_INDEX, case_file_number
    global chat_input, chat_cursor_pos, chat_select_all, chat_waiting, chat_waiting_suspect, chat_wait_elapsed
    global chat_scroll_offset, chat_input_active, selected_chat_msg_idx
    global show_clues_panel, clues_scroll_offset
    global journal_note_field, journal_saved_notes, journal_notes_scroll, journal_editing_note_id, journal_analysis_fingerprint, journal_theory_scroll
    global theory_chat_history, theory_chat_waiting, theory_wait_elapsed, theory_chat_input
    global theory_cursor_pos, theory_select_all, theory_chat_input_active, theory_chat_scroll_offset
    global assistant_reveal_chars, selected_theory_msg_idx, last_theory_question, theory_retry_available
    global active_chapter, visited_chapters, completed_chapters
    global chapter_notice, current_case_voted, pending_new_story, new_story_error
    global story_book_open, story_book_opening, story_book_anim, story_book_page
    global story_page_images, story_scene_image

    if new_case is not None:
        current_case = new_case
        CULPRIT_INDEX = current_case["culprit_index"]
    if new_story_book is not None:
        current_story_book = new_story_book
    else:
        current_story_book = ai_suspects._build_offline_story_book_intro(current_case)
    if increment_file:
        case_file_number += 1

    _sync_suspects_and_clues(current_case, suspect_paths)
    story_page_images = _load_story_page_surfaces(story_image_paths, crime_scene_image, suspects)
    story_scene_image = story_page_images[0]

    selected_suspect = 0
    selected_clue = None
    clue_examined = False
    examine_scene_timer = 0.0
    discovered_clues.clear()
    examined_clues.clear()

    interrogated_suspects.clear()
    successfully_interrogated_suspects.clear()
    met_suspects.clear()
    for sid in suspect_trust:
        suspect_trust[sid] = 100
        suspect_reveal_chars[sid] = 10**6

    active_chapter = 1
    visited_chapters = {1}
    completed_chapters.clear()
    chapter_notice = ""

    story_book_open = False
    story_book_opening = False
    story_book_anim = 0.0
    story_book_page = 0

    hint_message = ""
    hint_count = 0
    show_clues_panel = False
    clues_scroll_offset = 0

    journal_note_field = None
    journal_saved_notes = ""
    journal_notes_scroll = 0
    journal_editing_note_id = None
    journal_analysis_fingerprint = ""
    journal_theory_scroll = 0
    _restore_or_init_case_journal_bucket()

    theory_chat_history.clear()
    theory_chat_waiting = False
    theory_wait_elapsed = 0.0
    theory_chat_input = ""
    theory_cursor_pos = 0
    theory_select_all = False
    theory_chat_input_active = False
    theory_chat_scroll_offset = 0
    assistant_reveal_chars = 10**6
    selected_theory_msg_idx = None
    last_theory_question = ""
    theory_retry_available = False
    while not theory_chat_queue.empty():
        theory_chat_queue.get_nowait()

    chat_input = ""
    chat_cursor_pos = 0
    chat_select_all = False
    chat_waiting = False
    chat_waiting_suspect = None
    chat_wait_elapsed = 0.0
    chat_scroll_offset = 0
    for sid in (0, 1, 2):
        chat_scroll_offsets[sid] = 10**6
        last_chat_question[sid] = ""
        chat_retry_available[sid] = False
    selected_chat_msg_idx = None
    chat_input_active = False
    while not chat_result_queue.empty():
        chat_result_queue.get_nowait()
    for hist in chat_histories.values():
        hist.clear()
    ai_suspects.reset_suspect_chats()

    pending_vote_suspect = None
    accused_suspect = None
    wrong_accusations.clear()
    correct_accusations.clear()
    current_case_voted = False
    pending_new_story = False
    new_story_error = ""


def open_settings_panel():
    global pending_settings, show_options_panel, show_reset_confirm, open_dropdown, dragging_slider
    pending_settings = json.loads(json.dumps(game_settings))
    pending_settings["language"] = "English"
    show_options_panel = True
    show_reset_confirm = False
    open_dropdown = None
    dragging_slider = None


_SETTINGS_ICON_MAP = {
    "headphones": "headphones",
    "speaker": "speaker",
    "note": "music",
    "monitor": "monitor",
    "expand": "expand",
    "aa": "text_scale",
    "gamepad": "gamepad",
    "bubble": "bubble",
    "bulb": "bulb",
    "globe": "globe",
}


def _draw_settings_glyph(kind, cx, cy, color=GOLD_ANTIQUE):
    icon_name = _SETTINGS_ICON_MAP.get(kind, "settings")
    detective_icons.draw_icon(screen, icon_name, (cx, cy), size=ICON_SIZE_SM, color=color, with_medallion=False)


def _draw_on_off_toggle(rect, is_on):
    pygame.draw.rect(screen, PANEL_NAVY_DEEP, rect, border_radius=rect.height // 2)
    pygame.draw.rect(screen, GOLD_BORDER, rect, BORDER_THIN, border_radius=rect.height // 2)
    half_w = (rect.width - 4) // 2
    on_rect = pygame.Rect(rect.x + 2, rect.y + 2, half_w, rect.height - 4)
    off_rect = pygame.Rect(rect.x + 2 + half_w, rect.y + 2, half_w, rect.height - 4)
    if is_on:
        pygame.draw.rect(screen, GOLD_WARM, on_rect, border_radius=(rect.height - 4) // 2)
        draw_text("ON", tiny_font, TEXT_DARK, on_rect.center)
        draw_text("OFF", tiny_font, TEXT_MUTED, off_rect.center)
    else:
        pygame.draw.rect(screen, CARD_NAVY_HOVER, off_rect, border_radius=(rect.height - 4) // 2)
        draw_text("ON", tiny_font, TEXT_MUTED, on_rect.center)
        draw_text("OFF", tiny_font, TEXT_SOFT_WHITE, off_rect.center)


def _draw_slider(rect, value):
    pygame.draw.rect(screen, (28, 36, 54), rect, border_radius=3)
    fill_w = max(0, int(rect.width * value))
    if fill_w > 0:
        pygame.draw.rect(screen, GOLD_BORDER, (rect.x, rect.y, fill_w, rect.height), border_radius=3)
    thumb_x = rect.x + fill_w
    thumb_y = rect.centery
    pygame.draw.circle(screen, GOLD_LIGHT, (thumb_x, thumb_y), 7)
    pygame.draw.circle(screen, GOLD_BORDER_INNER, (thumb_x, thumb_y), 7, 1)
    draw_text(f"{int(round(value * 100))}%", settings_small_font, TEXT_SOFT_WHITE, (rect.right - 14, rect.y - 11))


def _draw_dropdown_box(rect, value_text, is_open, interactive=True):
    hovering = interactive and rect.collidepoint(get_mouse_pos())
    pygame.draw.rect(screen, INPUT_NAVY, rect, border_radius=6)
    border_c = GOLD_LIGHT if (is_open or hovering) else (GOLD_BORDER if interactive else GOLD_BORDER_INNER)
    pygame.draw.rect(screen, border_c, rect, BORDER_THIN, border_radius=6)
    draw_text_left(value_text, settings_small_font, TEXT_SOFT_WHITE if interactive else TEXT_MUTED, (rect.x + 10, rect.y + 6))
    if interactive:
        detective_icons.draw_icon(screen, "chevron_down", (rect.right - 14, rect.centery), size=14, color=GOLD_ANTIQUE, with_medallion=False)


def _dropdown_options_for(kind):
    if kind == "resolution":
        return [(f"{w} x {h}", [w, h]) for w, h in SUPPORTED_RESOLUTIONS]
    if kind == "text_size":
        return [(s, s) for s in TEXT_SIZE_OPTIONS]
    if kind == "language":
        return [("English", "English")]
    return []


def _dropdown_rect_for(kind):
    return {
        "resolution": DROPDOWN_RES_RECT,
        "text_size": DROPDOWN_TEXT_RECT,
        "language": DROPDOWN_LANG_RECT,
    }[kind]


def _update_slider_from_x(slider_key, gx):
    rect = {
        "master_volume": SLIDER_MASTER_RECT,
        "music_volume": SLIDER_MUSIC_RECT,
        "sfx_volume": SLIDER_SFX_RECT,
        "dialogue_speed": SLIDER_SPEED_RECT,
    }[slider_key]
    val = (gx - rect.x) / max(1, rect.width)
    if slider_key == "dialogue_speed":
        pending_settings[slider_key] = round(max(0.1, min(1.0, val)), 2)
    else:
        pending_settings[slider_key] = round(max(0.0, min(1.0, val)), 2)


def _apply_and_save_pending_settings():
    global game_settings
    prev_fs = game_settings["fullscreen"]
    prev_res = list(game_settings["resolution"])
    pending_settings["language"] = "English"
    game_settings = json.loads(json.dumps(pending_settings))
    apply_audio_settings()
    apply_text_size_settings()
    if prev_fs != game_settings["fullscreen"] or prev_res != game_settings["resolution"]:
        apply_display_settings()
    save_settings(game_settings)


def draw_options_panel():
    screen.blit(MENU_BG_SURFACE, (0, 0))
    screen.blit(SETTINGS_BG_OVERLAY, (0, 0))
    _draw_menu_frame()

    detective_icons.draw_settings_icon(screen, (500, 24), size=28)
    st_rect = SETTINGS_TITLE_SURF.get_rect(center=(500, 62))
    screen.blit(SETTINGS_TITLE_SHADOW, (st_rect.x + 2, st_rect.y + 3))
    screen.blit(SETTINGS_TITLE_SURF, st_rect.topleft)

    x_hover = SETTINGS_CLOSE_X_BTN.collidepoint(get_mouse_pos())
    detective_icons.draw_close_icon(screen, SETTINGS_CLOSE_X_BTN.center, size=34, hover=x_hover)

    _draw_antique_panel(SETTINGS_PANEL_RECT, alpha=PANEL_OVERLAY_ALPHA)
    pygame.draw.line(screen, (44, 54, 76), (496, 118), (496, 505), 1)

    _draw_settings_glyph("headphones", 184, 128)
    draw_text_left("AUDIO", settings_head_font, GOLD_ANTIQUE, (202, 117))
    pygame.draw.line(screen, GOLD_BORDER_INNER, (174, 142), (468, 142), 1)

    _draw_settings_glyph("speaker", 184, 168)
    draw_text_left("Master Volume", settings_label_font, TEXT_SOFT_WHITE, (202, 159))
    _draw_slider(SLIDER_MASTER_RECT, pending_settings["master_volume"])

    _draw_settings_glyph("note", 184, 229)
    draw_text_left("Background Music", settings_label_font, TEXT_SOFT_WHITE, (202, 220))
    _draw_on_off_toggle(TOGGLE_MUSIC_RECT, pending_settings["music_enabled"])
    _draw_slider(SLIDER_MUSIC_RECT, pending_settings["music_volume"])

    _draw_settings_glyph("speaker", 184, 323)
    draw_text_left("Sound Effects", settings_label_font, TEXT_SOFT_WHITE, (202, 314))
    _draw_on_off_toggle(TOGGLE_SFX_RECT, pending_settings["sfx_enabled"])
    _draw_slider(SLIDER_SFX_RECT, pending_settings["sfx_volume"])

    _draw_settings_glyph("monitor", 528, 128)
    draw_text_left("DISPLAY", settings_head_font, GOLD_ANTIQUE, (546, 117))
    pygame.draw.line(screen, GOLD_BORDER_INNER, (518, 142), (820, 142), 1)

    _draw_settings_glyph("monitor", 528, 161)
    draw_text_left("Fullscreen", settings_label_font, TEXT_SOFT_WHITE, (546, 152))
    _draw_on_off_toggle(TOGGLE_FULLSCREEN_RECT, pending_settings["fullscreen"])

    _draw_settings_glyph("expand", 528, 203)
    draw_text_left("Resolution", settings_label_font, TEXT_SOFT_WHITE, (546, 194))
    res_label = f"{pending_settings['resolution'][0]} x {pending_settings['resolution'][1]}"
    _draw_dropdown_box(DROPDOWN_RES_RECT, res_label, open_dropdown == "resolution")

    _draw_settings_glyph("aa", 528, 245)
    draw_text_left("Text Size", settings_label_font, TEXT_SOFT_WHITE, (546, 236))
    _draw_dropdown_box(DROPDOWN_TEXT_RECT, pending_settings["text_size"], open_dropdown == "text_size")

    _draw_settings_glyph("gamepad", 528, 294)
    draw_text_left("GAMEPLAY", settings_head_font, GOLD_ANTIQUE, (546, 283))
    pygame.draw.line(screen, GOLD_BORDER_INNER, (518, 308), (820, 308), 1)

    _draw_settings_glyph("bubble", 528, 333)
    draw_text_left("Dialogue Speed", settings_label_font, TEXT_SOFT_WHITE, (546, 324))
    _draw_slider(SLIDER_SPEED_RECT, pending_settings["dialogue_speed"])

    _draw_settings_glyph("bulb", 528, 377)
    draw_text_left("AI Assistant Hints", settings_label_font, TEXT_SOFT_WHITE, (546, 368))
    _draw_on_off_toggle(TOGGLE_HINTS_RECT, pending_settings["ai_hints_enabled"])

    _draw_settings_glyph("globe", 528, 426)
    draw_text_left("LANGUAGE", settings_head_font, GOLD_ANTIQUE, (546, 415))
    pygame.draw.line(screen, GOLD_BORDER_INNER, (518, 440), (820, 440), 1)

    _draw_settings_glyph("globe", 528, 463)
    draw_text_left("Language", settings_label_font, TEXT_SOFT_WHITE, (546, 454))
    _draw_dropdown_box(DROPDOWN_LANG_RECT, "English", False, interactive=False)
    draw_text_left("English (full release only)", menu_version_font, TEXT_MUTED, (674, 482))

    draw_gold_pill(SETTINGS_RESET_BTN, "   RESET", primary=False)
    detective_icons.draw_icon(screen, "rotate_ccw", (SETTINGS_RESET_BTN.x + 36, SETTINGS_RESET_BTN.centery), size=16, color=GOLD_ANTIQUE, with_medallion=False)

    draw_gold_pill(SETTINGS_APPLY_BTN, "   APPLY", primary=True, dark_text_on_primary=True)
    detective_icons.draw_icon(screen, "check", (SETTINGS_APPLY_BTN.x + 36, SETTINGS_APPLY_BTN.centery), size=16, color=TEXT_DARK, with_medallion=False)

    mouse_pos = get_mouse_pos()
    if open_dropdown in ("resolution", "text_size"):
        base_rect = _dropdown_rect_for(open_dropdown)
        options = _dropdown_options_for(open_dropdown)
        list_h = len(options) * 26
        drop_rect = pygame.Rect(base_rect.x, base_rect.bottom + 2, base_rect.width, list_h)
        pygame.draw.rect(screen, PANEL_NAVY_DEEP, drop_rect, border_radius=6)
        pygame.draw.rect(screen, GOLD_BORDER, drop_rect, BORDER_THIN, border_radius=6)
        for idx, (lbl, _val) in enumerate(options):
            item_rect = pygame.Rect(drop_rect.x + 1, drop_rect.y + idx * 26, drop_rect.width - 2, 26)
            if item_rect.collidepoint(mouse_pos):
                pygame.draw.rect(screen, CARD_NAVY_HOVER, item_rect, border_radius=4)
            draw_text_left(lbl, settings_small_font, TEXT_SOFT_WHITE, (item_rect.x + 10, item_rect.y + 5))

    if show_reset_confirm:
        dim = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
        dim.fill((4, 7, 15, 228))
        screen.blit(dim, (0, 0))

        box = RESET_MODAL_RECT
        _draw_antique_panel(box, alpha=252)
        detective_icons.draw_icon(screen, "rotate_ccw", (box.centerx, box.y + 46), size=36, color=GOLD_WARM, with_medallion=True)
        rt_rect = RESET_TITLE_SURF.get_rect(center=(box.centerx, box.y + 102))
        screen.blit(RESET_TITLE_SHADOW, (rt_rect.x + 2, rt_rect.y + 3))
        screen.blit(RESET_TITLE_SURF, rt_rect.topleft)
        draw_text("Restore all audio, display, and gameplay defaults?", settings_label_font, TEXT_SOFT_WHITE, (box.centerx, box.y + 144))

        draw_gold_pill(RESET_CANCEL_BTN, "   CANCEL", primary=False)
        detective_icons.draw_close_icon(screen, (RESET_CANCEL_BTN.x + 34, RESET_CANCEL_BTN.centery), size=16, color=GOLD_ANTIQUE, with_medallion=False)

        draw_gold_pill(RESET_CONFIRM_BTN, "   CONFIRM", primary=True, dark_text_on_primary=True)
        detective_icons.draw_icon(screen, "check", (RESET_CONFIRM_BTN.x + 32, RESET_CONFIRM_BTN.centery), size=16, color=TEXT_DARK, with_medallion=False)

    draw_text_left("v1.0.4", menu_version_font, TEXT_MUTED, (34, HEIGHT - 36))


def draw_menu():
    screen.blit(MENU_BG_SURFACE, (0, 0))
    screen.blit(MENU_OVERLAY_SURFACE, (0, 0))
    _draw_menu_frame()

    title_rect = MENU_TITLE_SURF.get_rect(center=(500, 232))
    screen.blit(MENU_TITLE_SHADOW, (title_rect.x + 2, title_rect.y + 4))
    screen.blit(MENU_TITLE_SURF, title_rect.topleft)

    sub_rect = MENU_SUB_SURF.get_rect(center=(500, 290))
    screen.blit(MENU_SUB_SHADOW, (sub_rect.x + 1, sub_rect.y + 2))
    screen.blit(MENU_SUB_SURF, sub_rect.topleft)

    draw_gold_pill(start_menu_btn, "SELECT CHARACTER", primary=True, dark_text_on_primary=True)
    case_chosen = has_selected_case()
    draw_gold_pill(select_case_menu_btn, "SELECT CASE", primary=case_chosen, dark_text_on_primary=case_chosen)
    draw_gold_pill(load_menu_btn, "LOAD GAME", primary=False)
    draw_gold_pill(exit_menu_btn, "EXIT", primary=False)

    mouse_pos = get_mouse_pos()
    m_hover = menu_music_button.collidepoint(mouse_pos)
    m_muted = not game_settings["music_enabled"]
    detective_icons.draw_music_icon(screen, menu_music_button.center, size=34, hover=m_hover, muted=m_muted)

    s_hover = menu_settings_button.collidepoint(mouse_pos)
    detective_icons.draw_settings_icon(screen, menu_settings_button.center, size=34, hover=s_hover)

    draw_text_left("v1.0.4", menu_version_font, TEXT_MUTED, (34, HEIGHT - 36))


def draw_case_select():
    global case_select_scroll
    screen.blit(MENU_BG_SURFACE, (0, 0))
    screen.blit(CASE_SELECT_BG_OVERLAY, (0, 0))
    _draw_menu_frame()

    mouse_pos = get_mouse_pos()
    b_hover = CASE_BACK_BTN.collidepoint(mouse_pos)
    detective_icons.draw_back_icon(screen, (CASE_BACK_BTN.centerx, CASE_BACK_BTN.y + 22), size=34, hover=b_hover)
    draw_text("BACK", tiny_font, GOLD_LIGHT if b_hover else GOLD_ANTIQUE, (CASE_BACK_BTN.centerx, CASE_BACK_BTN.y + 52))

    s_hover = CASE_SETTINGS_BTN.collidepoint(mouse_pos)
    detective_icons.draw_settings_icon(screen, (CASE_SETTINGS_BTN.centerx, CASE_SETTINGS_BTN.y + 22), size=34, hover=s_hover)
    draw_text("SETTINGS", tiny_font, GOLD_LIGHT if s_hover else GOLD_ANTIQUE, (CASE_SETTINGS_BTN.centerx, CASE_SETTINGS_BTN.y + 52))

    _draw_antique_panel(CASE_PANEL_RECT, alpha=PANEL_OVERLAY_ALPHA)
    ct_rect = CASE_SEL_TITLE_SURF.get_rect(center=(CASE_PANEL_RECT.centerx, 62))
    screen.blit(CASE_SEL_TITLE_SHADOW, (ct_rect.x + 2, ct_rect.y + 3))
    screen.blit(CASE_SEL_TITLE_SURF, ct_rect.topleft)
    pygame.draw.line(screen, GOLD_BORDER_INNER, (256, 88), (852, 88), 1)

    card_h = 68
    card_gap = 8
    step = card_h + card_gap
    total_h = len(CASE_TYPE_DEFINITIONS) * step + 6
    max_scroll = max(0, total_h - CASE_LIST_RECT.height)
    case_select_scroll = max(0, min(case_select_scroll, max_scroll))

    screen.set_clip(CASE_LIST_RECT)
    for idx, item in enumerate(CASE_TYPE_DEFINITIONS):
        cy = CASE_LIST_RECT.y + 6 + idx * step - case_select_scroll
        card = pygame.Rect(CASE_LIST_RECT.x + 8, cy, CASE_LIST_RECT.width - 16, card_h)
        if card.bottom < CASE_LIST_RECT.top or card.top > CASE_LIST_RECT.bottom:
            continue

        is_selected = (pending_case_type == item["id"])
        hovering = CASE_LIST_RECT.collidepoint(mouse_pos) and card.collidepoint(mouse_pos)

        fill_col = CARD_NAVY_HOVER if (is_selected or hovering) else CARD_NAVY
        border_col = GOLD_LIGHT if is_selected else (GOLD_WARM if hovering else GOLD_BORDER)
        pygame.draw.rect(screen, fill_col, card)
        _draw_notched_gold_border(card, border_col, notch=5, width=BORDER_THIN)

        thumb_rect = pygame.Rect(card.x + 8, card.y + 6, CASE_THUMB_W, CASE_THUMB_H)
        thumb = CASE_THUMBNAILS.get(item["id"])
        if thumb is not None:
            screen.blit(thumb, thumb_rect.topleft)
        else:
            pygame.draw.rect(screen, PANEL_NAVY_DEEP, thumb_rect)
            draw_text(item["name"], settings_small_font, TEXT_MUTED, thumb_rect.center)
        pygame.draw.rect(screen, GOLD_BORDER, thumb_rect, 1)

        title_col = GOLD_LIGHT if is_selected else (GOLD_WARM if hovering else GOLD_ANTIQUE)
        label_name = ai_suspects.CASE_CATEGORY_LABELS.get(item["id"], item["name"]).upper()
        draw_text_left(label_name, case_card_title_font, title_col, (card.x + 174, card.y + 9))
        desc_w = card.width - 192
        for j, line in enumerate(wrap_text(item["description"], case_card_desc_font, desc_w)[:2]):
            draw_text_left(line, case_card_desc_font, TEXT_SOFT_WHITE if (is_selected or hovering) else TEXT_MUTED, (card.x + 174, card.y + 33 + j * 15))

    screen.set_clip(None)

    detective_icons.draw_icon(screen, "chevron_up", (CASE_SCROLL_TRACK.centerx, CASE_SCROLL_TRACK.top - 10), size=14, color=GOLD_ANTIQUE, with_medallion=False)
    detective_icons.draw_icon(screen, "chevron_down", (CASE_SCROLL_TRACK.centerx, CASE_SCROLL_TRACK.bottom + 10), size=14, color=GOLD_ANTIQUE, with_medallion=False)
    pygame.draw.rect(screen, PANEL_NAVY_DEEP, CASE_SCROLL_TRACK, border_radius=3)
    if max_scroll > 0:
        thumb_h = max(40, int(CASE_SCROLL_TRACK.height * (CASE_LIST_RECT.height / total_h)))
        thumb_y = CASE_SCROLL_TRACK.y + int((case_select_scroll / max_scroll) * (CASE_SCROLL_TRACK.height - thumb_h))
    else:
        thumb_h = CASE_SCROLL_TRACK.height
        thumb_y = CASE_SCROLL_TRACK.y
    pygame.draw.rect(screen, GOLD_WARM, (CASE_SCROLL_TRACK.x, thumb_y, CASE_SCROLL_TRACK.width, thumb_h), border_radius=3)

    if case_select_notice:
        draw_text(case_select_notice, small_font, GOLD_LIGHT, (CASE_PANEL_RECT.centerx, 520))
    elif has_selected_case():
        lbl = ai_suspects.CASE_CATEGORY_LABELS.get(selected_case_type, selected_case_type)
        draw_text(f"Selected Case Category: {lbl}", small_font, GOLD_WARM, (CASE_PANEL_RECT.centerx, 520))
    else:
        draw_text("Click a case category above to select it.", small_font, TEXT_MUTED, (CASE_PANEL_RECT.centerx, 520))

    can_confirm = pending_case_type is not None
    draw_gold_pill(CASE_SELECT_BTN, "SELECT CASE", primary=can_confirm, enabled=True, dark_text_on_primary=can_confirm)


def draw_profile_creation():
    screen.blit(PROFILE_BG_SURFACE, (0, 0))
    screen.blit(PROFILE_BG_OVERLAY, (0, 0))
    _draw_menu_frame()

    mouse_pos = get_mouse_pos()
    h_hover = profile_home_button.collidepoint(mouse_pos)
    detective_icons.draw_home_icon(screen, profile_home_button.center, size=34, hover=h_hover)
    draw_text("HOME", profile_nav_label_font, GOLD_LIGHT if h_hover else TEXT_SOFT_WHITE, (profile_home_button.centerx, profile_home_button.bottom + 9))

    m_hover = profile_music_button.collidepoint(mouse_pos)
    detective_icons.draw_music_icon(screen, profile_music_button.center, size=34, hover=m_hover, muted=(not game_settings["music_enabled"]))
    draw_text("MUSIC", profile_nav_label_font, GOLD_LIGHT if m_hover else TEXT_SOFT_WHITE, (profile_music_button.centerx, profile_music_button.bottom + 9))

    s_hover = profile_settings_button.collidepoint(mouse_pos)
    detective_icons.draw_settings_icon(screen, profile_settings_button.center, size=34, hover=s_hover)
    draw_text("SETTINGS", profile_nav_label_font, GOLD_LIGHT if s_hover else TEXT_SOFT_WHITE, (profile_settings_button.centerx, profile_settings_button.bottom + 9))

    pt_rect = PROFILE_TITLE_SURF.get_rect(center=(500, 36))
    screen.blit(PROFILE_TITLE_SHADOW, (pt_rect.x + 2, pt_rect.y + 3))
    screen.blit(PROFILE_TITLE_SURF, pt_rect.topleft)
    _draw_ornamental_divider(500, 62, half_w=150)

    for role in DETECTIVE_ROLES:
        _draw_detective_role_card(role, mouse_pos)

    pi_rect = IDENTITY_TITLE_SURF.get_rect(center=(500, 495))
    screen.blit(IDENTITY_TITLE_SHADOW, (pi_rect.x + 1, pi_rect.y + 2))
    screen.blit(IDENTITY_TITLE_SURF, pi_rect.topleft)
    draw_text("Every great investigation begins with a name", profile_desc_font, TEXT_MUTED, (500, 520))

    pygame.draw.rect(screen, INPUT_NAVY, profile_name_rect, border_radius=6)
    name_hover = profile_name_rect.collidepoint(mouse_pos)
    name_border = GOLD_LIGHT if profile_active_field == "name" else (GOLD_WARM if name_hover else GOLD_BORDER)
    pygame.draw.rect(screen, name_border, profile_name_rect, BORDER_THIN, border_radius=6)

    if profile_name_text:
        if profile_select_all and profile_active_field == "name":
            tw = min(profile_name_rect.width - 28, profile_input_font.size(profile_name_text)[0] + 6)
            pygame.draw.rect(screen, (72, 58, 28), (profile_name_rect.x + 12, profile_name_rect.y + 8, tw, profile_name_rect.height - 16), border_radius=4)
        draw_text_left(profile_name_text, profile_input_font, TEXT_SOFT_WHITE, (profile_name_rect.x + 14, profile_name_rect.y + 12))
    elif profile_active_field != "name":
        draw_text_left("Enter your detective name...", profile_input_font, TEXT_MUTED, (profile_name_rect.x + 14, profile_name_rect.y + 12))

    if profile_active_field == "name" and not profile_confirm_locked and (pygame.time.get_ticks() // 500) % 2 == 0:
        cx = min(profile_name_rect.right - 10, profile_name_rect.x + 14 + profile_input_font.size(profile_name_text)[0])
        pygame.draw.line(screen, GOLD_LIGHT, (cx, profile_name_rect.y + 10), (cx, profile_name_rect.y + 32), 2)

    draw_gold_pill(profile_submit_btn, "CONFIRM IDENTITY", primary=True, enabled=(not profile_confirm_locked), dark_text_on_primary=False)

    if profile_confirm_message:
        draw_text(profile_confirm_message, profile_desc_font, GOLD_LIGHT, (500, 608))
    elif profile_error:
        draw_text(profile_error, profile_desc_font, RED, (500, 608))

    draw_text_left("v1.0.4", menu_version_font, TEXT_MUTED, (34, HEIGHT - 34))


def draw_loading_screen():
    draw_gameplay_backdrop()
    _draw_antique_panel(pygame.Rect(180, 175, 640, 300), alpha=244)
    draw_text("PREPARING YOUR CASE", heading_font, GOLD_LIGHT, (500, 224))
    _draw_ornamental_divider(500, 248, half_w=130)
    cat_txt = ai_suspects.CASE_CATEGORY_LABELS.get(selected_case_type, "Mystery") if has_selected_case() else "Mystery"
    draw_text(f"Selected Category: {cat_txt}", small_font, GOLD_WARM, (500, 276))

    status_txt = loading_status_text or "Preparing the case..."
    draw_text(status_txt, small_font, WHITE, (500, 304))

    shown_pct = 100 if (case_generation_done and pending_case is not None and loading_progress >= 0.995) else min(98, int(loading_progress * 100))
    draw_text(f"{shown_pct}%", small_font, GOLD_LIGHT, (500, 336))

    bar_x, bar_y, bar_w, bar_h = 270, 360, 460, 22
    pygame.draw.rect(screen, PANEL_DEEP, (bar_x, bar_y, bar_w, bar_h), border_radius=10)
    pygame.draw.rect(screen, GOLD_BORDER_INNER, (bar_x, bar_y, bar_w, bar_h), 1, border_radius=10)
    fill_w = max(0, min(bar_w, int(round(bar_w * min(1.0, loading_progress)))))
    if fill_w > 0:
        pygame.draw.rect(screen, GOLD_WARM, (bar_x, bar_y, fill_w, bar_h), border_radius=10)
        if fill_w > 8:
            pygame.draw.rect(screen, GOLD_LIGHT, (bar_x + 2, bar_y + 2, max(2, fill_w - 4), 5), border_radius=4)
    draw_text(f"PLEASE WAIT, {detective_label()}", small_font, MUTED, (500, 422))


def _wrap_text_fit(text, base_font, max_w, max_h):
    """Wrap paragraph inside decorative page bounds, gently scaling font only if large text overflows."""
    f = base_font
    lines = wrap_text(text, f, max_w)
    lh = f.get_linesize() + 5
    if len(lines) * lh <= max_h:
        return f, lines, lh
    for pt in range(max(11, base_font.get_height() - 1), 10, -1):
        test_f = pygame.font.SysFont("georgia", pt)
        test_lines = wrap_text(text, test_f, max_w)
        test_lh = test_f.get_linesize() + 4
        if len(test_lines) * test_lh <= max_h:
            return test_f, test_lines, test_lh
    return f, lines, lh


def draw_investigation():
    draw_gameplay_backdrop()
    draw_gameplay_header(" INTRODUCTION", "CASE BRIEFING", current_case.get("title", ""))
    draw_global_top_nav()

    if not story_book_open and story_book_anim < 1.0:
        anim = story_book_anim if story_book_opening else 0.0
        scale_w = max(80, int(BOOK_COVER_RECT.width * (1.0 - anim * 0.15)))
        cover = pygame.Rect(0, BOOK_COVER_RECT.y, scale_w, BOOK_COVER_RECT.height)
        cover.centerx = 500
        sh = pygame.Surface((cover.width + 24, cover.height + 24), pygame.SRCALPHA)
        pygame.draw.rect(sh, (0, 0, 0, 150), sh.get_rect(), border_radius=14)
        screen.blit(sh, (cover.x - 10, cover.y - 6))

        pygame.draw.rect(screen, (36, 22, 18), cover, border_radius=12)
        pygame.draw.rect(screen, (22, 14, 11), (cover.x, cover.y, 26, cover.height), border_radius=8)
        _draw_notched_gold_border(cover.inflate(-16, -16), GOLD_WARM, notch=10, width=2)
        _draw_notched_gold_border(cover.inflate(-28, -28), GOLD_BORDER_INNER, notch=7, width=1)

        detective_icons.draw_icon(screen, "case_shield", (cover.centerx, cover.y + 84), size=48, color=GOLD_LIGHT, with_medallion=False)
        draw_text(f"CASE FILE #{case_file_number:02d}", tiny_font, GOLD_ANTIQUE, (cover.centerx, cover.y + 132))
        _draw_ornamental_divider(cover.centerx, cover.y + 150, half_w=92)

        t_lines = wrap_text(current_case.get("title", "Mystery Case").upper(), book_title_font, cover.width - 66)
        ty = cover.y + 190
        for line in t_lines[:3]:
            draw_text(line, book_title_font, GOLD_LIGHT, (cover.centerx, ty))
            ty += 30

        cat_label = ai_suspects.CASE_CATEGORY_LABELS.get(current_case.get("category"), "Mystery")
        draw_text(f"CATEGORY: {cat_label.upper()}", tiny_font, TEXT_MUTED, (cover.centerx, cover.y + 300))
        draw_text(f"ASSIGNED TO {detective_title().upper()}", tiny_font, GOLD_WARM, (cover.centerx, cover.y + 326))

        if not story_book_opening:
            draw_gold_pill(BOOK_START_BTN, "START CASE", primary=True, dark_text_on_primary=True)
    else:
        sp = BOOK_SPREAD_RECT
        sh = pygame.Surface((sp.width + 20, sp.height + 20), pygame.SRCALPHA)
        pygame.draw.rect(sh, (0, 0, 0, 145), sh.get_rect(), border_radius=14)
        screen.blit(sh, (sp.x - 10, sp.y - 4))

        pygame.draw.rect(screen, (34, 21, 16), sp, border_radius=12)
        pygame.draw.rect(screen, GOLD_BORDER, sp, 2, border_radius=12)

        left_page = pygame.Rect(sp.x + 18, sp.y + 16, sp.width // 2 - 26, sp.height - 32)
        right_page = pygame.Rect(sp.centerx + 8, sp.y + 16, sp.width // 2 - 26, sp.height - 32)

        for pg in (left_page, right_page):
            grad = _make_vertical_gradient(pg.width, pg.height, PARCHMENT_TOP, PARCHMENT_BOT)
            screen.blit(grad, pg.topleft)
            pygame.draw.rect(screen, GOLD_BORDER, pg, 1)
            pygame.draw.rect(screen, (158, 134, 88), pg.inflate(-14, -14), 1)

        pygame.draw.line(screen, (20, 12, 8), (sp.centerx, sp.y + 12), (sp.centerx, sp.bottom - 12), 4)

        pages = current_story_book.get("pages", [])
        pg_idx = max(0, min(len(pages) - 1, story_book_page)) if pages else 0
        page_obj = pages[pg_idx] if pages else {"heading": "CASE BRIEFING", "text": current_case.get("description", "")}

        t_lines = wrap_text(current_case.get("title", "").upper(), book_title_font, left_page.width - 44)
        ly = left_page.y + 34
        for line in t_lines[:2]:
            draw_text(line, book_title_font, INK_DARK, (left_page.centerx, ly))
            ly += 26
        cat_label = ai_suspects.CASE_CATEGORY_LABELS.get(current_case.get("category"), "Mystery")
        draw_text(f"CASE FILE #{case_file_number:02d}  •  {cat_label.upper()}", tiny_font, INK_MID, (left_page.centerx, ly + 8))

        ill_rect = pygame.Rect(0, 0, 316, 200)
        ill_rect.center = (left_page.centerx, ly + 130)
        page_heading_upper = str(page_obj.get("heading", "")).strip().upper()
        shared_story_ill = pg_idx in (0, 1) or page_heading_upper in ("WHAT HAPPENED?", "TIMELINE & STRANGE SCENE")
        ill_idx = 0 if shared_story_ill else pg_idx
        active_ill = (
            story_page_images[ill_idx]
            if (0 <= ill_idx < len(story_page_images) and story_page_images[ill_idx] is not None)
            else story_scene_image
        )
        if active_ill is not None:
            screen.blit(active_ill, ill_rect.topleft)
        else:
            pygame.draw.rect(screen, PANEL_NAVY, ill_rect, border_radius=6)
        pygame.draw.rect(screen, GOLD_BORDER, ill_rect, 2, border_radius=6)

        if pg_idx == 1 and clues:
            caption_txt = f"Key Details: {', '.join(c['name'] for c in clues[:2])}"
        elif pg_idx == 2 and suspects:
            caption_txt = f"Present: {', '.join(s['name'] for s in suspects[:3])}"
        elif pg_idx == 3:
            caption_txt = f"Lead Investigator: {detective_title()}"
        else:
            caption_txt = f"Victim: {current_case.get('victim', '')}"

        cap_font, cap_lines, cap_lh = _fit_wrapped_lines(
            caption_txt,
            [ink_font, tiny_font],
            left_page.width - 52,
            max_h=max(24, left_page.bottom - ill_rect.bottom - 20),
            extra_gap=2,
            max_lines=2,
        )
        vy = ill_rect.bottom + 20
        for vline in cap_lines:
            draw_text(vline, cap_font, INK_DARK, (left_page.centerx, vy))
            vy += cap_lh

        draw_text(page_obj.get("heading", ""), book_heading_font, INK_DARK, (right_page.centerx, right_page.y + 42))
        pygame.draw.line(screen, (158, 134, 88), (right_page.x + 42, right_page.y + 62), (right_page.right - 42, right_page.y + 62), 1)

        body_box = pygame.Rect(right_page.x + 28, right_page.y + 80, right_page.width - 56, 260)
        used_font, wrapped_lines, line_h = _wrap_text_fit(page_obj.get("text", ""), book_body_font, body_box.width, body_box.height)
        by = body_box.y
        for line in wrapped_lines:
            if by + line_h > body_box.bottom:
                break
            draw_text_left(line, used_font, INK_DARK, (body_box.x, by))
            by += line_h

        draw_text(f"PAGE {pg_idx + 1} / 4", tiny_font, INK_MID, (right_page.x + 68, right_page.bottom - 34))

        if pg_idx > 0:
            draw_gold_pill(BOOK_PREV_BTN, "< PREV", primary=False)
        if pg_idx < 3:
            draw_gold_pill(BOOK_NEXT_BTN, "NEXT >", primary=True, dark_text_on_primary=True)
        else:
            draw_gold_pill(BOOK_NEXT_BTN, "BEGIN INVESTIGATION", primary=True, dark_text_on_primary=True)


def _draw_chapter_card(rect, ch):
    ch_id = ch["id"]
    status = get_chapter_status(ch_id)
    available = status != "LOCKED"
    hovering = available and rect.collidepoint(get_mouse_pos())

    bg = CARD_NAVY_HOVER if hovering else CARD_NAVY
    border_c = GOLD_LIGHT if (hovering or status == "COMPLETED") else (GOLD_BORDER if available else GOLD_BORDER_INNER)
    width = BORDER_MEDIUM if (hovering or status == "AVAILABLE") else BORDER_THIN

    if hovering:
        glow = pygame.Surface((rect.width + 12, rect.height + 12), pygame.SRCALPHA)
        pygame.draw.rect(glow, (*GOLD_LIGHT, 34), glow.get_rect(), border_radius=10)
        screen.blit(glow, (rect.x - 6, rect.y - 6))

    pygame.draw.rect(screen, bg, rect, border_radius=8)
    _draw_notched_gold_border(rect, border_c, notch=6, width=width)

    thumb_rect = pygame.Rect(rect.x + 10, rect.y + 9, CHAPTER_THUMB_W, CHAPTER_THUMB_H)
    pygame.draw.rect(screen, PANEL_NAVY_DEEP, thumb_rect, border_radius=6)
    ch_img = CHAPTER_IMAGES.get(ch_id)
    if ch_img is not None:
        screen.blit(ch_img, thumb_rect.topleft)
        if not available:
            dim = pygame.Surface(thumb_rect.size, pygame.SRCALPHA)
            dim.fill((6, 10, 20, 130))
            screen.blit(dim, thumb_rect.topleft)
    else:
        draw_text(f"CH 0{ch_id}", tiny_font, GOLD_WARM if available else MUTED, thumb_rect.center)
    pygame.draw.rect(screen, border_c, thumb_rect, 1, border_radius=6)

    text_x = thumb_rect.right + 16
    text_w = rect.right - text_x - 134
    title_col = GOLD_LIGHT if available else TEXT_MUTED
    draw_text_left(ch["title"], subheading_font, title_col, (text_x, rect.y + 13))

    desc_col = TEXT_SOFT_WHITE if available else TEXT_MUTED
    dy = rect.y + 40
    for line in wrap_text(ch["description"], small_font, text_w)[:2]:
        draw_text_left(line, small_font, desc_col, (text_x, dy))
        dy += 20

    right_x = rect.right - 22
    if status == "COMPLETED":
        draw_text("COMPLETED", tiny_font, GREEN, (rect.right - 68, rect.y + 24))
    elif status == "AVAILABLE":
        draw_text("AVAILABLE", tiny_font, GOLD_LIGHT, (rect.right - 68, rect.y + 24))
    else:
        draw_text("LOCKED", tiny_font, TEXT_MUTED, (rect.right - 78, rect.y + 24))
        detective_icons.draw_lock_icon(screen, (right_x - 6, rect.y + 24), size=15, color=GOLD_BORDER)

    stars = get_chapter_stars(ch_id)
    for si in range(3):
        sx = rect.right - 92 + si * 22
        sy = rect.y + 62
        filled = si < stars
        scol = GOLD_WARM if filled else GOLD_BORDER_INNER
        detective_icons.draw_star_icon(screen, (sx, sy), size=16, color=scol, filled=filled)


def draw_chapter_selection():
    evaluate_chapter_progression()
    draw_gameplay_backdrop()
    draw_gameplay_header("", "CHAPTER SELECTION", current_case.get("title", ""))
    draw_global_top_nav()

    for idx, ch in enumerate(CHAPTER_DEFINITIONS):
        _draw_chapter_card(CHAPTER_LIST_CARDS[idx], ch)

    draw_gold_pill(STORY_INTRO_REOPEN_BTN, "STORY INTRO", primary=False)

    next_unlocked = bool(current_case_voted or (4 in completed_chapters))
    draw_gold_pill(NEXT_CASE_BTN, "NEXT CASE >", primary=next_unlocked, enabled=next_unlocked, dark_text_on_primary=True, locked_icon=(not next_unlocked))

    if new_story_error:
        draw_text(new_story_error, small_font, RED, (510, 598))
    elif chapter_notice:
        draw_text(chapter_notice, small_font, RED, (510, 598))
    elif not next_unlocked:
        draw_text("Complete all 4 chapters and your final vote to unlock NEXT CASE.", small_font, TEXT_MUTED, (510, 598))


def _build_scene_hint_text():
    if not game_settings["ai_hints_enabled"]:
        return "AI Assistant is OFF. Toggle ON in the top-right corner or Settings for case hints."
    undiscovered = [c for c in clues if c["name"] not in discovered_clues]
    if not undiscovered:
        return f"All 4 clues collected, {detective_title()}! Advance to Chapter 02 to meet the suspects."
    target = undiscovered[0]
    anchor_label = target.get("anchor_name", "").strip()
    if anchor_label:
        return f"Tip: Look carefully near the {anchor_label}."
    zone_hint = {
        "left_desk": "Try inspecting objects along the left table or vanity surface.",
        "window_side": "Look carefully around the upper/mid-left window area.",
        "center_floor": "Examine items across the central rug or foreground desk.",
        "right_cabinet": "Check the right cabinet or side shelf carefully.",
    }.get(target.get("zone", ""), "Use EXAMINE SCENE to highlight areas you haven't searched yet.")
    return f"Tip: {zone_hint}"


def draw_crime_scene():
    draw_gameplay_backdrop()
    draw_gameplay_header("CHAPTER 01", "CRIME SCENE", current_case.get("title", ""))
    draw_global_top_nav()

    screen.blit(crime_scene_image, SCENE_VIEW_RECT.topleft)
    _draw_notched_gold_border(SCENE_VIEW_RECT, GOLD_BORDER, notch=8, width=2)

    mpos = get_mouse_pos()
    pulse_active = examine_scene_timer > 0.0
    pulse_alpha = int(110 + 75 * math.sin(pygame.time.get_ticks() * 0.008)) if pulse_active else 0

    if selected_clue is None and not show_clues_panel:
        for clue in clues:
            rect = clue["rect"]
            found = clue["name"] in discovered_clues
            hovered = rect.collidepoint(mpos)
            if hovered:
                glow = pygame.Surface(rect.size, pygame.SRCALPHA)
                border_c = GREEN if found else GOLD_LIGHT
                pygame.draw.rect(glow, (*border_c, 36), glow.get_rect(), border_radius=10)
                screen.blit(glow, rect.topleft)
                pygame.draw.rect(screen, border_c, rect, 2, border_radius=10)
                if found:
                    draw_text(f"{clue['name']} (Found)", tiny_font, GREEN, (rect.centerx, max(SCENE_VIEW_RECT.top + 14, rect.top - 10)))
            elif pulse_active and not found:
                glow = pygame.Surface(rect.size, pygame.SRCALPHA)
                pygame.draw.rect(glow, (*GOLD_LIGHT, max(20, pulse_alpha // 3)), glow.get_rect(), border_radius=10)
                pygame.draw.rect(glow, (*GOLD_LIGHT, pulse_alpha), glow.get_rect(), 2, border_radius=10)
                screen.blit(glow, rect.topleft)

    draw_gold_pill(CS_EXAMINE_SCENE_BTN, "EXAMINE SCENE", primary=False)
    draw_gold_pill(CS_EVIDENCE_LOG_BTN, "EVIDENCE LOG", primary=False)
    draw_gold_pill(CS_NOTES_BTN, "INVESTIGATION NOTES", primary=False)

    _draw_antique_panel(CS_PROGRESS_RECT, alpha=235)
    draw_text("INVESTIGATION PROGRESS", tiny_font, GOLD_WARM, (CS_PROGRESS_RECT.centerx, CS_PROGRESS_RECT.y + 18))
    draw_text(f"{len(discovered_clues)} / {len(clues)} EVIDENCE FOUND", small_font, WHITE, (CS_PROGRESS_RECT.centerx, CS_PROGRESS_RECT.y + 42))
    bar = pygame.Rect(CS_PROGRESS_RECT.x + 14, CS_PROGRESS_RECT.y + 62, CS_PROGRESS_RECT.width - 28, 10)
    pygame.draw.rect(screen, PANEL_NAVY_DEEP, bar, border_radius=5)
    pygame.draw.rect(screen, GOLD_BORDER_INNER, bar, 1, border_radius=5)
    ratio = len(discovered_clues) / max(1, len(clues))
    if ratio > 0:
        pygame.draw.rect(screen, GOLD_WARM, (bar.x, bar.y, max(8, int(bar.width * ratio)), bar.height), border_radius=5)

    _draw_antique_panel(CS_HINT_BOX_RECT, alpha=232)
    detective_icons.draw_icon(screen, "bulb", (CS_HINT_BOX_RECT.x + 22, CS_HINT_BOX_RECT.y + 20), size=16, color=GOLD_LIGHT, with_medallion=False)
    draw_text_left("AI ASSISTANT HINT", tiny_font, GOLD_WARM, (CS_HINT_BOX_RECT.x + 34, CS_HINT_BOX_RECT.y + 14))
    hint_txt = hint_message if hint_message else _build_scene_hint_text()
    hy = CS_HINT_BOX_RECT.y + 38
    for line in wrap_text(hint_txt, settings_small_font, CS_HINT_BOX_RECT.width - 24)[:7]:
        draw_text_left(line, settings_small_font, TEXT_SOFT_WHITE if game_settings["ai_hints_enabled"] else TEXT_MUTED, (CS_HINT_BOX_RECT.x + 12, hy))
        hy += 19

    ch1_done = _all_clues_discovered()
    draw_gold_pill(CS_NEXT_CHAPTER_BTN, "NEXT CHAPTER >", primary=ch1_done, enabled=ch1_done, dark_text_on_primary=True, locked_icon=(not ch1_done))

    if selected_clue is not None:
        dim = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
        dim.fill((4, 7, 15, 195))
        screen.blit(dim, (0, 0))

        box = pygame.Rect(CLUE_MODAL_RECT)
        if clue_examined:
            box.height = 374
        _draw_antique_panel(box, alpha=250)
        draw_text("EVIDENCE INSPECTION", heading_font, GOLD_LIGHT, (box.centerx, box.y + 30))
        _draw_ornamental_divider(box.centerx, box.y + 52, half_w=135)

        close_hover = CLUE_MODAL_CLOSE_X.collidepoint(mpos)
        detective_icons.draw_close_icon(screen, CLUE_MODAL_CLOSE_X.center, size=28, hover=close_hover)

        thumb_box = pygame.Rect(box.x + 28, box.y + 72, 200, 146)
        if selected_clue.get("thumb") is not None:
            screen.blit(selected_clue["thumb"], thumb_box.topleft)
        else:
            pygame.draw.rect(screen, CARD_NAVY, thumb_box, border_radius=6)
        pygame.draw.rect(screen, GOLD_BORDER, thumb_box, 2, border_radius=6)

        tx = thumb_box.right + 20
        tw = box.right - tx - 26
        draw_text_left(selected_clue["name"].upper(), subheading_font, GOLD_WARM, (tx, box.y + 74))

        desc_txt = " ".join(selected_clue["description"]) if isinstance(selected_clue["description"], list) else str(selected_clue["description"])
        dy = box.y + 104
        for line in wrap_text(desc_txt, small_font, tw)[:6]:
            draw_text_left(line, small_font, WHITE, (tx, dy))
            dy += 19

        if clue_examined:
            obs_y = max(thumb_box.bottom + 14, dy + 6)
            obs_box = pygame.Rect(box.x + 28, obs_y, box.width - 56, 78)
            pygame.draw.rect(screen, CARD_NAVY_SELECTED, obs_box, border_radius=6)
            pygame.draw.rect(screen, GOLD_WARM, obs_box, 1, border_radius=6)
            draw_text_left("CLOSER OBSERVATION:", tiny_font, GOLD_LIGHT, (obs_box.x + 12, obs_box.y + 8))
            oy = obs_box.y + 26
            for line in wrap_text(selected_clue.get("examine_detail", ""), settings_small_font, obs_box.width - 24)[:2]:
                draw_text_left(line, settings_small_font, WHITE, (obs_box.x + 12, oy))
                oy += 19

        ex_btn = pygame.Rect(CLUE_EXAMINE_BTN.x, box.bottom - 58, CLUE_EXAMINE_BTN.width, CLUE_EXAMINE_BTN.height)
        col_btn = pygame.Rect(CLUE_COLLECT_BTN.x, box.bottom - 58, CLUE_COLLECT_BTN.width, CLUE_COLLECT_BTN.height)
        already_found = selected_clue["name"] in discovered_clues

        draw_gold_pill(ex_btn, "EXAMINED" if clue_examined else "EXAMINE", primary=False, enabled=(not clue_examined))
        draw_gold_pill(col_btn, "EVIDENCE COLLECTED" if already_found else "COLLECT EVIDENCE", primary=True, enabled=(not already_found), dark_text_on_primary=True)


_CARD_NAME_FONTS = None
_CARD_DESC_FONTS = None
_CARD_META_FONTS = None


def _get_card_font_sets():
    global _CARD_NAME_FONTS, _CARD_DESC_FONTS, _CARD_META_FONTS
    if _CARD_NAME_FONTS is None:
        _CARD_NAME_FONTS = [
            pygame.font.SysFont("georgia", 17, bold=True),
            pygame.font.SysFont("georgia", 15, bold=True),
            pygame.font.SysFont("georgia", 13, bold=True),
        ]
        _CARD_META_FONTS = [
            pygame.font.SysFont("arial", 12, bold=True),
            pygame.font.SysFont("arial", 11, bold=True),
            pygame.font.SysFont("arial", 10, bold=True),
        ]
        _CARD_DESC_FONTS = [
            pygame.font.SysFont("arial", 13),
            pygame.font.SysFont("arial", 12),
            pygame.font.SysFont("arial", 11),
        ]
    return _CARD_NAME_FONTS, _CARD_META_FONTS, _CARD_DESC_FONTS


def draw_suspects():
    evaluate_chapter_progression()
    draw_gameplay_backdrop()
    draw_gameplay_header("CHAPTER 02", "MEET THE SUSPECTS", f"{current_case.get('title', '')}  •  {len(met_suspects)} / 3 SUSPECTS MET")
    draw_global_top_nav()

    name_fonts, meta_fonts, desc_fonts = _get_card_font_sets()

    for i, suspect in enumerate(suspects):
        card = GALLERY_CARDS[i]
        btn_rect = GALLERY_CARD_BTNS[i]
        reviewed = i in met_suspects
        hover = card.collidepoint(get_mouse_pos())
        _draw_antique_panel(card, alpha=238, fill_rgb=CARD_NAVY_HOVER if hover else CARD_NAVY)

        inner_clip = card.inflate(-14, -12)
        screen.set_clip(inner_clip)

        inner_w = card.width - 36
        portrait_center = (card.centerx, card.y + 84)
        draw_avatar(suspect, portrait_center, (164, 140), border_color=GOLD_LIGHT if reviewed else GOLD_BORDER)

        cur_y = card.y + 168
        n_font, n_lines, n_lh = _fit_wrapped_lines(
            suspect["name"].upper(),
            name_fonts,
            inner_w,
            max_h=44,
            extra_gap=2,
            max_lines=2,
        )
        for nline in n_lines:
            draw_text(nline, n_font, GOLD_LIGHT, (card.centerx, cur_y))
            cur_y += n_lh

        cur_y += 2
        meta_txt = f"Age {suspect['age']} • {suspect['occupation']}"
        m_font, m_lines, m_lh = _fit_wrapped_lines(
            meta_txt,
            meta_fonts,
            inner_w,
            max_h=34,
            extra_gap=2,
            max_lines=2,
        )
        for mline in m_lines:
            draw_text(mline, m_font, GOLD_ANTIQUE, (card.centerx, cur_y))
            cur_y += m_lh

        status_cy = btn_rect.top - 18
        status_top_limit = status_cy - 14
        intro_txt = suspect.get("first_impression") or (
            suspect["description"][0] if suspect["description"] else ""
        )
        avail_desc_h = max(0, status_top_limit - (cur_y + 4))
        if intro_txt and avail_desc_h >= 16:
            d_font, d_lines, d_lh = _fit_wrapped_lines(
                intro_txt,
                desc_fonts,
                inner_w,
                max_h=avail_desc_h,
                extra_gap=3,
                max_lines=4,
            )
            iy = cur_y + 6
            for dline in d_lines:
                if iy + d_lh // 2 > status_top_limit:
                    break
                draw_text(dline, d_font, TEXT_MUTED, (card.centerx, iy))
                iy += d_lh

        if reviewed:
            detective_icons.draw_check_badge_icon(screen, (card.centerx - 38, status_cy), size=19, color=GREEN)
            draw_text("REVIEWED", tiny_font, GREEN, (card.centerx + 12, status_cy))
        else:
            pygame.draw.circle(screen, GOLD_BORDER, (card.centerx - 38, status_cy), 8, 1)
            draw_text("NOT MET", tiny_font, TEXT_MUTED, (card.centerx + 12, status_cy))

        screen.set_clip(None)
        draw_gold_pill(btn_rect, "VIEW PROFILE", primary=True, dark_text_on_primary=True)

    draw_gold_pill(PREV_CHAPTER_BTN, "< PREVIOUS CHAPTER", primary=False)
    ch2_done = _all_suspects_met()
    draw_gold_pill(NEXT_CHAPTER_BTN, "NEXT CHAPTER >", primary=ch2_done, enabled=ch2_done, dark_text_on_primary=True, locked_icon=(not ch2_done))


def draw_profile():
    """Opened Suspect Profile: contains ONLY the circular X close button (no View Clues / Prev / Next / Close Profile)."""
    draw_gameplay_backdrop()
    suspect = suspects[selected_suspect]
    draw_gameplay_header("CHAPTER 02", "MEET THE SUSPECTS", current_case.get("title", ""))
    draw_global_top_nav()

    name_fonts, _meta_fonts, desc_fonts = _get_card_font_sets()

    _draw_antique_panel(PROFILE_LEFT_CARD, alpha=244)
    draw_avatar(suspect, (PROFILE_LEFT_CARD.centerx, PROFILE_LEFT_CARD.y + 126), (186, 198), border_color=GOLD_LIGHT)
    ln_font, ln_lines, ln_lh = _fit_wrapped_lines(
        suspect["name"].upper(),
        name_fonts,
        PROFILE_LEFT_CARD.width - 28,
        max_h=52,
        extra_gap=2,
        max_lines=2,
    )
    lny = PROFILE_LEFT_CARD.y + 252
    for nline in ln_lines:
        draw_text(nline, ln_font, GOLD_LIGHT, (PROFILE_LEFT_CARD.centerx, lny))
        lny += ln_lh
    badge_y = max(lny + 18, PROFILE_LEFT_CARD.y + 312)
    detective_icons.draw_check_badge_icon(screen, (PROFILE_LEFT_CARD.centerx, badge_y), size=26, color=GREEN)
    draw_text("REVIEWED", tiny_font, GREEN, (PROFILE_LEFT_CARD.centerx, badge_y + 28))

    _draw_antique_panel(PROFILE_RIGHT_CARD, alpha=246)
    max_title_w = PROFILE_CLOSE_X_BTN.left - PROFILE_RIGHT_CARD.x - 28
    title_txt = _ellipsize_to_width(f"SUSPECT PROFILE: {suspect['name'].upper()}", subheading_font, max_title_w)
    title_cx = (PROFILE_RIGHT_CARD.x + 18 + PROFILE_CLOSE_X_BTN.left - 8) // 2
    draw_text(title_txt, subheading_font, GOLD_LIGHT, (title_cx, PROFILE_RIGHT_CARD.y + 30))
    _draw_ornamental_divider(PROFILE_RIGHT_CARD.centerx - 12, PROFILE_RIGHT_CARD.y + 52, half_w=148)

    x_hover = PROFILE_CLOSE_X_BTN.collidepoint(get_mouse_pos())
    detective_icons.draw_close_icon(screen, PROFILE_CLOSE_X_BTN.center, size=30, hover=x_hover)

    lx = PROFILE_RIGHT_CARD.x + 26
    vx = PROFILE_RIGHT_CARD.x + 178
    vw = PROFILE_RIGHT_CARD.right - vx - 22
    mw = PROFILE_RIGHT_CARD.right - lx - 24
    y = PROFILE_RIGHT_CARD.y + 70

    screen.set_clip(PROFILE_RIGHT_CARD.inflate(-12, -12))
    for lbl, val in (
        ("Full Name:", suspect["name"]),
        ("Age:", str(suspect["age"])),
        ("Occupation:", suspect["occupation"]),
        ("Relationship:", suspect["relationship"]),
    ):
        draw_text_left(lbl, settings_small_font, GOLD_WARM, (lx, y))
        val_lines = wrap_text(val, settings_small_font, vw)[:2] or [str(val)]
        for vline in val_lines:
            draw_text_left(vline, settings_small_font, WHITE, (vx, y))
            y += 19
        y += 4

    y += 6
    sections = (
        ("BACKGROUND", suspect.get("background") or " ".join(suspect.get("description", [])[:2])),
        ("PERSONALITY", suspect.get("personality") or "Guarded under questioning."),
        ("INITIAL IMPRESSION", suspect.get("first_impression") or "Observe details carefully before judging."),
    )
    bottom_limit = PROFILE_RIGHT_CARD.bottom - 14
    for s_idx, (sec_title, sec_body) in enumerate(sections):
        if y + 32 > bottom_limit:
            break
        draw_text_left(sec_title, tiny_font, GOLD_WARM, (lx, y))
        y += 17
        rem_sections = len(sections) - s_idx
        sec_budget = max(18, (bottom_limit - y - (rem_sections - 1) * 24) // rem_sections if rem_sections > 1 else bottom_limit - y)
        b_font, b_lines, b_lh = _fit_wrapped_lines(
            sec_body,
            desc_fonts,
            mw,
            max_h=max(sec_budget, 36),
            extra_gap=2,
            max_lines=4,
        )
        for line in b_lines:
            if y + b_lh > bottom_limit:
                break
            draw_text_left(line, b_font, TEXT_SOFT_WHITE, (lx, y))
            y += b_lh
        y += 6
    screen.set_clip(None)


def draw_interrogation_select():
    _sync_interrogation_completion()
    evaluate_chapter_progression()
    draw_gameplay_backdrop()
    draw_gameplay_header(
        "CHAPTER 03",
        "INTERROGATION",
        f"{current_case.get('title', '')}  •  {len(successfully_interrogated_suspects)} / 3 SUSPECTS QUESTIONED (min {ai_suspects.MEANINGFUL_TURNS_REQUIRED} meaningful Q&A each)",
    )
    draw_global_top_nav()

    name_fonts, meta_fonts, _desc_fonts = _get_card_font_sets()
    progress = ai_suspects.get_interrogation_progress()
    for i, suspect in enumerate(suspects):
        card = GALLERY_CARDS[i]
        btn_rect = GALLERY_CARD_BTNS[i]
        info = progress.get(i, {"meaningful_turns": 0, "required_turns": ai_suspects.MEANINGFUL_TURNS_REQUIRED, "completed": False})
        turns = info["meaningful_turns"]
        req_turns = info.get("required_turns", ai_suspects.MEANINGFUL_TURNS_REQUIRED)
        completed = info["completed"]
        hover = card.collidepoint(get_mouse_pos())

        _draw_antique_panel(card, alpha=238, fill_rgb=CARD_NAVY_HOVER if hover else CARD_NAVY)
        screen.set_clip(card.inflate(-14, -12))

        inner_w = card.width - 36
        draw_avatar(suspect, (card.centerx, card.y + 84), (164, 140), border_color=GREEN if completed else GOLD_BORDER)

        cur_y = card.y + 168
        n_font, n_lines, n_lh = _fit_wrapped_lines(
            suspect["name"].upper(),
            name_fonts,
            inner_w,
            max_h=44,
            extra_gap=2,
            max_lines=2,
        )
        for nline in n_lines:
            draw_text(nline, n_font, GOLD_LIGHT, (card.centerx, cur_y))
            cur_y += n_lh

        cur_y += 4
        m_font, m_lines, m_lh = _fit_wrapped_lines(
            suspect["role"],
            meta_fonts,
            inner_w,
            max_h=34,
            extra_gap=2,
            max_lines=2,
        )
        for mline in m_lines:
            draw_text(mline, m_font, GOLD_ANTIQUE, (card.centerx, cur_y))
            cur_y += m_lh

        status_cy = btn_rect.top - 22
        if completed:
            detective_icons.draw_check_badge_icon(screen, (card.centerx - 52, status_cy), size=19, color=GREEN)
            draw_text(f"INTERROGATED ({turns}/{req_turns})", tiny_font, GREEN, (card.centerx + 18, status_cy))
        elif turns > 0:
            draw_text(f"IN PROGRESS ({turns}/{req_turns})", tiny_font, GOLD_WARM, (card.centerx, status_cy))
        else:
            draw_text(f"NOT QUESTIONED (0/{req_turns})", tiny_font, TEXT_MUTED, (card.centerx, status_cy))

        screen.set_clip(None)
        draw_gold_pill(btn_rect, "INTERROGATE", primary=True, dark_text_on_primary=True)

    draw_gold_pill(PREV_CHAPTER_BTN, "< PREVIOUS CHAPTER", primary=False)
    ch3_done = _all_suspects_interrogated()
    draw_gold_pill(NEXT_CHAPTER_BTN, "NEXT CHAPTER >", primary=ch3_done, enabled=ch3_done, dark_text_on_primary=True, locked_icon=(not ch3_done))


def _draw_input_bar_text(bar_rect, text_value, cursor_pos, placeholder, is_active, select_all=False):
    pygame.draw.rect(screen, INPUT_NAVY, bar_rect, border_radius=8)
    pygame.draw.rect(screen, GOLD_LIGHT if is_active else GOLD_BORDER, bar_rect, 2 if is_active else 1, border_radius=8)
    pad_x = 14
    max_text_w = max(40, bar_rect.width - pad_x * 2 - 4)
    text_y = bar_rect.y + max(6, (bar_rect.height - dialogue_font.get_height()) // 2)

    if not text_value:
        draw_text_left(placeholder, dialogue_font, TEXT_MUTED, (bar_rect.x + pad_x, text_y))
        if is_active and (pygame.time.get_ticks() // 500) % 2 == 0:
            cx = bar_rect.x + pad_x
            pygame.draw.line(screen, GOLD_LIGHT, (cx, bar_rect.y + 9), (cx, bar_rect.bottom - 9), 2)
        return

    cpos = max(0, min(len(text_value), cursor_pos))
    start_idx = 0
    while start_idx < cpos and dialogue_font.size(text_value[start_idx:cpos])[0] > max_text_w - 12:
        start_idx += 1
    end_idx = len(text_value)
    while end_idx > cpos and dialogue_font.size(text_value[start_idx:end_idx])[0] > max_text_w:
        end_idx -= 1
    vis = text_value[start_idx:end_idx]
    before_cursor = text_value[start_idx:cpos]
    if is_active and select_all and vis:
        sel_w = min(max_text_w, dialogue_font.size(vis)[0] + 4)
        pygame.draw.rect(screen, (78, 62, 28), (bar_rect.x + pad_x - 2, bar_rect.y + 7, sel_w, bar_rect.height - 14), border_radius=4)
    draw_text_left(vis, dialogue_font, (248, 244, 234), (bar_rect.x + pad_x, text_y))
    if is_active and (pygame.time.get_ticks() // 500) % 2 == 0:
        cx = min(bar_rect.right - pad_x, bar_rect.x + pad_x + dialogue_font.size(before_cursor)[0])
        pygame.draw.line(screen, GOLD_LIGHT, (cx, bar_rect.y + 9), (cx, bar_rect.bottom - 9), 2)


def _is_error_or_timeout_msg(txt):
    low = str(txt or "").strip().lower()
    return (
        low.startswith("response timed out")
        or low.startswith("connection interrupted")
        or low.startswith("ai error:")
    )


def _draw_chat_bubbles_panel(
    panel_rect,
    history,
    speaker_mode,
    left_name,
    reveal_chars,
    waiting,
    scroll_offset,
    wait_elapsed=0.0,
    selected_msg_idx=None,
    retry_available=False,
):
    global _chat_bubble_hitboxes, _chat_scroll_track_rect, _chat_scroll_thumb_rect
    global _chat_max_scroll, _chat_scroll_latest_btn, _chat_copy_btn, _chat_retry_btn
    _draw_antique_panel(panel_rect, alpha=244)

    _chat_bubble_hitboxes = []
    _chat_scroll_track_rect = None
    _chat_scroll_thumb_rect = None
    _chat_scroll_latest_btn = None
    _chat_copy_btn = None
    _chat_retry_btn = None

    inner = pygame.Rect(panel_rect.x + 18, panel_rect.y + 38, panel_rect.width - 48, panel_rect.height - 56)
    max_bubble_w = int(inner.width * 0.78)
    lh = dialogue_font.get_linesize() + 5
    speaker_h = dialogue_speaker_font.get_linesize() + 5
    left_text_offset = 60
    left_right_pad = 20
    user_horiz_pad = 18
    det_speaker_tag = detective_label()

    items = list(history)
    last_ast_idx = max((idx for idx, it in enumerate(items) if it["role"] == "assistant"), default=-1)

    rendered_blocks = []
    if not items and not waiting:
        welcome = (
            f"Hello, {detective_title()}! Ask me about clues, contradictions, or what to check next."
            if speaker_mode == "assistant"
            else f"{left_name} sits across the table, waiting for your first question."
        )
        rendered_blocks.append((None, "assistant", welcome, False, False))
    else:
        for idx, it in enumerate(items):
            raw_txt = it["text"]
            txt = raw_txt
            if idx == last_ast_idx and it["role"] == "assistant":
                txt = raw_txt[:int(reveal_chars)]
            rendered_blocks.append((idx, it["role"], txt, False, _is_error_or_timeout_msg(raw_txt)))
    if waiting:
        dots = "." * (1 + (pygame.time.get_ticks() // 380) % 3)
        secs = f" ({int(wait_elapsed)}s)" if wait_elapsed >= 4.0 else ""
        thinking_txt = (
            f"AI ASSISTANT IS THINKING{dots}{secs}"
            if speaker_mode == "assistant"
            else f"SUSPECT IS THINKING{dots}{secs}"
        )
        rendered_blocks.append((None, "assistant", thinking_txt, True, False))

    layout_bubbles = []
    cur_y = 6
    for msg_idx, role, txt, is_thinking, is_error in rendered_blocks:
        if role == "user":
            wrap_w = max_bubble_w - user_horiz_pad * 2
            lines = wrap_text(txt, dialogue_font, wrap_w) or [""]
            max_line_w = max(
                [dialogue_font.size(l)[0] for l in lines]
                + [dialogue_speaker_font.size(det_speaker_tag)[0]]
                + [120]
            )
            bw = min(max_bubble_w, max_line_w + user_horiz_pad * 2)
        else:
            wrap_w = max_bubble_w - left_text_offset - left_right_pad
            lines = wrap_text(txt, dialogue_font, wrap_w) or [""]
            speaker_tag = ("AI ASSISTANT" if speaker_mode == "assistant" else left_name.upper())
            if is_error:
                speaker_tag = "CONNECTION / TIMEOUT NOTICE"
            max_line_w = max(
                [dialogue_font.size(l)[0] for l in lines]
                + [dialogue_speaker_font.size(speaker_tag)[0]]
                + [150]
            )
            bw = min(max_bubble_w, max_line_w + left_text_offset + left_right_pad)

        bh = max(66, speaker_h + len(lines) * lh + 24)
        layout_bubbles.append((msg_idx, role, lines, is_thinking, is_error, bw, bh, cur_y))
        cur_y += bh + 14

    total_h = cur_y
    max_scroll = max(0, total_h - inner.height)
    _chat_max_scroll = max_scroll
    scroll_offset = max(0, min(scroll_offset, max_scroll))

    screen.set_clip(inner)
    for msg_idx, role, lines, is_thinking, is_error, bw, bh, by in layout_bubbles:
        dy = inner.y + by - scroll_offset
        if dy + bh < inner.y or dy > inner.bottom:
            continue
        is_sel = (msg_idx is not None and selected_msg_idx == msg_idx)
        if role == "user":
            bx = inner.right - bw - 8
            brect = pygame.Rect(bx, dy, bw, bh)
            if is_sel:
                pygame.draw.rect(screen, (*GOLD_LIGHT, 28), brect.inflate(6, 6), border_radius=12)
            pygame.draw.rect(screen, (52, 39, 19), brect, border_radius=10)
            pygame.draw.line(screen, GOLD_WARM, (brect.right - 4, brect.y + 10), (brect.right - 4, brect.bottom - 10), 3)
            _draw_notched_gold_border(brect, GOLD_LIGHT if is_sel else GOLD_WARM, notch=5, width=2 if is_sel else 1)
            draw_text_left(det_speaker_tag, dialogue_speaker_font, GOLD_LIGHT, (bx + user_horiz_pad, dy + 10))
            ty = dy + 10 + speaker_h
            for l in lines:
                draw_text_left(l, dialogue_font, (254, 249, 236), (bx + user_horiz_pad, ty))
                ty += lh
        else:
            bx = inner.x + 6
            brect = pygame.Rect(bx, dy, bw, bh)
            if is_sel:
                pygame.draw.rect(screen, (*GOLD_LIGHT, 28), brect.inflate(6, 6), border_radius=12)
            if is_error:
                fill_rgb = (42, 18, 24)
                b_col = GOLD_LIGHT if is_sel else RED
            elif speaker_mode == "assistant":
                fill_rgb = (14, 28, 52) if is_thinking else (11, 23, 44)
                b_col = GOLD_LIGHT if is_sel else ((112, 186, 206) if is_thinking else GOLD_BORDER)
            else:
                fill_rgb = (20, 30, 54) if is_thinking else (14, 21, 38)
                b_col = GOLD_LIGHT if is_sel else (GOLD_WARM if is_thinking else GOLD_BORDER)

            pygame.draw.rect(screen, fill_rgb, brect, border_radius=10)
            if speaker_mode == "assistant" and not is_error:
                pygame.draw.line(screen, (94, 184, 204), (brect.x + 4, brect.y + 10), (brect.x + 4, brect.bottom - 10), 3)
            _draw_notched_gold_border(brect, b_col, notch=5, width=2 if is_sel else 1)

            av_center = (bx + 30, dy + 30)
            if speaker_mode == "assistant":
                detective_icons.draw_ai_assistant_icon(screen, av_center, size=28, active=game_settings["ai_hints_enabled"], show_status_pill=False)
                speaker_label = "NOTICE" if is_error else "AI ASSISTANT"
                sp_col = RED if is_error else (164, 224, 240)
            else:
                draw_avatar(suspects[selected_suspect], av_center, (34, 34))
                speaker_label = "NOTICE" if is_error else left_name.upper()
                sp_col = RED if is_error else GOLD_WARM
            draw_text_left(speaker_label, dialogue_speaker_font, sp_col, (bx + left_text_offset, dy + 10))
            ty = dy + 10 + speaker_h
            txt_col = GOLD_LIGHT if is_thinking else ((252, 212, 208) if is_error else (246, 241, 228))
            for l in lines:
                draw_text_left(l, dialogue_font, txt_col, (bx + left_text_offset, ty))
                ty += lh

        if msg_idx is not None and not is_thinking:
            hit = brect.clip(inner)
            if hit.height > 6 and hit.width > 6:
                _chat_bubble_hitboxes.append((hit, msg_idx, items[msg_idx]["text"]))
    screen.set_clip(None)

    has_copyable = any(it.get("text") for it in items)
    if has_copyable:
        copy_label = "COPY SELECTED" if (selected_msg_idx is not None and 0 <= selected_msg_idx < len(items)) else "COPY LAST"
        copy_rect = pygame.Rect(panel_rect.right - 146, panel_rect.y + 8, 124, 22)
        _chat_copy_btn = copy_rect
        c_hover = copy_rect.collidepoint(get_mouse_pos())
        pygame.draw.rect(screen, (36, 30, 18) if selected_msg_idx is not None else CARD_NAVY, copy_rect, border_radius=11)
        pygame.draw.rect(screen, GOLD_LIGHT if (c_hover or selected_msg_idx is not None) else GOLD_BORDER, copy_rect, 1, border_radius=11)
        draw_text(copy_label, tiny_font, GOLD_LIGHT if (c_hover or selected_msg_idx is not None) else GOLD_ANTIQUE, copy_rect.center)

    if retry_available and not waiting:
        rx = (panel_rect.right - 224) if _chat_copy_btn else (panel_rect.right - 98)
        retry_rect = pygame.Rect(rx, panel_rect.y + 8, 72, 22)
        _chat_retry_btn = retry_rect
        r_hover = retry_rect.collidepoint(get_mouse_pos())
        pygame.draw.rect(screen, GOLD_WARM if r_hover else (58, 42, 16), retry_rect, border_radius=11)
        pygame.draw.rect(screen, GOLD_LIGHT, retry_rect, 1, border_radius=11)
        draw_text("RETRY", tiny_font, TEXT_DARK if r_hover else GOLD_LIGHT, retry_rect.center)

    if chat_copy_timer > 0.0 and chat_copy_feedback:
        anchor_right = (
            _chat_retry_btn.left - 12
            if _chat_retry_btn is not None
            else (_chat_copy_btn.left - 12 if _chat_copy_btn is not None else panel_rect.right - 22)
        )
        fb_img = tiny_font.render(chat_copy_feedback, True, GREEN)
        fb_pos = (max(panel_rect.x + 280, anchor_right - fb_img.get_width()), panel_rect.y + 12)
        screen.blit(fb_img, fb_pos)

    if max_scroll > 0:
        track = pygame.Rect(panel_rect.right - 16, inner.y + 2, 6, inner.height - 4)
        _chat_scroll_track_rect = track
        pygame.draw.rect(screen, PANEL_NAVY_DEEP, track, border_radius=3)
        ratio = inner.height / max(1, total_h)
        thumb_h = max(34, int(track.height * ratio))
        thumb_y = track.y + int((scroll_offset / max(1, max_scroll)) * (track.height - thumb_h))
        thumb_r = pygame.Rect(track.x, thumb_y, track.width, thumb_h)
        _chat_scroll_thumb_rect = thumb_r
        t_hover = thumb_r.inflate(8, 4).collidepoint(get_mouse_pos()) or dragging_chat_scroll
        pygame.draw.rect(screen, GOLD_LIGHT if t_hover else GOLD_WARM, thumb_r, border_radius=3)

        if scroll_offset < max_scroll - 16:
            latest_btn = pygame.Rect(panel_rect.centerx - 76, panel_rect.bottom - 26, 152, 20)
            _chat_scroll_latest_btn = latest_btn
            l_hover = latest_btn.collidepoint(get_mouse_pos())
            pygame.draw.rect(screen, CARD_NAVY_SELECTED if l_hover else PANEL_NAVY_DEEP, latest_btn, border_radius=10)
            pygame.draw.rect(screen, GOLD_LIGHT if l_hover else GOLD_BORDER, latest_btn, 1, border_radius=10)
            draw_text("SCROLL TO LATEST v", tiny_font, GOLD_LIGHT, latest_btn.center)

    return scroll_offset, max_scroll


def draw_interrogation_dialogue():
    global chat_scroll_offset
    _sync_interrogation_completion()
    suspect = suspects[selected_suspect]
    progress = ai_suspects.get_interrogation_progress().get(selected_suspect, {"meaningful_turns": 0, "completed": False})

    draw_gameplay_backdrop()
    draw_gameplay_header(
        "CHAPTER 03",
        f"INTERROGATING {suspect['name'].upper()}",
        suspect["role"],
        title_font_override=interrogation_title_font,
        max_title_w=430,
        compact=True,
    )
    draw_global_top_nav()

    cur_wait_here = bool(chat_waiting and (chat_waiting_suspect is None or chat_waiting_suspect == selected_suspect))
    cur_scroll = chat_scroll_offsets.get(selected_suspect, chat_scroll_offset)
    new_scroll, _ = _draw_chat_bubbles_panel(
        CHAT_PANEL_RECT,
        chat_histories[selected_suspect],
        "suspect",
        suspect["name"],
        suspect_reveal_chars.get(selected_suspect, 10**6),
        cur_wait_here,
        cur_scroll,
        wait_elapsed=chat_wait_elapsed,
        selected_msg_idx=selected_chat_msg_idx,
        retry_available=chat_retry_available.get(selected_suspect, False) and bool(last_chat_question.get(selected_suspect)),
    )
    chat_scroll_offsets[selected_suspect] = new_scroll
    chat_scroll_offset = new_scroll

    turns = progress["meaningful_turns"]
    done = progress["completed"]
    draw_text_left(
        f"MEANINGFUL EXCHANGES: {turns} / {ai_suspects.MEANINGFUL_TURNS_REQUIRED}" + ("  •  COMPLETE" if done else ""),
        tiny_font,
        GREEN if done else GOLD_WARM,
        (CHAT_PANEL_RECT.x + 22, CHAT_PANEL_RECT.y + 13),
    )

    draw_gold_pill(CHAT_BACK_TO_BTN, "< BACK TO SUSPECTS", primary=False)

    _draw_input_bar_text(
        CHAT_INPUT_BAR_RECT,
        chat_input,
        chat_cursor_pos,
        f"Ask {suspect['name']} a question about the case...",
        chat_input_active,
        select_all=chat_select_all,
    )

    draw_gold_pill(CHAT_SEND_BTN, "WAIT..." if chat_waiting else "SEND >", primary=(not chat_waiting), enabled=(not chat_waiting), dark_text_on_primary=True)


def draw_robot_chat():
    global theory_chat_scroll_offset
    draw_gameplay_backdrop()
    draw_gameplay_header(
        "AI ASSISTANT",
        "AI INVESTIGATIVE PARTNER",
        current_case.get("title", ""),
        title_font_override=interrogation_title_font,
        max_title_w=440,
        compact=True,
    )
    draw_global_top_nav()

    if not game_settings["ai_hints_enabled"]:
        _draw_antique_panel(CHAT_PANEL_RECT, alpha=244)
        detective_icons.draw_ai_assistant_icon(screen, (CHAT_PANEL_RECT.centerx, CHAT_PANEL_RECT.y + 130), size=62, active=False, show_status_pill=True)
        draw_text("AI ASSISTANT IS CURRENTLY OFF", heading_font, RED, (CHAT_PANEL_RECT.centerx, CHAT_PANEL_RECT.y + 210))
        draw_text("No AI Assistant requests are sent while turned OFF.", small_font, TEXT_SOFT_WHITE, (CHAT_PANEL_RECT.centerx, CHAT_PANEL_RECT.y + 250))
        draw_text("Click the ON/OFF pill in the top-right corner or enable AI Hints in Settings.", small_font, TEXT_MUTED, (CHAT_PANEL_RECT.centerx, CHAT_PANEL_RECT.y + 278))
    else:
        theory_chat_scroll_offset, _ = _draw_chat_bubbles_panel(
            CHAT_PANEL_RECT,
            theory_chat_history,
            "assistant",
            "AI Assistant",
            assistant_reveal_chars,
            theory_chat_waiting,
            theory_chat_scroll_offset,
            wait_elapsed=theory_wait_elapsed,
            selected_msg_idx=selected_theory_msg_idx,
            retry_available=theory_retry_available and bool(last_theory_question),
        )
        draw_text_left(
            "CLICK A BUBBLE TO SELECT  •  CTRL+C / CTRL+V / CTRL+A",
            tiny_font,
            TEXT_MUTED,
            (CHAT_PANEL_RECT.x + 22, CHAT_PANEL_RECT.y + 13),
        )

    draw_gold_pill(CHAT_BACK_TO_BTN, "< BACK TO CASE", primary=False)

    _draw_input_bar_text(
        CHAT_INPUT_BAR_RECT,
        theory_chat_input,
        theory_cursor_pos,
        "Ask the AI Assistant a question about the case...",
        theory_chat_input_active,
        select_all=theory_select_all,
    )

    draw_gold_pill(
        CHAT_SEND_BTN,
        "WAIT..." if theory_chat_waiting else "SEND >",
        primary=(game_settings["ai_hints_enabled"] and not theory_chat_waiting),
        enabled=(game_settings["ai_hints_enabled"] and not theory_chat_waiting),
        dark_text_on_primary=True,
    )


def draw_accusation():
    draw_gameplay_backdrop()
    draw_gameplay_header("FINAL VOTE", "PART 1 — CHOOSE YOUR SUSPECT", "WHO DO YOU THINK IS RESPONSIBLE?")
    draw_global_top_nav()

    _draw_antique_panel(VOTE_INFO_CARD, alpha=236)
    msg = (
        "YOU HAVE REVIEWED THE EVIDENCE AND SPOKEN TO THE SUSPECTS.\n\n"
        "NOW IT IS TIME TO MAKE YOUR FINAL DECISION.\n\nCHOOSE CAREFULLY."
    )
    iy = VOTE_INFO_CARD.y + 22
    for line in wrap_text(msg, settings_small_font, VOTE_INFO_CARD.width - 28):
        if line:
            draw_text_left(line, settings_small_font, TEXT_SOFT_WHITE, (VOTE_INFO_CARD.x + 14, iy))
            iy += 18
        else:
            iy += 10

    mpos = get_mouse_pos()
    for i, suspect in enumerate(suspects):
        card = VOTE_CARDS[i]
        selected = pending_vote_suspect == i
        hover = card.collidepoint(mpos)
        _draw_antique_panel(card, alpha=240, fill_rgb=CARD_NAVY_SELECTED if selected else (CARD_NAVY_HOVER if hover else CARD_NAVY))

        draw_avatar(suspect, (card.centerx, card.y + 114), (168, 188), border_color=GOLD_LIGHT if selected else GOLD_BORDER)
        draw_text(suspect["name"].upper(), subheading_font, GOLD_LIGHT if selected else WHITE, (card.centerx, card.y + 238))
        draw_text(suspect["role"], tiny_font, GOLD_ANTIQUE, (card.centerx, card.y + 260))

        ring_c = (card.centerx, card.bottom - 36)
        pygame.draw.circle(screen, GOLD_LIGHT if selected else GOLD_BORDER, ring_c, 13, 2)
        if selected:
            pygame.draw.circle(screen, GOLD_LIGHT, ring_c, 7)

    draw_gold_pill(PREV_CHAPTER_BTN, "< PREVIOUS CHAPTER", primary=False)
    draw_gold_pill(VOTE_CONFIRM_BTN, "CONFIRM VOTE", primary=(pending_vote_suspect is not None), enabled=(pending_vote_suspect is not None), dark_text_on_primary=True)


def draw_result():
    draw_gameplay_backdrop()
    draw_gameplay_header("FINAL VOTE", "PART 2 — FINAL RESULT", "THE TRUTH IS REVEALED")
    draw_global_top_nav()

    culprit = suspects[CULPRIT_INDEX]
    accused = suspects[accused_suspect] if accused_suspect is not None else culprit
    is_correct = accused_suspect == CULPRIT_INDEX

    _draw_antique_panel(RESULT_VERDICT_CARD, alpha=244, fill_rgb=GREEN_CARD_BG if is_correct else CRIMSON_CARD_BG)
    if is_correct:
        detective_icons.draw_check_badge_icon(screen, (RESULT_VERDICT_CARD.centerx, RESULT_VERDICT_CARD.y + 52), size=48, color=GREEN)
        draw_text("CASE SOLVED", heading_font, GOLD_LIGHT, (RESULT_VERDICT_CARD.centerx, RESULT_VERDICT_CARD.y + 102))
        verdict_msg = (
            f"Well done, {detective_title()}! You correctly identified the culprit.\n\n"
            f"Your investigation and suspect interviews led to the truth: {culprit['name']} was responsible."
        )
    else:
        detective_icons.draw_icon(screen, "error_badge", (RESULT_VERDICT_CARD.centerx, RESULT_VERDICT_CARD.y + 52), size=48, color=RED, with_medallion=False)
        draw_text("INCORRECT ACCUSATION", subheading_font, RED, (RESULT_VERDICT_CARD.centerx, RESULT_VERDICT_CARD.y + 102))
        verdict_msg = (
            f"Your accusation was wrong.\n\n"
            f"You accused {accused['name']}, but the real culprit was {culprit['name']}."
        )

    pygame.draw.line(screen, GOLD_BORDER_INNER, (RESULT_VERDICT_CARD.x + 24, RESULT_VERDICT_CARD.y + 126), (RESULT_VERDICT_CARD.right - 24, RESULT_VERDICT_CARD.y + 126), 1)
    vy = RESULT_VERDICT_CARD.y + 144
    for line in wrap_text(verdict_msg, small_font, RESULT_VERDICT_CARD.width - 36):
        if line:
            draw_text(line, small_font, TEXT_SOFT_WHITE, (RESULT_VERDICT_CARD.centerx, vy))
            vy += 20
        else:
            vy += 10

    rank, score = calculate_case_rating()
    draw_text(f"{detective_label()}  •  RANK {rank} ({score} PTS)", tiny_font, GOLD_WARM, (RESULT_VERDICT_CARD.centerx, RESULT_VERDICT_CARD.bottom - 26))

    _draw_antique_panel(RESULT_CULPRIT_CARD, alpha=244, fill_rgb=CARD_NAVY)
    draw_avatar(culprit, (RESULT_CULPRIT_CARD.centerx, RESULT_CULPRIT_CARD.y + 138), (178, 214), border_color=GOLD_LIGHT)
    draw_text(culprit["name"].upper(), subheading_font, GOLD_LIGHT, (RESULT_CULPRIT_CARD.centerx, RESULT_CULPRIT_CARD.y + 276))
    badge_r = pygame.Rect(RESULT_CULPRIT_CARD.x + 26, RESULT_CULPRIT_CARD.bottom - 58, RESULT_CULPRIT_CARD.width - 52, 34)
    pygame.draw.rect(screen, GOLD_ANTIQUE, badge_r, border_radius=6)
    draw_text("THE CULPRIT", button_font, TEXT_DARK, badge_r.center)

    _draw_antique_panel(RESULT_SUMMARY_CARD, alpha=244, fill_rgb=CARD_NAVY)
    rx = RESULT_SUMMARY_CARD.x + 22
    rw = RESULT_SUMMARY_CARD.width - 44
    ry = RESULT_SUMMARY_CARD.y + 22
    draw_text_left("WHAT HAPPENED?", tiny_font, GOLD_WARM, (rx, ry))
    ry += 20
    summary = current_case.get("solution_summary", "").strip()
    for line in wrap_text(summary, settings_small_font, rw)[:6]:
        draw_text_left(line, settings_small_font, TEXT_SOFT_WHITE, (rx, ry))
        ry += 18

    ry += 12
    draw_text_left("KEY EVIDENCE", tiny_font, GOLD_WARM, (rx, ry))
    ry += 22

    ev_list = list(current_case.get("key_evidence", []))
    summaries = ai_suspects.get_interrogation_summaries()
    culprit_notes = (summaries.get(CULPRIT_INDEX) or {}).get("contradictions") or []
    if culprit_notes and len(ev_list) < 4:
        ev_list.append(culprit_notes[0])
    if not ev_list:
        ev_list = [f"{c['name']}: {c['description'][0]}" for c in clues[:4]]

    ev_icons = ("fingerprint", "briefcase", "envelope", "gavel")
    for idx, item in enumerate(ev_list[:4]):
        detective_icons.draw_icon(screen, ev_icons[idx % len(ev_icons)], (rx + 10, ry + 8), size=16, color=GOLD_WARM, with_medallion=False)
        for line in wrap_text(item, settings_small_font, rw - 28)[:2]:
            if ry + 16 > RESULT_SUMMARY_CARD.bottom - 14:
                break
            draw_text_left(line, settings_small_font, TEXT_SOFT_WHITE, (rx + 26, ry))
            ry += 16
        ry += 6

    draw_gold_pill(PREV_CHAPTER_BTN, "< PREVIOUS CHAPTER", primary=False)
    draw_gold_pill(RESULT_END_CASE_BTN, "END CASE >", primary=True, dark_text_on_primary=True)


_REASONING_STOPWORDS = frozenset(
    "the and for that this with from into near about around they them their there here "
    "she her hers his him who what when where why how was were are been being have has had "
    "did does not never always every but could would should might may very some any all one two three only just "
    "also then than more most much over under after before during while said says say claimed "
    "claims claim told asked enter entered entering suspect detective case note notes item clue clues evidence seems "
    "likely possibly maybe appears look looks looked inside something went came come lead "
    "like love really feel think want good great nice thing things place "
    "toward stay stayed spent evening night earlier later find found noticed saw spotted walking seen".split()
)

_TOKEN_SYNONYMS = {
    "tracks": "footprint", "track": "footprint", "shoeprints": "footprint", "shoeprint": "footprint",
    "footprints": "footprint", "prints": "footprint", "shoes": "shoe", "shards": "glass", "crystal": "glass",
    "burglary": "breakin", "forced": "breakin", "break": "breakin", "intruder": "breakin",
    "broken": "broken", "shattered": "broken", "undamaged": "intact", "unbroken": "intact", "unlocked": "intact",
    "finances": "financial", "accounts": "financial", "accounting": "financial", "ledgers": "ledger",
    "money": "debt", "debts": "debt", "alibis": "alibi", "statements": "statement", "rooms": "room",
    "papers": "paper", "jewels": "jewelry", "jewellery": "jewelry", "insider": "inside",
    "diversion": "staged", "fake": "staged", "faked": "staged", "planted": "staged", "tampered": "staged",
    "minutes": "minute", "corridor": "hallway", "passage": "hallway", "parlor": "living", "lounge": "living",
    "forged": "forgery", "forge": "forgery", "forging": "forgery",
}

_ROOM_WORDS = (
    "living room", "billiard room", "dining room", "study room", "study", "bedroom",
    "kitchen", "hallway", "corridor", "conservatory", "library", "parlor", "office",
    "gallery", "workshop", "wine cellar", "cellar", "garden", "patio", "balcony",
    "lounge", "foyer", "vestibule", "vault", "garage", "attic", "basement",
    "terrace", "studio", "laboratory", "lab", "upstairs", "downstairs", "outside", "staircase", "stairs",
)


def _clue_name(c):
    return str(c.get("name") or c.get("clue_name") or "").strip()


def _get_active_case_signature():
    c = current_case if isinstance(current_case, dict) else {}
    return f"{c.get('category', '')}::{c.get('title', '')}"


def _sync_journal_saved_notes():
    global journal_saved_notes
    lines = []
    for e in journal_entries:
        txt = " ".join(str(e.get("text", "")).split()).strip()
        if txt:
            lines.append(f"• {txt}")
    journal_saved_notes = "\n".join(lines)
    sig = _get_active_case_signature()
    if sig:
        journal_notes_by_case[sig] = {
            "entries": copy.deepcopy(journal_entries),
            "analysis_result": copy.deepcopy(journal_analysis_result),
            "last_analyzed": journal_last_analyzed,
            "fingerprint": journal_analysis_fingerprint,
        }


def _restore_or_init_case_journal_bucket():
    global journal_entries, journal_analysis_result, journal_last_analyzed
    global journal_next_note_id, journal_analysis_fingerprint
    bucket = journal_notes_by_case.get(_get_active_case_signature())
    if bucket:
        journal_entries = copy.deepcopy(bucket.get("entries", []))
        journal_analysis_result = copy.deepcopy(bucket.get("analysis_result"))
        journal_last_analyzed = str(bucket.get("last_analyzed", ""))
        journal_analysis_fingerprint = str(bucket.get("fingerprint", ""))
        journal_next_note_id = max(journal_next_note_id, max((int(e.get("id", 0)) for e in journal_entries), default=0) + 1)
    else:
        journal_entries, journal_analysis_result, journal_last_analyzed, journal_analysis_fingerprint = [], None, "", ""
    _sync_journal_saved_notes()


def _import_legacy_saved_notes_if_needed():
    global journal_next_note_id
    if not journal_saved_notes or journal_entries:
        return
    stamp = datetime.now().strftime("%I:%M %p")
    for raw in str(journal_saved_notes).splitlines():
        cleaned = re.sub(r"^\[[^\]]+\]\s*", "", raw.strip().lstrip("•").strip()).strip()
        if cleaned:
            journal_entries.append({"id": journal_next_note_id, "timestamp": stamp, "text": cleaned})
            journal_next_note_id += 1


def _sync_active_case_for_journal():
    global journal_case_signature, journal_analysis_result, journal_last_analyzed, journal_analysis_fingerprint, journal_theory_scroll
    sig = _get_active_case_signature()
    if sig != journal_case_signature:
        journal_case_signature = sig
        journal_analysis_result, journal_last_analyzed, journal_analysis_fingerprint = None, "", ""
        journal_theory_scroll = 0
    _import_legacy_saved_notes_if_needed()


def _compute_journal_state_fingerprint():
    summaries = ai_suspects.get_interrogation_summaries()
    payload = {
        "case": _get_active_case_signature(),
        "entries": [(e.get("id"), " ".join(str(e.get("text", "")).split())) for e in journal_entries],
        "discovered": sorted(discovered_clues),
        "examined": sorted(examined_clues),
        "met": sorted(met_suspects),
        "interrogation": [
            (int(sid), int(summaries.get(sid, {}).get("meaningful_turns", 0)),
             len(summaries.get(sid, {}).get("statements", [])),
             len(summaries.get(sid, {}).get("contradictions", [])), len(chat_histories.get(sid, [])))
            for sid in sorted(set(chat_histories.keys()) | set(summaries.keys()))
        ],
        "voted": bool(current_case_voted),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


def _auto_refresh_journal_if_needed():
    if journal_analysis_result is not None and _compute_journal_state_fingerprint() != journal_analysis_fingerprint:
        analyze_journal_notes(silent=True)


def ensure_journal_field():
    global journal_note_field
    if journal_note_field is None:
        journal_note_field = MultilineInput(JOURNAL_INPUT_RECT, settings_small_font, "Write investigation notes here...", max_length=1500)
    return journal_note_field


def _set_journal_status(msg, dur=1.6):
    global journal_status_message, journal_status_timer
    journal_status_message, journal_status_timer = msg, dur


def _after_journal_mutated(msg, dur=1.6):
    _sync_journal_saved_notes()
    if journal_analysis_result is not None:
        analyze_journal_notes(silent=True)
    _set_journal_status(msg, dur)


def add_journal_note(text=None, timestamp=None):
    global journal_next_note_id, journal_editing_note_id, journal_notes_scroll
    _sync_active_case_for_journal()
    field = ensure_journal_field()
    cleaned = " ".join((field.text if text is None else str(text)).strip().split())
    if not cleaned:
        _set_journal_status("Write a note first.")
        return None
    stamp = timestamp or datetime.now().strftime("%I:%M %p")

    if journal_editing_note_id is not None and text is None:
        for entry in journal_entries:
            if entry["id"] == journal_editing_note_id:
                entry.update({"text": cleaned, "timestamp": stamp})
                journal_editing_note_id = None
                field.text, field.cursor = "", 0
                _after_journal_mutated("Note updated!")
                return entry
        journal_editing_note_id = None

    new_entry = {"id": journal_next_note_id, "timestamp": stamp, "text": cleaned}
    journal_next_note_id += 1
    journal_entries.append(new_entry)
    if text is None:
        field.text, field.cursor = "", 0
    _after_journal_mutated("Note saved!")
    journal_notes_scroll = 10**6
    return new_entry


def delete_journal_note(note_id):
    global journal_editing_note_id
    before = len(journal_entries)
    journal_entries[:] = [e for e in journal_entries if e.get("id") != note_id]
    if journal_editing_note_id == note_id:
        journal_editing_note_id = None
        field = ensure_journal_field()
        field.text, field.cursor = "", 0
    if len(journal_entries) != before:
        _after_journal_mutated("Note removed.", 1.4)
        return True
    return False


def start_edit_journal_note(note_id):
    global journal_editing_note_id
    field = ensure_journal_field()
    for entry in journal_entries:
        if entry.get("id") == note_id:
            journal_editing_note_id = note_id
            field.text = entry.get("text", "")
            field.cursor = len(field.text)
            field.active = True
            return True
    return False


def clear_journal_analysis():
    global journal_analysis_result, journal_last_analyzed, journal_editing_note_id, journal_analysis_fingerprint, journal_theory_scroll
    journal_analysis_result, journal_last_analyzed, journal_analysis_fingerprint, journal_editing_note_id = None, "", "", None
    journal_theory_scroll = 0
    field = ensure_journal_field()
    field.text, field.cursor = "", 0
    _sync_journal_saved_notes()
    _set_journal_status("Analysis cleared.")


def _normalize_lemma(token):
    t = re.sub(r"[^a-z0-9]", "", token.lower())
    if not t:
        return ""
    if t in _TOKEN_SYNONYMS:
        return _TOKEN_SYNONYMS[t]
    if len(t) > 5 and t.endswith("ies"):
        t = t[:-3] + "y"
    elif len(t) > 5 and t.endswith("ing"):
        t = t[:-3]
    elif len(t) > 4 and t.endswith("ed"):
        t = t[:-1] if (t.endswith(("ced", "ved", "zed")) or (t.endswith("ged") and not t.endswith(("nged", "gged")))) else t[:-2]
    elif len(t) > 4 and t.endswith("es") and not t.endswith("ss"):
        t = t[:-2]
    elif len(t) > 3 and t.endswith("s") and not t.endswith(("ss", "us")):
        t = t[:-1]
    return _TOKEN_SYNONYMS.get(t, t)


def _tokenize_terms(text, include_bigrams=True):
    unigrams = []
    for tok in re.findall(r"[a-zA-Z0-9']+", str(text or "").lower()):
        clean = tok.replace("'", "")
        if len(clean) <= 2 or clean in _REASONING_STOPWORDS:
            continue
        lemma = _normalize_lemma(clean)
        if lemma and lemma not in _REASONING_STOPWORDS and len(lemma) > 2:
            unigrams.append(lemma)
    if not include_bigrams:
        return unigrams
    return unigrams + [f"{unigrams[i]}_{unigrams[i + 1]}" for i in range(len(unigrams) - 1)]


def _build_tfidf_vectors(docs):
    if not docs:
        return [], {}
    tokenized = [_tokenize_terms(d) for d in docs]
    n_docs = len(docs)
    df = Counter()
    for terms in tokenized:
        df.update(set(terms))
    idf = {t: math.log((1.0 + n_docs) / (1.0 + cnt)) + 1.0 for t, cnt in df.items()}
    vectors = []
    for terms in tokenized:
        if not terms:
            vectors.append({})
            continue
        tf, total = Counter(terms), float(len(terms))
        vec = {t: (cnt / total) * idf.get(t, 1.0) for t, cnt in tf.items()}
        norm = math.sqrt(sum(v * v for v in vec.values()))
        vectors.append({t: v / norm for t, v in vec.items()} if norm > 0.0 else {})
    return vectors, idf


def _cosine_similarity(vec_a, vec_b):
    return ai_suspects._dlg_cosine_similarity(vec_a, vec_b)


def _shared_info_terms(vec_a, vec_b, idf, exclude=()):
    excl = set(exclude)
    terms = [t for t in vec_a.keys() & vec_b.keys() if "_" not in t and not t.isdigit() and t not in excl and idf.get(t, 1.0) >= 1.25 and len(t) >= 4]
    terms.sort(key=lambda t: idf.get(t, 1.0), reverse=True)
    return terms


def _extract_time_entries(text):
    low = str(text or "").lower()
    results = []
    for m in re.finditer(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", low):
        hr, mn, ap = int(m.group(1)), int(m.group(2) or 0), m.group(3)
        if 1 <= hr <= 12 and 0 <= mn < 60:
            results.append(((hr % 12 + (12 if ap == "pm" else 0)) * 60 + mn, f"{hr}:{mn:02d} {ap.upper()}"))
    for m in re.finditer(r"\b(\d{1,2}):(\d{2})\b(?!\s*(?:am|pm))", low):
        hr, mn = int(m.group(1)), int(m.group(2))
        if 0 <= hr <= 23 and 0 <= mn < 60:
            mins = hr * 60 + mn
            if not any(prev_m == mins for prev_m, _ in results):
                results.append((mins, f"{hr % 12 or 12}:{mn:02d} {'AM' if hr < 12 else 'PM'}"))
    if re.search(r"\bmidnight\b", low):
        results.append((0, "midnight"))
    if re.search(r"\bnoon\b", low):
        results.append((720, "noon"))
    return results


def _extract_rooms(text, extra_room=None):
    low = str(text or "").lower()
    candidates = list(_ROOM_WORDS)
    if extra_room:
        er = str(extra_room).replace("_", " ").strip().lower()
        if er and er not in candidates:
            candidates.insert(0, er)
    specific, general = [], []
    for room in candidates:
        if re.search(rf"\b{re.escape(room)}\b", low):
            nr = "hallway" if room in ("corridor", "passage") else room
            if nr in ("upstairs", "downstairs", "outside"):
                if nr not in general:
                    general.append(nr)
            elif nr not in specific and not any(nr in prev and nr != prev for prev in specific):
                specific.append(nr)
    return specific or general


def _has_negated_room_claim(text, room):
    low = str(text or "").lower()
    idx = low.find(room)
    if idx < 0 and room == "hallway":
        for alt in ("corridor", "passage"):
            idx = low.find(alt)
            if idx >= 0:
                break
    if idx < 0:
        return False
    start = max(low.rfind(".", 0, idx), low.rfind(";", 0, idx), low.rfind(",", 0, idx), 0)
    return bool(re.search(r"\b(never|didn't|did not|not|nowhere near|no|nothing|anything|avoided|denied|wasn't|were not|stay away|stayed away|away from)\b", low[start:idx]))


def _extract_suspect_mentions(text, suspect_list):
    low = str(text or "").lower()
    matched = []
    for idx, s in enumerate(suspect_list):
        name = str(s.get("name", "")).strip()
        parts = [p.lower() for p in name.split() if len(p) >= 3]
        if name and (name.lower() in low or any(re.search(rf"\b{re.escape(p)}\b", low) for p in parts)):
            matched.append(idx)
    return matched


def _extract_clue_mentions(text, clue_list, discovered_set):
    low = str(text or "").lower()
    matched = []
    for c in clue_list:
        cname = _clue_name(c)
        if not cname or cname not in discovered_set:
            continue
        cwords = [w for w in cname.lower().split() if len(w) >= 3 and w not in _REASONING_STOPWORDS]
        if cname.lower() in low or (cwords and all(w in low for w in cwords)) or any(re.search(rf"\b{re.escape(w)}\b", low) for w in cwords if len(w) >= 5):
            matched.append(c)
    return matched


def _extract_condition_tags(text):
    low = str(text or "").lower()
    tags = []
    if any(p in low for p in (
        "undamaged", "no pry mark", "no pry marks", "no outside mud", "no forced scratch",
        "unlocked cleanly", "opened cleanly", "knew the latch", "from inside", "not from the window",
        "not inward from a forced", "not from a forced", "staged break-in", "staged burglary",
        "fake a burglary", "fake an outside break-in", "knew marcus's private code", "pin cover shows no forced", "intact",
    )):
        tags.append(("forced_entry", False))
    elif any(p in low for p in ("break-in", "break in", "burglary", "forced entry", "broken into", "from outside", "pried open", "forced window", "stolen while")):
        tags.append(("forced_entry", True))
    if any(p in low for p in ("signed tonight", "fresh ink", "shortly before")):
        tags.append(("recent_forgery", True))
    elif any(p in low for p in ("last month", "months ago", "weeks ago", "old receipt")):
        tags.append(("recent_forgery", False))
    if any(p in low for p in ("no alibi", "no witness", "unverified", "time gap", "alone", "nobody saw", "lacks witness")):
        tags.append(("alibi_witness", False))
    elif any(p in low for p in ("with witnesses", "talking with another guest", "seen with guests")):
        tags.append(("alibi_witness", True))
    return tags


def _collect_suspect_public_claims(suspect_list):
    claims_by_sid = {i: [] for i in range(len(suspect_list))}
    summaries = ai_suspects.get_interrogation_summaries()
    for sid, sdata in enumerate(suspect_list):
        if sid in met_suspects:
            for line in sdata.get("description", []):
                if str(line).strip():
                    claims_by_sid[sid].append(("Profile", str(line).strip()))
        for msg in chat_histories.get(sid, []):
            mtxt = str(msg.get("text", "")).strip()
            if msg.get("role") == "assistant" and mtxt and not _is_error_or_timeout_msg(mtxt):
                claims_by_sid[sid].append(("Interrogation", mtxt))
        for stmt in summaries.get(sid, {}).get("statements", []):
            stxt = str(stmt).strip().split("->", 1)[1].lstrip(" A:").strip() if "->" in str(stmt) else str(stmt).strip()
            if stxt and not any(stxt in prev for _src, prev in claims_by_sid[sid]):
                claims_by_sid[sid].append(("Interrogation", stxt))
    return claims_by_sid


def _strip_analysis_prefix(text):
    clean = re.sub(r"^\[[^\]]+\]\s*", "", str(text or "")).strip()
    for phrase in ("uncorroborated by collected evidence yet", "awaiting physical verification", "recorded lead", "related notes", "general scene focus"):
        clean = re.sub(rf"\b{re.escape(phrase)}\b", " ", clean, flags=re.IGNORECASE)
    return " ".join(re.sub(r"\bclustered\s+\d+\b", " ", clean, flags=re.IGNORECASE).split())


def _is_note_copy(candidate_text, entries):
    cand_body = re.sub(r"^\[[^\]]+\]\s*", "", str(candidate_text or "")).strip().lower()
    cand_uni = set(_tokenize_terms(cand_body, include_bigrams=False))
    cand_bi = set(_tokenize_terms(cand_body, include_bigrams=True)) - cand_uni
    for entry in entries:
        raw = " ".join(str(entry.get("text", "")).split()).strip().lower()
        if not raw:
            continue
        if raw in cand_body or (len(cand_body) >= 18 and cand_body in raw):
            return True
        note_uni = set(_tokenize_terms(raw, include_bigrams=False))
        if cand_uni and note_uni and len(cand_uni & note_uni) / float(len(cand_uni | note_uni)) >= 0.65:
            return True
        note_bi = set(_tokenize_terms(raw, include_bigrams=True)) - note_uni
        if cand_bi and note_bi and len(cand_bi & note_bi) / float(max(1, min(len(cand_bi), len(note_bi)))) >= 0.55:
            return True
    return False


def _is_redundant_with_pool(candidate_text, pool_texts):
    cand_uni = set(_tokenize_terms(_strip_analysis_prefix(candidate_text), include_bigrams=False))
    if not cand_uni:
        return True
    for existing in pool_texts:
        ex_uni = set(_tokenize_terms(_strip_analysis_prefix(existing), include_bigrams=False))
        if ex_uni and len(cand_uni & ex_uni) / float(len(cand_uni | ex_uni)) >= 0.68:
            return True
    return False


def _cluster_journal_notes(entries, vectors):
    n = len(entries)
    if n == 0:
        return []
    parent = list(range(n))

    def _find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    uni_sets = [set(_tokenize_terms(e.get("text", ""), include_bigrams=False)) for e in entries]
    for i in range(n):
        for j in range(i + 1, n):
            shared = uni_sets[i] & uni_sets[j]
            jacc = (len(shared) / float(len(uni_sets[i] | uni_sets[j]))) if (uni_sets[i] and uni_sets[j]) else 0.0
            if _cosine_similarity(vectors[i], vectors[j]) >= 0.28 or jacc >= 0.32 or len(shared) >= 3:
                ra, rb = _find(i), _find(j)
                if ra != rb:
                    parent[rb] = ra

    groups = {}
    for idx in range(n):
        groups.setdefault(_find(idx), []).append(idx)
    return list(groups.values())


def _extract_clue_fact_clause(clue):
    cname = _clue_name(clue) or "Clue"
    if cname in examined_clues and str(clue.get("examine_detail", "")).strip():
        raw = str(clue.get("examine_detail", "")).strip()
    else:
        desc = clue.get("description", [])
        if isinstance(desc, list):
            usable = [str(l).strip() for l in desc if str(l).strip() and not str(l).strip().lower().startswith("compare ")]
            raw = usable[-1] if len(usable) >= 2 else (usable[0] if usable else "")
        else:
            raw = str(desc).strip()
    raw = " ".join(raw.split()).rstrip(".")
    return (raw[:102].rsplit(" ", 1)[0] + "...") if len(raw) > 105 else raw


def _build_important_observations(case_obj, discovered_objs, case_suspects, discovered_set, entries, vectors, idf, clue_doc_offset, used_claims):
    obs, extra_room, represented_clues = [], case_obj.get("room_type", ""), set()

    def _add_obs(kind, text):
        clean = " ".join(str(text).split()).strip()
        if not clean or _is_note_copy(clean, entries) or _is_redundant_with_pool(clean, [it["text"] for it in obs] + used_claims):
            return False
        obs.append({"kind": kind, "text": clean})
        used_claims.append(clean)
        return True

    for cluster_idxs in _cluster_journal_notes(entries, vectors[:len(entries)]):
        merged_text = " ".join(entries[idx]["text"] for idx in cluster_idxs)
        matched_clues = _extract_clue_mentions(merged_text, discovered_objs, discovered_set)
        if not matched_clues and discovered_objs:
            best_c, best_sim = max(
                ((clue, max(_cosine_similarity(vectors[ni], vectors[clue_doc_offset + ci]) for ni in cluster_idxs))
                 for ci, clue in enumerate(discovered_objs)),
                key=lambda item: item[1],
            )
            if best_sim >= 0.24:
                matched_clues = [best_c]

        sids = _extract_suspect_mentions(merged_text, case_suspects)
        rooms = _extract_rooms(merged_text, extra_room=extra_room)
        times = _extract_time_entries(merged_text)

        if matched_clues:
            cobj = matched_clues[0]
            cname = _clue_name(cobj)
            represented_clues.add(cname)
            fact_clause = _extract_clue_fact_clause(cobj)
            note_label = f"aligns with {len(cluster_idxs)} related notes" if len(cluster_idxs) > 1 else "corroborated by your investigation notes"
            _add_obs("magnifier", f"[Evidence Fact] {cname}: {fact_clause} ({note_label})." if fact_clause else f"[Evidence Fact] {cname} is physically linked to {note_label}.")
        else:
            merged_terms = Counter(_tokenize_terms(merged_text, include_bigrams=False))
            top_terms = [t for t, _ in sorted(merged_terms.items(), key=lambda kv: idf.get(kv[0], 1.0) * kv[1], reverse=True) if len(t) >= 4][:3]
            scope = f"Clustered {len(cluster_idxs)} related notes" if len(cluster_idxs) > 1 else "Recorded lead"
            details = []
            if sids:
                details.append(", ".join(case_suspects[s].get("name", "") for s in sids[:2]))
            if rooms:
                details.append(f"room: {', '.join(rooms[:2])}")
            if times:
                details.append(f"time: {times[0][1]}")
            extra_terms = [t for t in top_terms if t not in set(rooms) and not any(t in case_suspects[s].get("name", "").lower() for s in sids)]
            if extra_terms:
                details.append(f"topic: {', '.join(extra_terms[:3])}")
            _add_obs("timeline" if times else "magnifier", f"[Personal Note] {scope} ({'; '.join(details) if details else 'general scene focus'}) — uncorroborated by collected evidence yet.")

    for clue in discovered_objs:
        if len(obs) >= 5:
            break
        cname = _clue_name(clue)
        if cname not in represented_clues:
            fact_clause = _extract_clue_fact_clause(clue)
            if fact_clause:
                _add_obs("magnifier", f"[Evidence Fact] {cname}: {fact_clause}.")
    return obs[:5]


def _build_contradictions(case_obj, discovered_objs, case_suspects, discovered_set, entries, summaries, claims_by_sid, used_claims):
    confirmed, suspicious, contradiction_pairs, contradicting_sids = [], [], set(), set()
    extra_room = case_obj.get("room_type", "")
    loc_kws = ("claim", "claims", "claimed", "says", "said", "stayed", "spent", "was in", "were in", "never entered",
               "never went", "never stepped", "didn't go", "did not go", "never visited", "nowhere near", "remained in",
               "saw him", "saw her", "spotted", "entered", "out at")

    def _add_contra(is_conf, text, pair_nodes=None, sid=None):
        clean = " ".join(str(text).split()).strip()
        if not clean or _is_note_copy(clean, entries) or _is_redundant_with_pool(clean, confirmed + suspicious + used_claims):
            return False
        (confirmed if is_conf else suspicious).append(clean)
        used_claims.append(clean)
        if pair_nodes is not None:
            contradiction_pairs.add(frozenset(pair_nodes))
        if is_conf and sid is not None:
            contradicting_sids.add(sid)
        return True

    assertions_by_sid = {i: [] for i in range(len(case_suspects))}
    for sid, claims in claims_by_sid.items():
        for src_label, ctext in claims:
            if src_label == "Profile" and not any(kw in ctext.lower() for kw in loc_kws):
                continue
            times = _extract_time_entries(ctext)
            whole_ev = bool(re.search(r"\b(whole evening|entire evening|all evening|all night)\b", ctext.lower()))
            for room in _extract_rooms(ctext, extra_room=extra_room):
                assertions_by_sid[sid].append((room, _has_negated_room_claim(ctext, room), times, whole_ev, src_label, ctext))

    for i, entry in enumerate(entries):
        s_ids = _extract_suspect_mentions(entry["text"], case_suspects)
        rooms = _extract_rooms(entry["text"], extra_room=extra_room)
        times = _extract_time_entries(entry["text"])
        whole_ev = bool(re.search(r"\b(whole evening|entire evening|all evening|all night)\b", entry["text"].lower()))
        for sid in s_ids:
            for r in rooms:
                assertions_by_sid[sid].append((r, _has_negated_room_claim(entry["text"], r), times, whole_ev, f"Note #{i + 1}", entry["text"]))

    scene_room = str(case_obj.get("room_type", "")).replace("_", " ").strip().lower()
    seen_sid_room, seen_sid_tl = set(), set()
    for sid, assertions in assertions_by_sid.items():
        sname = case_suspects[sid].get("name", f"Suspect {sid + 1}")
        pos_list, neg_list = [a for a in assertions if not a[1]], [a for a in assertions if a[1]]

        for r_neg, _, _, _, src_neg, raw_neg in neg_list:
            matched_pos = False
            for r_pos, _, t_pos, _, src_pos, raw_pos in pos_list:
                if raw_neg != raw_pos and (r_neg == r_pos or r_neg in r_pos or r_pos in r_neg):
                    if (sid, r_neg) in seen_sid_room:
                        matched_pos = True
                        break
                    tnote = f" around {t_pos[0][1]}" if t_pos else ""
                    if _add_contra(True, f"[Confirmed Contradiction] {sname} denied entering the {r_neg} ({src_neg}) vs. {src_pos} placing them there{tnote}.", (f"suspect:{sid}", f"room:{r_neg}"), sid):
                        seen_sid_room.add((sid, r_neg))
                        matched_pos = True
                        break
            if not matched_pos and (sid, r_neg) not in seen_sid_room and discovered_objs and (r_neg == scene_room or r_neg in scene_room or scene_room in r_neg):
                if sid in met_suspects or summaries.get(sid, {}).get("meaningful_turns", 0) > 0:
                    linked = [str(cl.get("clue", "")).strip() for cl in case_obj.get("clue_suspect_links", [])
                              if str(cl.get("clue", "")).strip() in discovered_set and sid in (cl.get("suspect_indices") or [])]
                    if linked and _add_contra(True, f"[Confirmed Contradiction] {sname} denied entering the {r_neg} ({src_neg}) vs. discovered clue '{linked[0]}' linking them to the scene.", (f"suspect:{sid}", f"clue:{linked[0].lower()}"), sid):
                        seen_sid_room.add((sid, r_neg))

        for i in range(len(pos_list)):
            if sid in seen_sid_tl:
                break
            r1, _, t1, w1, s1, raw1 = pos_list[i]
            for r2, _, t2, w2, s2, raw2 in pos_list[i + 1:]:
                if raw1 == raw2 or r1 == r2 or r1 in r2 or r2 in r1 or (sid, r1) in seen_sid_room or (sid, r2) in seen_sid_room:
                    continue
                if w1 or w2 or any(abs(m1 - m2) <= 15 for m1, _ in t1 for m2, _ in t2):
                    tl = t1[0][1] if t1 else (t2[0][1] if t2 else "the same timeframe")
                    if _add_contra(True, f"[Confirmed Contradiction] {sname}'s timeline conflicts: {s1} places them in {r1} vs. {s2} placing them in {r2} ({tl}).", (f"suspect:{sid}", f"room:{r1}:{r2}"), sid):
                        seen_sid_tl.add(sid)
                        break

    cond_sources = []
    for k, st in _extract_condition_tags(case_obj.get("description", "")):
        if k == "forced_entry" and st:
            cond_sources.append(("case:briefing", "initial case report", k, st))
    for clue in discovered_objs:
        cn = _clue_name(clue)
        desc = " ".join(clue.get("description", [])) if isinstance(clue.get("description"), list) else str(clue.get("description", ""))
        for k, st in _extract_condition_tags(f"{desc} {clue.get('examine_detail', '')}"):
            cond_sources.append((f"clue:{cn.lower()}", f"discovered clue '{cn}'", k, st))
    for i, entry in enumerate(entries):
        for k, st in _extract_condition_tags(entry.get("text", "")):
            cond_sources.append((f"note:{i}", f"Note #{i + 1}", k, st))
    for sid, claims in claims_by_sid.items():
        sname = case_suspects[sid].get("name", f"Suspect {sid + 1}")
        for src_label, ctext in claims:
            for k, st in _extract_condition_tags(ctext):
                cond_sources.append((f"suspect:{sid}", f"{sname}'s {src_label.lower()}", k, st))

    seen_cond = set()
    for i, (id_a, lbl_a, key_a, st_a) in enumerate(cond_sources):
        for id_b, lbl_b, key_b, st_b in cond_sources[i + 1:]:
            if id_a == id_b or key_a != key_b or st_a == st_b or key_a in seen_cond:
                continue
            if key_a == "forced_entry":
                pos_l, neg_l = (lbl_a, lbl_b) if st_a else (lbl_b, lbl_a)
                msg = f"[Confirmed Contradiction] Initial outside break-in sign ({pos_l}) conflicts with {neg_l} showing intact inside access."
            elif key_a == "recent_forgery":
                msg = f"[Confirmed Contradiction] {lbl_a} indicates current-night tampering vs. {lbl_b} claiming an older timeframe."
            else:
                continue
            if _add_contra(True, msg, (id_a, id_b)):
                seen_cond.add(key_a)

    for sid, sinfo in summaries.items():
        if sid < len(case_suspects) and sinfo.get("contradictions"):
            _add_contra(False, f"[Suspicious Behavior] {case_suspects[sid].get('name', f'Suspect {sid + 1}')} gave an evasive or defensive answer during questioning (unverified; check against physical clues).")
    for sid, claims in claims_by_sid.items():
        if ("alibi_witness", False) in _extract_condition_tags(" ".join(t for _, t in claims)):
            _add_contra(False, f"[Suspicious Behavior] {case_suspects[sid].get('name', f'Suspect {sid + 1}')}'s alibi contains an unverified time gap without a witness.")
    for entry in entries:
        s_ids = _extract_suspect_mentions(entry.get("text", ""), case_suspects)
        if s_ids and ("alibi_witness", False) in _extract_condition_tags(entry.get("text", "")):
            _add_contra(False, f"[Suspicious Behavior] {case_suspects[s_ids[0]].get('name', f'Suspect {s_ids[0] + 1}')}'s whereabouts remain uncorroborated during the critical window.")

    return (confirmed + suspicious)[:4], contradiction_pairs, contradicting_sids


def _build_possible_connections(case_obj, discovered_objs, case_suspects, discovered_set, entries, vectors, idf, clue_doc_offset, suspect_doc_offset, contradiction_pairs, used_claims):
    candidates, seen_pairs, connected_suspect_pair, pair_score_best = [], set(), None, -1.0

    def _try_add(node_a, node_b, is_conf, score, text, pair_sids=None):
        nonlocal connected_suspect_pair, pair_score_best
        if not node_a or not node_b or node_a == node_b:
            return False
        pkey = frozenset({node_a, node_b})
        if pkey in seen_pairs or pkey in contradiction_pairs:
            return False
        clean = " ".join(str(text).split()).strip()
        if not clean or _is_note_copy(clean, entries) or _is_redundant_with_pool(clean, [it[2] for it in candidates] + used_claims):
            return False
        seen_pairs.add(pkey)
        candidates.append((1 if is_conf else 0, score, f"{'[Confirmed Relationship]' if is_conf else '[Possible Connection]'} {clean}"))
        if pair_sids is not None and score > pair_score_best:
            pair_score_best, connected_suspect_pair = score, pair_sids
        return True

    for d_link in case_obj.get("deduction_links", []):
        lc = [str(x).strip() for x in (d_link.get("clues") or []) if str(x).strip()]
        exp = str(d_link.get("explanation", "")).strip()
        if len(lc) >= 2 and all(cn in discovered_set for cn in lc) and exp:
            _try_add(f"clue:{lc[0].lower()}", f"clue:{lc[1].lower()}", True, 0.98, f"{lc[0]} <-> {lc[1]}: {exp}")

    for c_link in case_obj.get("clue_suspect_links", []):
        cn = str(c_link.get("clue", "")).strip()
        s_idx = [i for i in (c_link.get("suspect_indices") or []) if 0 <= i < len(case_suspects) and (i in met_suspects or bool(chat_histories.get(i)))]
        exp = str(c_link.get("explanation", "")).strip()
        if cn in discovered_set and s_idx and exp:
            s_names = [case_suspects[i].get("name", f"Suspect {i + 1}") for i in s_idx]
            ps = (s_idx[0], s_idx[1]) if len(s_idx) >= 2 else None
            _try_add(f"clue:{cn.lower()}", f"suspect:{s_idx[0]}", True, 0.92, f"{cn} <-> {' & '.join(s_names)}: {exp}", ps)
            if len(s_idx) >= 2:
                _try_add(f"suspect:{s_idx[0]}", f"suspect:{s_idx[1]}", True, 0.89, f"{s_names[0]} <-> {s_names[1]}: both share verified access context around '{cn}'.", ps)

    for i, ca in enumerate(discovered_objs):
        na, va = _clue_name(ca), vectors[clue_doc_offset + i]
        for j in range(i + 1, len(discovered_objs)):
            nb, vb = _clue_name(discovered_objs[j]), vectors[clue_doc_offset + j]
            sim, shared = _cosine_similarity(va, vb), _shared_info_terms(va, vb, idf)
            if sim >= 0.22 and len(shared) >= 2:
                _try_add(f"clue:{na.lower()}", f"clue:{nb.lower()}", sim >= 0.36, sim, f"{na} <-> {nb}: linked through shared concepts ({', '.join(shared[:3])}).")

    suspect_names = {val for s in case_suspects for p in str(s.get("name", "")).split() for val in (_normalize_lemma(p), re.sub(r"[^a-z0-9]", "", p.lower())) if val}
    for cluster_idxs in _cluster_journal_notes(entries, vectors[:len(entries)]):
        ntext = " ".join(entries[i].get("text", "") for i in cluster_idxs)
        note_lbl = f"Note #{cluster_idxs[0] + 1}" if len(cluster_idxs) == 1 else "Notes " + ", ".join(f"#{i + 1}" for i in cluster_idxs[:3])
        note_node = f"note_cluster:{'_'.join(str(i) for i in cluster_idxs)}"
        merged_vec = {}
        for idx in cluster_idxs:
            for tk, wv in vectors[idx].items():
                merged_vec[tk] = merged_vec.get(tk, 0.0) + wv
        mv_norm = math.sqrt(sum(v * v for v in merged_vec.values()))
        if mv_norm > 0.0:
            merged_vec = {tk: v / mv_norm for tk, v in merged_vec.items()}

        nsids = [s for s in _extract_suspect_mentions(ntext, case_suspects) if s in met_suspects or bool(chat_histories.get(s))]
        nclues = {_clue_name(c) for c in _extract_clue_mentions(ntext, discovered_objs, discovered_set)}

        for c_idx, cobj in enumerate(discovered_objs):
            cname = _clue_name(cobj)
            if any(frozenset({f"note:{idx}", f"clue:{cname.lower()}"}) in contradiction_pairs for idx in cluster_idxs):
                continue
            cvec = vectors[clue_doc_offset + c_idx]
            sim = max([_cosine_similarity(merged_vec, cvec)] + [_cosine_similarity(vectors[idx], cvec) for idx in cluster_idxs])
            shared = _shared_info_terms(merged_vec, cvec, idf, suspect_names)
            explicit = cname in nclues
            if explicit or (sim >= 0.24 and len(shared) >= 2):
                reason = ", ".join(shared[:3]) if shared else "direct evidence reference"
                _try_add(note_node, f"clue:{cname.lower()}", explicit and bool(shared), max(sim, 0.50 if explicit else sim), f"{note_lbl} <-> {cname}: connected by {reason}.")

        for sid in nsids:
            if any(frozenset({f"note:{idx}", f"suspect:{sid}"}) in contradiction_pairs for idx in cluster_idxs):
                continue
            svec = vectors[suspect_doc_offset + sid]
            sim = max([_cosine_similarity(merged_vec, svec)] + [_cosine_similarity(vectors[idx], svec) for idx in cluster_idxs])
            shared = _shared_info_terms(merged_vec, svec, idf, suspect_names)
            if shared:
                sname = case_suspects[sid].get("name", f"Suspect {sid + 1}")
                _try_add(note_node, f"suspect:{sid}", False, max(sim, 0.42), f"{note_lbl} <-> {sname}: linked via shared mention of {', '.join(shared[:3])}.")

        if len(nsids) >= 2:
            ia, ib = nsids[0], nsids[1]
            _try_add(f"suspect:{ia}", f"suspect:{ib}", False, 0.48, f"{case_suspects[ia].get('name', '')} <-> {case_suspects[ib].get('name', '')}: referenced together in {note_lbl} regarding the same timeframe or event.", (ia, ib))

    candidates.sort(key=lambda it: (it[0], it[1]), reverse=True)
    final_links = [txt for _, _, txt in candidates[:5]]
    used_claims.extend(final_links)
    return final_links, connected_suspect_pair


def _build_suggested_next_steps(case_obj, case_clues, case_suspects, discovered_set, entries, summaries, contradicting_sids, used_claims):
    scored = []
    disc_objs = [c for c in case_clues if _clue_name(c) in discovered_set]

    def _add_step(score, txt):
        clean = " ".join(str(txt).split()).strip()
        if clean and not _is_note_copy(clean, entries) and not _is_redundant_with_pool(clean, [s[1] for s in scored] + used_claims):
            scored.append((score, clean))

    for i, entry in enumerate(entries):
        txt = entry.get("text", "")
        if "?" in txt or any(re.search(rf"\b{kw}\b", txt.lower()) for kw in ("why", "how", "whether", "verify", "check")):
            s_ids = _extract_suspect_mentions(txt, case_suspects)
            c_objs = _extract_clue_mentions(txt, disc_objs, discovered_set)
            if s_ids:
                _add_step(95, f"Resolve your open question on {case_suspects[s_ids[0]].get('name', 'the suspect')} (Note #{i + 1}) during Chapter 03 questioning.")
            elif c_objs:
                _add_step(93, f"Follow up on your Note #{i + 1} question regarding '{_clue_name(c_objs[0])}' against suspect statements.")
            else:
                _add_step(86, f"Gather supporting evidence or statements to answer the open question in Note #{i + 1}.")

    for sid in sorted(contradicting_sids):
        if 0 <= sid < len(case_suspects):
            turns = summaries.get(sid, {}).get("meaningful_turns", 0)
            _add_step(94 if turns < ai_suspects.MEANINGFUL_TURNS_REQUIRED else 87, f"Confront {case_suspects[sid].get('name', f'Suspect {sid + 1}')} in Chapter 03 with physical evidence to resolve the timeline/location conflict.")

    unexamined = [_clue_name(c) for c in disc_objs if _clue_name(c) not in examined_clues]
    if unexamined:
        _add_step(89, f"Select '{unexamined[0]}' and click EXAMINE in the crime scene to reveal hidden physical details.")

    unmet = [s.get("name", f"Suspect {i + 1}") for i, s in enumerate(case_suspects) if i not in met_suspects]
    if unmet:
        _add_step(82, f"Open Chapter 02 profile for {unmet[0]} to learn their role, motive, and background.")

    note_sids = {sid for e in entries for sid in _extract_suspect_mentions(e.get("text", ""), case_suspects)}
    need_q = sorted(
        [(85 + (4 if i in note_sids else 0), i, s.get("name", f"Suspect {i + 1}"))
         for i, s in enumerate(case_suspects) if summaries.get(i, {}).get("meaningful_turns", 0) < ai_suspects.MEANINGFUL_TURNS_REQUIRED],
        reverse=True,
    )
    if need_q:
        prio, _, tname = need_q[0]
        if discovered_set:
            _add_step(prio, f"Interrogate {tname} in Chapter 03 specifically about '{sorted(discovered_set)[0]}' and their exact whereabouts.")
        else:
            _add_step(prio - 3, f"Question {tname} in Chapter 03 to establish their initial alibi.")

    undisc = sum(1 for c in case_clues if _clue_name(c) not in discovered_set)
    if undisc > 0:
        _add_step(80, f"Search the crime scene carefully in Chapter 01 to recover {undisc} remaining physical clue(s).")
    elif not need_q and not current_case_voted:
        _add_step(96, "All clues and interrogations are complete—review your findings and submit your Final Vote in Chapter 04.")

    scored.sort(key=lambda it: it[0], reverse=True)
    res = [txt for _, txt in scored[:4]]
    used_claims.extend(res)
    return res


def _build_investigation_theory(
    case_obj,
    case_clues,
    discovered_objs,
    case_suspects,
    discovered_set,
    entries,
    summaries,
    observations,
    connections,
    contradictions,
    contra_sids,
    vectors,
    clue_offset,
    suspect_offset,
):
    any_interrogated = any(summaries.get(sid, {}).get("meaningful_turns", 0) > 0 for sid in summaries)
    if not entries and not discovered_objs and not met_suspects and not any_interrogated:
        return (
            "Insufficient evidence yet. Search Chapter 01 for physical clues, meet suspects in Chapter 02, "
            "or jot down your first observation notes on the parchment paper to build a working theory."
        )

    note_sids = set()
    note_clues = set()
    note_rooms = set()
    for entry in entries:
        ntxt = entry.get("text", "")
        note_sids.update(_extract_suspect_mentions(ntxt, case_suspects))
        note_clues.update(_clue_name(c) for c in _extract_clue_mentions(ntxt, discovered_objs, discovered_set))
        note_rooms.update(_extract_rooms(ntxt, extra_room=case_obj.get("room_type", "")))

    note_related_to_case = bool(note_sids or note_clues or note_rooms or contradictions or connections)
    if entries and not note_related_to_case:
        case_terms = set(_tokenize_terms(f"{case_obj.get('title', '')} {case_obj.get('description', '')} {case_obj.get('victim', '')}", include_bigrams=False))
        for ni in range(len(entries)):
            note_terms = set(_tokenize_terms(entries[ni].get("text", ""), include_bigrams=False))
            if len(note_terms & case_terms) >= 2:
                note_related_to_case = True
                break
        if not note_related_to_case and any(_cosine_similarity(vectors[ni], vectors[clue_offset + ci]) >= 0.18 for ni in range(len(entries)) for ci in range(len(discovered_objs))):
            note_related_to_case = True
        if not note_related_to_case and any(_cosine_similarity(vectors[ni], vectors[suspect_offset + si]) >= 0.18 for ni in range(len(entries)) for si in range(len(case_suspects))):
            note_related_to_case = True

    if entries and not note_related_to_case and not discovered_objs and not any_interrogated and not met_suspects:
        return (
            "Your current notes do not mention any known suspects, discovered clues, or scene rooms yet, so a case theory "
            "cannot be grounded. Inspect the crime scene or reference specific people, times, and evidence in your notes."
        )

    suspect_scores = {i: 0.0 for i in range(len(case_suspects))}
    suspect_reasons = {i: [] for i in range(len(case_suspects))}

    for sid in contra_sids:
        if 0 <= sid < len(case_suspects):
            suspect_scores[sid] += 3.0
            suspect_reasons[sid].append("a timeline or location contradiction")

    for c_link in case_obj.get("clue_suspect_links", []):
        cn = str(c_link.get("clue", "")).strip()
        if cn not in discovered_set:
            continue
        for sid in (c_link.get("suspect_indices") or []):
            if 0 <= sid < len(case_suspects) and (sid in met_suspects or bool(chat_histories.get(sid)) or sid in note_sids):
                suspect_scores[sid] += 2.0
                if f"linked evidence '{cn}'" not in suspect_reasons[sid]:
                    suspect_reasons[sid].append(f"linked evidence '{cn}'")

    for idx, entry in enumerate(entries):
        ntxt = entry.get("text", "")
        s_hits = _extract_suspect_mentions(ntxt, case_suspects)
        c_hits = _extract_clue_mentions(ntxt, discovered_objs, discovered_set)
        for sid in s_hits:
            suspect_scores[sid] += 1.0 + (1.2 if c_hits else 0.0)
            note_ref = f"Note #{idx + 1}" + (f" & '{_clue_name(c_hits[0])}'" if c_hits else "")
            if note_ref not in suspect_reasons[sid]:
                suspect_reasons[sid].append(note_ref)
            svec = vectors[suspect_offset + sid]
            if _cosine_similarity(vectors[idx], svec) >= 0.20:
                suspect_scores[sid] += 0.6

    for sid, sinfo in summaries.items():
        if 0 <= sid < len(case_suspects) and sinfo.get("contradictions"):
            suspect_scores[sid] += 1.0
            if "defensive interrogation statements" not in suspect_reasons[sid]:
                suspect_reasons[sid].append("defensive interrogation statements")

    parts = []
    scene_room = str(case_obj.get("room_label") or case_obj.get("room_type", "the crime scene")).replace("_", " ").lower()
    if discovered_objs:
        clue_names = ", ".join(f"'{_clue_name(c)}'" for c in discovered_objs[:3])
        if any("intact inside access" in c.lower() for c in contradictions):
            parts.append(f"Physical findings ({clue_names}) suggest inside access within the {scene_room} rather than an outside break-in.")
        elif len(discovered_objs) >= 2 and connections:
            parts.append(f"Discovered clues ({clue_names}) and correlated notes point toward connected activity inside the {scene_room}.")
        else:
            parts.append(f"Early physical evidence so far includes {clue_names} from the {scene_room}.")
    elif entries:
        if not note_related_to_case:
            parts.append("Your saved notes appear off-topic from the case facts and still lack physical evidence.")
        else:
            parts.append(f"Your notes currently focus on leads around the {scene_room}, though no physical clues are confirmed yet.")

    ranked = sorted(
        [(sc, sid) for sid, sc in suspect_scores.items() if sc > 0.0],
        reverse=True,
    )
    if ranked:
        top_sc, top_sid = ranked[0]
        top_name = case_suspects[top_sid].get("name", f"Suspect {top_sid + 1}")
        reasons = ", ".join(suspect_reasons[top_sid][:2]) or "current note references"
        second_sc = ranked[1][0] if len(ranked) >= 2 else 0.0
        if top_sc >= 3.0 and top_sc >= second_sc + 1.0:
            parts.append(
                f"Current evidence draws primary attention to {top_name} ({reasons}), as a working hypothesis rather than proof."
            )
        elif len(ranked) >= 2 and abs(top_sc - second_sc) < 1.0:
            alt_name = case_suspects[ranked[1][1]].get("name", f"Suspect {ranked[1][1] + 1}")
            parts.append(
                f"Both {top_name} ({reasons}) and {alt_name} remain plausible suspects under active leads."
            )
        else:
            parts.append(
                f"So far, only a tentative lead links {top_name} ({reasons}); corroborating proof is still needed."
            )
    else:
        parts.append("No suspect yet stands out with strong corroborated links from notes, clues, or interrogations.")

    unfound_cnt = max(0, len(case_clues) - len(discovered_objs))
    unexamined_cnt = sum(1 for c in discovered_objs if _clue_name(c) not in examined_clues)
    unquestioned_cnt = sum(
        1 for sid in range(len(case_suspects))
        if summaries.get(sid, {}).get("meaningful_turns", 0) < ai_suspects.MEANINGFUL_TURNS_REQUIRED
    )
    gaps = []
    if unfound_cnt > 0:
        gaps.append(f"{unfound_cnt} clue(s) unrecovered")
    if unexamined_cnt > 0:
        gaps.append(f"{unexamined_cnt} found clue(s) unexamined")
    if unquestioned_cnt > 0:
        gaps.append(f"{unquestioned_cnt} suspect(s) not fully questioned")
    if gaps:
        parts.append(f"Confidence remains partial while {', '.join(gaps)}.")
    elif ranked and not contradictions:
        parts.append("Test your strongest suspect lead directly against alibi timelines before casting your Final Vote.")

    return " ".join(parts)


def _format_theory_line_item(raw_text):
    txt = " ".join(str(raw_text or "").split()).strip()
    replacements = (
        ("[Evidence Fact] ", "Confirmed Clue — "),
        ("[Personal Note] ", "Unverified Note Lead — "),
        ("[Confirmed Relationship] ", "Confirmed Link — "),
        ("[Possible Connection] ", "Possible Connection — "),
        ("[Confirmed Contradiction] ", "Contradiction — "),
        ("[Suspicious Behavior] ", "Unverified Gap — "),
    )
    for prefix, label in replacements:
        if txt.startswith(prefix):
            return label + txt[len(prefix):]
    return txt


def _build_investigation_theory_sections(hypothesis_text, observations, connections, contradictions, next_steps):
    sections = []
    hyp = " ".join(str(hypothesis_text or "").split()).strip()
    if hyp:
        sections.append({"heading": "WORKING HYPOTHESIS", "paragraphs": [hyp]})

    obs_lines = [_format_theory_line_item(it.get("text", "")) for it in (observations or []) if str(it.get("text", "")).strip()]
    if obs_lines:
        sections.append({"heading": "CONFIRMED FACTS & NOTEBOOK LEADS", "paragraphs": obs_lines})

    conn_lines = [_format_theory_line_item(c) for c in (connections or []) if str(c).strip()]
    if conn_lines:
        sections.append({"heading": "EVIDENCE & STATEMENT CONNECTIONS", "paragraphs": conn_lines})

    contra_lines = [_format_theory_line_item(c) for c in (contradictions or []) if str(c).strip()]
    if contra_lines:
        sections.append({"heading": "CONTRADICTIONS & CONFLICTS", "paragraphs": contra_lines})

    cleaned_steps = [str(s).strip().rstrip(".") for s in (next_steps or []) if str(s).strip()]
    if cleaned_steps:
        sections.append({"heading": "INVESTIGATIVE DIRECTION", "paragraphs": [f"{step}." for step in cleaned_steps[:3]]})

    return sections


def analyze_journal_notes(silent=False, force=False):
    global journal_analysis_result, journal_last_analyzed, journal_analysis_fingerprint
    _sync_active_case_for_journal()
    cur_fp = _compute_journal_state_fingerprint()
    if not force and journal_analysis_result is not None and journal_analysis_fingerprint == cur_fp:
        if not silent:
            _set_journal_status("Already up to date.")
        return journal_analysis_result

    case_obj = current_case if isinstance(current_case, dict) else {}
    case_clues = list(clues) if clues else list(case_obj.get("clues", []))
    case_suspects = list(suspects) if suspects else list(case_obj.get("suspects", []))
    discovered_set = set(discovered_clues)
    discovered_objs = [c for c in case_clues if _clue_name(c) in discovered_set]
    entries = list(journal_entries)
    summaries = ai_suspects.get_interrogation_summaries()
    any_interrogated = any(summaries.get(sid, {}).get("meaningful_turns", 0) > 0 for sid in summaries)

    if not entries and not discovered_objs and not met_suspects and not any_interrogated:
        empty_msg = "Insufficient evidence yet. Explore the crime scene, examine clues, question suspects, or write initial notes on the parchment paper to generate a working theory."
        journal_last_analyzed = datetime.now().strftime("%b %d, %I:%M %p").upper()
        journal_analysis_fingerprint = cur_fp
        journal_analysis_result = {
            "case_signature": _get_active_case_signature(),
            "theory": empty_msg,
            "theory_sections": [{"heading": "WORKING HYPOTHESIS", "paragraphs": [empty_msg]}],
            "observations": [], "connections": [], "connected_suspect_pair": None, "contradictions": [],
            "next_steps": ["Search the crime scene in Chapter 01 or record initial notes to begin analysis."],
            "insufficient_info": True,
        }
        _sync_journal_saved_notes()
        if not silent:
            _set_journal_status("Need notes or clues.")
        return journal_analysis_result

    corpus_docs = [e["text"] for e in entries]
    clue_offset = len(corpus_docs)
    for c in discovered_objs:
        desc = " ".join(c.get("description", [])) if isinstance(c.get("description"), list) else str(c.get("description", ""))
        exam = c.get("examine_detail", "") if _clue_name(c) in examined_clues else ""
        corpus_docs.append(f"{c.get('name', '')} {desc} {exam}")

    suspect_offset = len(corpus_docs)
    claims_by_sid = _collect_suspect_public_claims(case_suspects)
    for sid, sdata in enumerate(case_suspects):
        claim_txt = " ".join(t for _, t in claims_by_sid.get(sid, []))
        role_txt = f"{sdata.get('role', '')} {sdata.get('relationship', '')}" if sid in met_suspects else ""
        corpus_docs.append(f"{sdata.get('name', '')} {role_txt} {claim_txt}")

    vectors, idf = _build_tfidf_vectors(corpus_docs)
    used_claims = []
    contradictions, contra_pairs, contra_sids = _build_contradictions(case_obj, discovered_objs, case_suspects, discovered_set, entries, summaries, claims_by_sid, used_claims)
    connections, conn_pair = _build_possible_connections(case_obj, discovered_objs, case_suspects, discovered_set, entries, vectors, idf, clue_offset, suspect_offset, contra_pairs, used_claims)
    observations = _build_important_observations(case_obj, discovered_objs, case_suspects, discovered_set, entries, vectors, idf, clue_offset, used_claims)
    theory = _build_investigation_theory(
        case_obj, case_clues, discovered_objs, case_suspects, discovered_set,
        entries, summaries, observations, connections, contradictions, contra_sids,
        vectors, clue_offset, suspect_offset,
    )
    next_steps = _build_suggested_next_steps(case_obj, case_clues, case_suspects, discovered_set, entries, summaries, contra_sids, used_claims)
    theory_sections = _build_investigation_theory_sections(theory, observations[:5], connections[:5], contradictions[:4], next_steps[:3])

    journal_last_analyzed = datetime.now().strftime("%b %d, %I:%M %p").upper()
    journal_analysis_fingerprint = cur_fp
    journal_analysis_result = {
        "case_signature": _get_active_case_signature(),
        "theory": theory,
        "theory_sections": theory_sections,
        "observations": observations[:5], "connections": connections[:5],
        "connected_suspect_pair": conn_pair, "contradictions": contradictions[:4],
        "next_steps": next_steps[:4], "insufficient_info": False,
    }
    _sync_journal_saved_notes()
    if not silent:
        _set_journal_status("Analysis updated!")
    return journal_analysis_result


def _draw_panel_finial(rect):
    cx, top_y = rect.centerx, rect.top
    pygame.draw.polygon(screen, GOLD_WARM, [(cx, top_y - 5), (cx + 5, top_y), (cx, top_y + 5), (cx - 5, top_y)])
    pygame.draw.arc(screen, GOLD_BORDER, (cx - 26, top_y - 6, 20, 12), 0, math.pi, 1)
    pygame.draw.arc(screen, GOLD_BORDER, (cx + 6, top_y - 6, 20, 12), 0, math.pi, 1)


def _draw_journal_header():
    mpos = get_mouse_pos()
    ai_on = bool(game_settings["ai_hints_enabled"])
    for btn, center, draw_fn, label, force_lit in (
        (JNAV_BACK_BTN, JNAV_BACK_CENTER, detective_icons.draw_back_icon, "BACK", False),
        (JNAV_HOME_BTN, JNAV_HOME_CENTER, detective_icons.draw_home_icon, "HOME", False),
        (JNAV_JOURNAL_BTN, JNAV_JOURNAL_CENTER, detective_icons.draw_case_journal_icon, "CASE JOURNAL", True),
        (JNAV_SETTINGS_BTN, JNAV_SETTINGS_CENTER, detective_icons.draw_settings_icon, "SETTINGS", False),
    ):
        hov = btn.collidepoint(mpos)
        draw_fn(screen, center, size=NAV_ICON_SIZE, hover=(hov or force_lit))
        draw_text(label, icon_label_font, GOLD_LIGHT if (hov or force_lit) else TEXT_MUTED, (center[0], center[1] + 24))

    pill_hov = JNAV_AI_PILL_RECT.collidepoint(mpos)
    ai_hov = JNAV_AI_BTN.collidepoint(mpos) and not pill_hov
    detective_icons.draw_ai_assistant_icon(screen, JNAV_AI_CENTER, size=NAV_ICON_SIZE, hover=(ai_hov or pill_hov), active=ai_on, show_status_pill=True)
    draw_text("AI ASSISTANT", icon_label_font, GOLD_LIGHT if (ai_hov or ai_on) else TEXT_MUTED, (JNAV_AI_CENTER[0], JNAV_AI_CENTER[1] + 24))

    title_surf, shadow_surf = _build_gold_title_surfaces("CASE JOURNAL & INVESTIGATION THEORY", heading_font)
    if title_surf.get_width() > 540:
        sc = 540 / title_surf.get_width()
        sz = (max(1, int(title_surf.get_width() * sc)), max(1, int(title_surf.get_height() * sc)))
        title_surf, shadow_surf = pygame.transform.smoothscale(title_surf, sz), pygame.transform.smoothscale(shadow_surf, sz)
    tr = title_surf.get_rect(center=(520, 34))
    screen.blit(shadow_surf, (tr.x + 2, tr.y + 2))
    screen.blit(title_surf, tr.topleft)
    pygame.draw.line(screen, GOLD_BORDER_INNER, (16, 74), (WIDTH - 16, 74), 1)


def _draw_parchment_journal_box(field, mpos):
    global journal_notes_scroll, journal_notes_max_scroll, journal_note_hitboxes
    journal_note_hitboxes = []

    screen.blit(
        _make_vertical_gradient(JOURNAL_PARCHMENT_RECT.width, JOURNAL_PARCHMENT_RECT.height, PARCHMENT_TOP, PARCHMENT_BOT),
        JOURNAL_PARCHMENT_RECT.topleft,
    )
    pygame.draw.rect(
        screen,
        GOLD_LIGHT if field.active else GOLD_BORDER,
        JOURNAL_PARCHMENT_RECT,
        2 if field.active else 1,
        border_radius=5,
    )

    lh = field._line_height()
    ly = JOURNAL_INPUT_RECT.y + lh + 2
    while ly < JOURNAL_PARCHMENT_RECT.bottom - 8:
        pygame.draw.line(screen, (194, 170, 126), (JOURNAL_PARCHMENT_RECT.x + 10, ly), (JOURNAL_PARCHMENT_RECT.right - 10, ly), 1)
        ly += lh

    margin_x = JOURNAL_PARCHMENT_RECT.x + 12
    pygame.draw.line(screen, (186, 134, 108), (margin_x, JOURNAL_PARCHMENT_RECT.y + 8), (margin_x, JOURNAL_PARCHMENT_RECT.bottom - 8), 1)

    inner = JOURNAL_INPUT_RECT.inflate(-10, -6)
    screen.set_clip(inner)
    if not field.text and not field.active:
        draw_text_left(field.placeholder, settings_small_font, INK_MID, (inner.x + 6, inner.y + 2))
    else:
        wrapped = field._wrap()
        vis = wrapped[-max(1, inner.height // lh):]
        for i, line in enumerate(vis):
            draw_text_left(line, field.font, INK_DARK, (inner.x + 6, inner.y + 2 + i * lh))
        if field.active and (pygame.time.get_ticks() // 500) % 2 == 0:
            cx = min(inner.right - 3, inner.x + 6 + field.font.size(vis[-1] if vis else "")[0])
            cy = inner.y + 2 + max(0, len(vis) - 1) * lh
            pygame.draw.line(screen, INK_DARK, (cx, cy), (cx, cy + field.font.get_height()), 2)
    screen.set_clip(None)

    if journal_editing_note_id is not None:
        draw_gold_pill(JOURNAL_CANCEL_EDIT_BTN, "CANCEL", primary=False)
        draw_gold_pill(JOURNAL_ADD_BTN, "SAVE EDIT", primary=True, dark_text_on_primary=True)
    else:
        draw_gold_pill(JOURNAL_ADD_BTN, "SAVE NOTE", primary=True, dark_text_on_primary=True)

    pygame.draw.line(screen, (152, 124, 82), (JOURNAL_PARCHMENT_RECT.x + 16, 306), (JOURNAL_PARCHMENT_RECT.right - 16, 306), 1)
    draw_text_left("SAVED ENTRIES", icon_label_font, INK_MID, (JOURNAL_PARCHMENT_RECT.x + 18, 311))

    entry_w = JOURNAL_NOTES_LIST_RECT.width - 6
    specs, total_h = [], 4
    for entry in journal_entries:
        wrapped = wrap_text(entry.get("text", ""), settings_small_font, entry_w - 18) or [""]
        eh = max(42, 22 + len(wrapped) * 16 + 10)
        specs.append((entry, wrapped, eh))
        total_h += eh + 4
    if not specs:
        total_h = 64

    journal_notes_max_scroll = max(0, total_h - JOURNAL_NOTES_LIST_RECT.height)
    journal_notes_scroll = max(0, min(journal_notes_scroll, journal_notes_max_scroll))

    screen.set_clip(JOURNAL_NOTES_LIST_RECT)
    if not specs:
        ey = JOURNAL_NOTES_LIST_RECT.y + 10
        for line in wrap_text("No entries recorded yet. Write a note above and click SAVE NOTE to keep it on this page.", settings_small_font, entry_w - 16)[:3]:
            draw_text_left(line, settings_small_font, INK_MID, (JOURNAL_NOTES_LIST_RECT.x + 8, ey))
            ey += 17
    else:
        ey = JOURNAL_NOTES_LIST_RECT.y + 4 - journal_notes_scroll
        for idx, (entry, wrapped, eh) in enumerate(specs, 1):
            er = pygame.Rect(JOURNAL_NOTES_LIST_RECT.x + 4, ey, entry_w, eh)
            if er.bottom >= JOURNAL_NOTES_LIST_RECT.top and er.top <= JOURNAL_NOTES_LIST_RECT.bottom:
                editing = (journal_editing_note_id == entry["id"])
                if editing:
                    hi = pygame.Surface((er.width, er.height), pygame.SRCALPHA)
                    hi.fill((184, 140, 62, 52))
                    screen.blit(hi, er.topleft)
                stamp = entry.get("timestamp", "")
                hdr = f"#{idx}  •  {stamp}" if stamp else f"#{idx}"
                draw_text_left(_ellipsize_to_width(hdr, tiny_font, entry_w - 82), tiny_font, INK_MID, (er.x + 6, er.y + 4))

                edit_r = pygame.Rect(er.right - 56, er.y + 3, 32, 16)
                del_r = pygame.Rect(er.right - 20, er.y + 3, 16, 16)
                for br, lbl, col_hov in ((edit_r, "EDIT", INK_DARK), (del_r, "X", (150, 36, 36))):
                    bh = br.collidepoint(mpos)
                    pygame.draw.rect(screen, (214, 194, 152) if bh else (228, 211, 174), br, border_radius=3)
                    pygame.draw.rect(screen, col_hov if bh else (152, 124, 82), br, 1, border_radius=3)
                    draw_text(lbl, icon_label_font, col_hov if bh else INK_MID, br.center)
                journal_note_hitboxes.append((entry["id"], edit_r, del_r))

                ty = er.y + 21
                for line in wrapped:
                    draw_text_left(line, settings_small_font, INK_DARK, (er.x + 6, ty))
                    ty += 16
                pygame.draw.line(screen, (172, 144, 98), (er.x + 6, er.bottom - 3), (er.right - 6, er.bottom - 3), 1)
            ey += eh + 4
    screen.set_clip(None)

    if journal_notes_max_scroll > 0:
        pygame.draw.rect(screen, (206, 186, 144), JOURNAL_NOTES_SCROLL_TRACK, border_radius=3)
        th = max(24, int(JOURNAL_NOTES_SCROLL_TRACK.height * (JOURNAL_NOTES_LIST_RECT.height / max(1, total_h))))
        ty = JOURNAL_NOTES_SCROLL_TRACK.y + int((journal_notes_scroll / journal_notes_max_scroll) * (JOURNAL_NOTES_SCROLL_TRACK.height - th))
        pygame.draw.rect(screen, (132, 96, 48), (JOURNAL_NOTES_SCROLL_TRACK.x, ty, JOURNAL_NOTES_SCROLL_TRACK.width, th), border_radius=3)


def _draw_investigation_theory_panel():
    global journal_theory_scroll, journal_theory_max_scroll
    res = journal_analysis_result
    br = JOURNAL_THEORY_RECT

    if res is None:
        journal_theory_max_scroll = 0
        journal_theory_scroll = 0
        msg_y = br.y + 36
        for line in wrap_text(
            "Write investigation notes on the parchment paper or discover clues in the crime scene, then click ANALYZE NOTES to generate your dynamic Investigation Theory.",
            settings_small_font,
            br.width - 36,
        ):
            draw_text(line, settings_small_font, TEXT_MUTED, (br.centerx, msg_y))
            msg_y += 20
        return

    sections = res.get("theory_sections")
    if not sections:
        fallback_txt = str(res.get("theory", "")).strip() or "Insufficient investigation data yet to form a theory."
        sections = [{"heading": "WORKING HYPOTHESIS", "paragraphs": [fallback_txt]}]

    lines_plan = []
    for sec_idx, sec in enumerate(sections):
        heading = str(sec.get("heading", "")).strip()
        paras = [str(p).strip() for p in sec.get("paragraphs", []) if str(p).strip()]
        if not paras:
            continue
        if sec_idx > 0:
            lines_plan.append(("gap", 8))
        if heading:
            lines_plan.append(("heading", heading))
        for p_idx, para in enumerate(paras):
            wrapped = wrap_text(para, settings_small_font, br.width - 20)
            for wl in wrapped:
                lines_plan.append(("text", wl))
            if p_idx < len(paras) - 1:
                lines_plan.append(("gap", 6))

    total_h = 8
    for kind, val in lines_plan:
        if kind == "heading":
            total_h += 24
        elif kind == "text":
            total_h += 18
        elif kind == "gap":
            total_h += val
    total_h += 8

    journal_theory_max_scroll = max(0, total_h - br.height)
    journal_theory_scroll = max(0, min(journal_theory_scroll, journal_theory_max_scroll))

    screen.set_clip(br)
    y = br.y + 6 - journal_theory_scroll
    for kind, val in lines_plan:
        if kind == "heading":
            if y + 22 >= br.top and y <= br.bottom:
                draw_text_left(val, small_font, GOLD_WARM, (br.x + 6, y))
                pygame.draw.line(screen, GOLD_BORDER_INNER, (br.x + 6, y + 18), (br.right - 10, y + 18), 1)
            y += 24
        elif kind == "text":
            if y + 18 >= br.top and y <= br.bottom:
                draw_text_left(val, settings_small_font, TEXT_SOFT_WHITE, (br.x + 8, y))
            y += 18
        elif kind == "gap":
            y += val
    screen.set_clip(None)

    if journal_theory_max_scroll > 0:
        pygame.draw.rect(screen, PANEL_NAVY_DEEP, JOURNAL_THEORY_SCROLL_TRACK, border_radius=3)
        th = max(26, int(JOURNAL_THEORY_SCROLL_TRACK.height * (br.height / max(1, total_h))))
        ty = JOURNAL_THEORY_SCROLL_TRACK.y + int((journal_theory_scroll / journal_theory_max_scroll) * (JOURNAL_THEORY_SCROLL_TRACK.height - th))
        pygame.draw.rect(screen, GOLD_WARM, (JOURNAL_THEORY_SCROLL_TRACK.x, ty, JOURNAL_THEORY_SCROLL_TRACK.width, th), border_radius=3)


def _exit_journal_to_previous_screen():
    global game_state, chat_input_active, theory_chat_input_active
    chat_input_active = theory_chat_input_active = False
    if journal_note_field is not None:
        journal_note_field.active = False
    game_state = journal_return_state if journal_return_state and journal_return_state != "journal" else "chapter_select"


def _handle_mouse_journal(mpos):
    global journal_editing_note_id
    field = ensure_journal_field()
    if journal_editing_note_id is not None and JOURNAL_CANCEL_EDIT_BTN.collidepoint(mpos):
        journal_editing_note_id = None
        field.text, field.cursor, field.active = "", 0, False
        play_sfx("click")
        return
    if JOURNAL_ADD_BTN.collidepoint(mpos):
        play_sfx("click")
        add_journal_note()
        return
    if JOURNAL_ANALYZE_BTN.collidepoint(mpos):
        field.active = False
        play_sfx("clue")
        analyze_journal_notes()
        return
    if JOURNAL_CLEAR_BTN.collidepoint(mpos):
        field.active = False
        play_sfx("click")
        clear_journal_analysis()
        return
    for note_id, edit_r, del_r in journal_note_hitboxes:
        if edit_r.collidepoint(mpos):
            play_sfx("click")
            start_edit_journal_note(note_id)
            return
        if del_r.collidepoint(mpos):
            play_sfx("click")
            delete_journal_note(note_id)
            return
    field.active = bool(field.click(mpos) or JOURNAL_INPUT_RECT.collidepoint(mpos))


def draw_case_journal():
    global journal_status_timer
    _sync_active_case_for_journal()
    _auto_refresh_journal_if_needed()
    field, mpos = ensure_journal_field(), get_mouse_pos()
    draw_gameplay_backdrop()
    _draw_journal_header()

    for panel, title in ((JOURNAL_LEFT_PANEL, "CASE JOURNAL PAPER"), (JOURNAL_RIGHT_PANEL, "INVESTIGATION THEORY")):
        _draw_antique_panel(panel, alpha=244)
        _draw_panel_finial(panel)
        draw_text(title, subheading_font, GOLD_WARM, (panel.centerx, panel.y + 22))
        pygame.draw.line(screen, GOLD_BORDER_INNER, (panel.x + 18, panel.y + 38), (panel.right - 18, panel.y + 38), 1)

    _draw_parchment_journal_box(field, mpos)
    _draw_investigation_theory_panel()

    draw_gold_pill(JOURNAL_CLEAR_BTN, "CLEAR / RESET", primary=False)
    draw_gold_pill(JOURNAL_ANALYZE_BTN, "ANALYZE NOTES", primary=True, dark_text_on_primary=True)
    draw_text(
        f"LAST ANALYZED: {journal_last_analyzed}" if journal_last_analyzed else "LAST ANALYZED: NOT ANALYZED YET",
        icon_label_font,
        GOLD_ANTIQUE,
        (JOURNAL_RIGHT_PANEL.centerx, 608),
    )

    if journal_status_timer > 0.0:
        journal_status_timer = max(0.0, journal_status_timer - 1.0 / 60.0)
        max_st_w = (JOURNAL_CANCEL_EDIT_BTN.x if journal_editing_note_id is not None else JOURNAL_ADD_BTN.x) - (JOURNAL_PARCHMENT_RECT.x + 22)
        draw_text_left(
            _ellipsize_to_width(journal_status_message, tiny_font, max(40, max_st_w)),
            tiny_font,
            INK_DARK,
            (JOURNAL_PARCHMENT_RECT.x + 16, JOURNAL_ADD_BTN.centery - 6),
        )


def draw_clues_panel():
    global clues_scroll_offset
    overlay = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
    overlay.fill((4, 7, 15, 208))
    screen.blit(overlay, (0, 0))

    panel_rect = pygame.Rect(100, 50, 800, 550)
    _draw_antique_panel(panel_rect, alpha=248)
    draw_text("DISCOVERED EVIDENCE LOG", heading_font, GOLD_LIGHT, (500, 82))

    detective_icons.draw_close_icon(screen, clues_close_button.center, size=30, hover=clues_close_button.collidepoint(get_mouse_pos()))

    list_rect = pygame.Rect(124, 118, 752, 456)
    screen.set_clip(list_rect)

    visible_clues = [c for c in clues if c["name"] in discovered_clues]
    if not visible_clues:
        draw_text("No evidence collected yet. Explore the crime scene carefully.", small_font, MUTED, (list_rect.centerx, list_rect.y + 60))
    else:
        y = list_rect.y - clues_scroll_offset
        for clue in visible_clues:
            bg_rect = pygame.Rect(list_rect.x, y, list_rect.width, 104)
            pygame.draw.rect(screen, CARD_NAVY, bg_rect, border_radius=8)
            pygame.draw.rect(screen, GOLD_BORDER, bg_rect, 1, border_radius=8)
            desc = " ".join(clue["description"]) if isinstance(clue["description"], list) else str(clue["description"])
            draw_text_left(clue["name"].upper(), subheading_font, GOLD_LIGHT, (bg_rect.x + 16, y + 10))
            ty = y + 36
            for line in wrap_text(desc, small_font, bg_rect.width - 32)[:3]:
                draw_text_left(line, small_font, WHITE, (bg_rect.x + 16, ty))
                ty += 19
            y += 116
    screen.set_clip(None)


def _is_valid_ai_reply(reply):
    if not reply or not isinstance(reply, str):
        return False
    low = reply.strip().lower()
    if (
        low.startswith("ai error:")
        or low.startswith("response timed out")
        or low.startswith("connection interrupted")
    ):
        return False
    return len(low) >= 12


def request_ai_answer(suspect_id, message, evidence_names):
    result = {
        "answer": "I need a moment to gather my thoughts. Please ask that again.",
        "trust_change": 0,
        "trust_reason": "Connection interrupted.",
    }
    try:
        result = ai_suspects.ask_suspect_with_assessment(
            suspect_id, message, evidence_names=evidence_names
        )
    except Exception as exc:
        print(f"Suspect worker exception: {exc}")
        result = {
            "answer": "I could not hear you clearly just then, detective. Please ask again.",
            "trust_change": 0,
            "trust_reason": "Temporary connection issue.",
        }
    finally:
        chat_result_queue.put((suspect_id, result))


def request_theory_analysis(message):
    if not game_settings["ai_hints_enabled"]:
        return
    questioned_names = [
        suspects[i]["name"]
        for i in sorted(successfully_interrogated_suspects)
        if 0 <= i < len(suspects)
    ]
    ch_map = {
        "crime_scene": "Chapter 01 - Crime Scene",
        "suspects": "Chapter 02 - Meet the Suspects",
        "profile": "Chapter 02 - Suspect Profile",
        "interrogation_select": "Chapter 03 - Interrogation",
        "interrogation_dialogue": "Chapter 03 - Interrogation Room",
        "accusation": "Chapter 04 - Final Vote",
        "result": "Chapter 04 - Final Result",
        "chapter_select": "Chapter Selection",
        "investigation": "Story Introduction",
    }
    try:
        answer = ai_suspects.ask_assistant(
            message=message,
            case_title=current_case.get("title", ""),
            case_description=current_case.get("description", ""),
            suspects_info=suspects,
            discovered_clues=set(discovered_clues),
            questioned_suspects=questioned_names,
            chat_history=list(theory_chat_history[:-1][-6:]),
            case_category=current_case.get("category", ""),
            victim_info=current_case.get("victim", ""),
            all_clues=clues,
            interrogation_summaries=ai_suspects.get_interrogation_summaries(),
            current_chapter=ch_map.get(robot_return_state, "Investigation"),
        )
    except Exception:
        answer = "CONNECTION INTERRUPTED — Unable to reach Gemini AI Assistant service. Please check your internet connection and GEMINI_API_KEY."
    theory_chat_queue.put(answer)


def _toggle_ai_assistant_setting_only():
    game_settings["ai_hints_enabled"] = not game_settings["ai_hints_enabled"]
    pending_settings["ai_hints_enabled"] = game_settings["ai_hints_enabled"]
    save_settings(game_settings)


def _submit_interrogation_question(q_txt):
    global chat_waiting, chat_waiting_suspect, chat_wait_elapsed, chat_scroll_offset
    global selected_chat_msg_idx
    txt = str(q_txt or "").strip()
    if not txt or chat_waiting:
        return False
    last_chat_question[selected_suspect] = txt
    chat_retry_available[selected_suspect] = False
    chat_histories[selected_suspect].append({"role": "user", "text": txt})
    selected_chat_msg_idx = None
    chat_scroll_offset = 10**6
    chat_scroll_offsets[selected_suspect] = 10**6
    chat_waiting = True
    chat_waiting_suspect = selected_suspect
    chat_wait_elapsed = 0.0
    interrogated_suspects.add(selected_suspect)
    threading.Thread(
        target=request_ai_answer,
        args=(selected_suspect, txt, [c["name"] for c in clues if c["name"] in discovered_clues]),
        daemon=True,
    ).start()
    return True


def _submit_theory_question(question):
    global theory_chat_waiting, theory_wait_elapsed, theory_chat_scroll_offset
    global last_theory_question, theory_retry_available, selected_theory_msg_idx
    txt = str(question or "").strip()
    if not txt or theory_chat_waiting or not game_settings["ai_hints_enabled"]:
        return False
    last_theory_question = txt
    theory_retry_available = False
    theory_chat_history.append({"role": "user", "text": txt})
    selected_theory_msg_idx = None
    theory_chat_scroll_offset = 10**6
    theory_chat_waiting = True
    theory_wait_elapsed = 0.0
    threading.Thread(target=request_theory_analysis, args=(txt,), daemon=True).start()
    return True


def _copy_selected_or_latest_chat(history, selected_idx):
    global chat_copy_feedback, chat_copy_timer
    target = None
    if selected_idx is not None and 0 <= selected_idx < len(history):
        target = history[selected_idx].get("text", "")
    else:
        for item in reversed(history):
            if item.get("role") == "assistant" and item.get("text"):
                target = item["text"]
                break
        if not target and history:
            target = history[-1].get("text", "")
    if target:
        _clipboard_set_text(target)
        chat_copy_feedback = "COPIED TO CLIPBOARD!"
        chat_copy_timer = 2.0
        return True
    return False


def handle_event(event):
    global running, dragging_slider, dragging_case_scroll, dragging_chat_scroll, show_reset_confirm, open_dropdown
    global show_options_panel, case_select_scroll, game_state, profile_active_field
    global profile_name_text, profile_select_all, profile_error, profile_confirm_timer, profile_confirm_locked
    global selected_case_type, pending_case_type, case_select_notice, case_select_launch_on_confirm
    global clues_scroll_offset, theory_chat_scroll_offset, chat_scroll_offset
    global theory_chat_input, theory_cursor_pos, theory_select_all, theory_chat_input_active, theory_chat_waiting, assistant_reveal_chars
    global chat_input, chat_cursor_pos, chat_select_all, chat_waiting, chat_input_active
    global selected_chat_msg_idx, selected_theory_msg_idx, chat_copy_feedback, chat_copy_timer
    global selected_clue, clue_examined, examine_scene_timer, show_clues_panel
    global selected_suspect, pending_vote_suspect, accused_suspect, current_case_voted, new_story_error
    global story_book_open, story_book_opening, story_book_anim, story_book_page
    global journal_return_state, robot_return_state, chapter_notice, hint_message, hint_count

    if event.type == pygame.QUIT:
        running = False
        return

    if event.type in (
        getattr(pygame, "VIDEOEXPOSE", -999),
        getattr(pygame, "WINDOWEXPOSED", -998),
        getattr(pygame, "WINDOWSHOWN", -997),
        getattr(pygame, "WINDOWFOCUSGAINED", -996),
    ):
        render_frame()
        return

    if event.type == pygame.MOUSEBUTTONUP and event.button == 1:
        dragging_slider = None
        dragging_case_scroll = False
        dragging_chat_scroll = False
        return

    if event.type == pygame.MOUSEMOTION and show_options_panel and dragging_slider:
        _update_slider_from_x(dragging_slider, window_to_game_pos(event.pos)[0])
        return

    if event.type == pygame.MOUSEMOTION and dragging_chat_scroll and game_state in ("robot_chat", "interrogation_dialogue"):
        if _chat_scroll_track_rect is not None and _chat_max_scroll > 0:
            mpos = window_to_game_pos(event.pos)
            ratio = (mpos[1] - _chat_scroll_track_rect.y) / max(1, _chat_scroll_track_rect.height)
            new_off = int(max(0.0, min(1.0, ratio)) * _chat_max_scroll)
            if game_state == "robot_chat":
                theory_chat_scroll_offset = new_off
            else:
                chat_scroll_offsets[selected_suspect] = new_off
                chat_scroll_offset = new_off
        return

    if event.type == pygame.MOUSEMOTION and game_state == "case_select" and dragging_case_scroll:
        mpos = window_to_game_pos(event.pos)
        total_h = len(CASE_TYPE_DEFINITIONS) * 76 + 6
        max_scroll = max(0, total_h - CASE_LIST_RECT.height)
        if max_scroll > 0:
            ratio = (mpos[1] - CASE_SCROLL_TRACK.y) / max(1, CASE_SCROLL_TRACK.height)
            case_select_scroll = int(max(0.0, min(1.0, ratio)) * max_scroll)
        return

    if event.type == pygame.MOUSEWHEEL and game_state == "case_select" and not show_options_panel:
        total_h = len(CASE_TYPE_DEFINITIONS) * 76 + 6
        max_scroll = max(0, total_h - CASE_LIST_RECT.height)
        case_select_scroll = max(0, min(max_scroll, case_select_scroll - event.y * 28))
        return

    if event.type == pygame.KEYDOWN and game_state in ("menu", "case_select", "profile_creation"):
        if event.key == pygame.K_ESCAPE:
            if show_reset_confirm:
                show_reset_confirm = False
            elif open_dropdown:
                open_dropdown = None
            elif show_options_panel:
                show_options_panel = False
            elif game_state == "case_select":
                game_state = case_select_return_state
            elif game_state == "profile_creation" and not profile_confirm_locked:
                game_state = "menu"
        elif game_state == "profile_creation" and not profile_confirm_locked and profile_active_field == "name":
            mods = getattr(event, "mod", 0) or pygame.key.get_mods()
            ctrl = bool(mods & (pygame.KMOD_CTRL | getattr(pygame, "KMOD_META", 0)))
            if ctrl and event.key == pygame.K_a:
                profile_select_all = bool(profile_name_text)
            elif ctrl and event.key == pygame.K_c:
                if profile_name_text:
                    _clipboard_set_text(profile_name_text)
            elif ctrl and event.key == pygame.K_v:
                pasted = " ".join(_clipboard_get_text().split())
                if pasted:
                    if profile_select_all:
                        profile_name_text = pasted[:30]
                        profile_select_all = False
                    else:
                        profile_name_text = (profile_name_text + pasted)[:30]
                    profile_error = ""
            elif event.key == pygame.K_BACKSPACE:
                if profile_select_all:
                    profile_name_text = ""
                    profile_select_all = False
                elif profile_name_text:
                    profile_name_text = profile_name_text[:-1]
                profile_error = ""
            elif event.key == pygame.K_RETURN:
                profile_select_all = False
                confirm_detective_identity()
        return

    if event.type == pygame.TEXTINPUT and game_state == "profile_creation":
        if profile_active_field == "name" and not profile_confirm_locked and not show_options_panel:
            if profile_select_all:
                profile_name_text = event.text[:30]
                profile_select_all = False
            else:
                profile_name_text = (profile_name_text + event.text)[:30]
            profile_error = ""
        return

    if event.type == pygame.TEXTINPUT and game_state == "journal":
        if journal_note_field is not None and journal_note_field.active:
            journal_note_field.handle_textinput(event.text)
        return

    if event.type == pygame.MOUSEWHEEL and show_clues_panel:
        clues_scroll_offset = max(0, clues_scroll_offset - event.y * 30)
        return

    if event.type == pygame.MOUSEWHEEL and game_state == "journal" and not show_options_panel:
        mpos = get_mouse_pos()
        step_px = event.y * 26
        if JOURNAL_RIGHT_PANEL.collidepoint(mpos) or JOURNAL_THEORY_RECT.collidepoint(mpos):
            globals()["journal_theory_scroll"] = max(0, min(journal_theory_max_scroll, journal_theory_scroll - step_px))
            return
        globals()["journal_notes_scroll"] = max(0, min(journal_notes_max_scroll, journal_notes_scroll - step_px))
        return

    if event.type == pygame.MOUSEWHEEL and game_state == "robot_chat":
        theory_chat_scroll_offset = max(0, min(_chat_max_scroll, theory_chat_scroll_offset - event.y * 38))
        return

    if event.type == pygame.MOUSEWHEEL and game_state == "interrogation_dialogue":
        cur_off = chat_scroll_offsets.get(selected_suspect, chat_scroll_offset)
        new_off = max(0, min(_chat_max_scroll, cur_off - event.y * 38))
        chat_scroll_offsets[selected_suspect] = new_off
        chat_scroll_offset = new_off
        return

    if event.type == pygame.KEYDOWN:
        mods = getattr(event, "mod", 0) or pygame.key.get_mods()
        ctrl = bool(mods & (pygame.KMOD_CTRL | getattr(pygame, "KMOD_META", 0)))

        if event.key == pygame.K_ESCAPE:
            if show_reset_confirm:
                show_reset_confirm = False
            elif open_dropdown:
                open_dropdown = None
            elif show_options_panel:
                show_options_panel = False
            elif show_clues_panel:
                show_clues_panel = False
            elif game_state == "profile":
                game_state = "suspects"
            elif game_state == "crime_scene" and selected_clue is not None:
                selected_clue = None
                clue_examined = False
            elif game_state == "journal":
                if journal_note_field is not None and journal_note_field.active:
                    journal_note_field.active = False
                else:
                    _exit_journal_to_previous_screen()
            elif game_state == "robot_chat" and selected_theory_msg_idx is not None:
                selected_theory_msg_idx = None
            elif game_state == "interrogation_dialogue" and selected_chat_msg_idx is not None:
                selected_chat_msg_idx = None
            return

        if game_state == "journal":
            if journal_note_field is not None and journal_note_field.active:
                journal_note_field.handle_keydown(event)
                return
            if event.key in (pygame.K_PAGEUP, pygame.K_UP):
                globals()["journal_theory_scroll"] = max(0, journal_theory_scroll - (120 if event.key == pygame.K_PAGEUP else 36))
                return
            if event.key in (pygame.K_PAGEDOWN, pygame.K_DOWN):
                globals()["journal_theory_scroll"] = min(journal_theory_max_scroll, journal_theory_scroll + (120 if event.key == pygame.K_PAGEDOWN else 36))
                return

        if game_state == "robot_chat":
            if event.key == pygame.K_PAGEUP:
                theory_chat_scroll_offset = max(0, theory_chat_scroll_offset - 120)
                return
            if event.key == pygame.K_PAGEDOWN:
                theory_chat_scroll_offset = min(_chat_max_scroll, theory_chat_scroll_offset + 120)
                return
            if ctrl and event.key == pygame.K_c:
                if theory_chat_input_active and theory_select_all and theory_chat_input:
                    _clipboard_set_text(theory_chat_input)
                    chat_copy_feedback = "COPIED INPUT!"
                    chat_copy_timer = 1.6
                elif selected_theory_msg_idx is not None:
                    _copy_selected_or_latest_chat(theory_chat_history, selected_theory_msg_idx)
                elif theory_chat_input_active and theory_chat_input:
                    _clipboard_set_text(theory_chat_input)
                    chat_copy_feedback = "COPIED INPUT!"
                    chat_copy_timer = 1.6
                else:
                    _copy_selected_or_latest_chat(theory_chat_history, None)
                return

        if game_state == "robot_chat" and theory_chat_input_active:
            if ctrl and event.key == pygame.K_a:
                theory_select_all = bool(theory_chat_input)
                theory_cursor_pos = len(theory_chat_input)
            elif ctrl and event.key == pygame.K_x:
                if theory_chat_input:
                    _clipboard_set_text(theory_chat_input)
                    theory_chat_input = ""
                    theory_cursor_pos = 0
                    theory_select_all = False
            elif ctrl and event.key == pygame.K_v:
                pasted = " ".join(_clipboard_get_text().split())
                if pasted:
                    if theory_select_all:
                        theory_chat_input = pasted[:500]
                        theory_cursor_pos = len(theory_chat_input)
                        theory_select_all = False
                    else:
                        avail = 500 - len(theory_chat_input)
                        if avail > 0:
                            ins = pasted[:avail]
                            theory_chat_input = theory_chat_input[:theory_cursor_pos] + ins + theory_chat_input[theory_cursor_pos:]
                            theory_cursor_pos += len(ins)
            elif event.key == pygame.K_RETURN:
                if theory_chat_input.strip() and not theory_chat_waiting and game_settings["ai_hints_enabled"]:
                    question = theory_chat_input.strip()
                    theory_chat_input = ""
                    theory_cursor_pos = 0
                    theory_select_all = False
                    _submit_theory_question(question)
            elif event.key == pygame.K_BACKSPACE:
                if theory_select_all:
                    theory_chat_input = ""
                    theory_cursor_pos = 0
                    theory_select_all = False
                elif theory_cursor_pos > 0:
                    theory_chat_input = theory_chat_input[:theory_cursor_pos - 1] + theory_chat_input[theory_cursor_pos:]
                    theory_cursor_pos -= 1
            elif event.key == pygame.K_DELETE:
                if theory_select_all:
                    theory_chat_input = ""
                    theory_cursor_pos = 0
                    theory_select_all = False
                elif theory_cursor_pos < len(theory_chat_input):
                    theory_chat_input = theory_chat_input[:theory_cursor_pos] + theory_chat_input[theory_cursor_pos + 1:]
            elif event.key == pygame.K_LEFT:
                theory_select_all = False
                theory_cursor_pos = max(0, theory_cursor_pos - 1)
            elif event.key == pygame.K_RIGHT:
                theory_select_all = False
                theory_cursor_pos = min(len(theory_chat_input), theory_cursor_pos + 1)
            elif event.key == pygame.K_HOME:
                theory_select_all = False
                theory_cursor_pos = 0
            elif event.key == pygame.K_END:
                theory_select_all = False
                theory_cursor_pos = len(theory_chat_input)
            elif event.key == pygame.K_UP:
                theory_chat_scroll_offset = max(0, theory_chat_scroll_offset - 38)
            elif event.key == pygame.K_DOWN:
                theory_chat_scroll_offset = min(_chat_max_scroll, theory_chat_scroll_offset + 38)
            elif getattr(event, "unicode", "") and event.unicode.isprintable() and not ctrl:
                if theory_select_all:
                    theory_chat_input = event.unicode[:500]
                    theory_cursor_pos = len(theory_chat_input)
                    theory_select_all = False
                elif len(theory_chat_input) < 500:
                    theory_chat_input = theory_chat_input[:theory_cursor_pos] + event.unicode + theory_chat_input[theory_cursor_pos:]
                    theory_cursor_pos += 1
            return

        if game_state == "interrogation_dialogue":
            if event.key == pygame.K_PAGEUP:
                cur_off = chat_scroll_offsets.get(selected_suspect, chat_scroll_offset)
                new_off = max(0, cur_off - 120)
                chat_scroll_offsets[selected_suspect] = new_off
                chat_scroll_offset = new_off
                return
            if event.key == pygame.K_PAGEDOWN:
                cur_off = chat_scroll_offsets.get(selected_suspect, chat_scroll_offset)
                new_off = min(_chat_max_scroll, cur_off + 120)
                chat_scroll_offsets[selected_suspect] = new_off
                chat_scroll_offset = new_off
                return
            if ctrl and event.key == pygame.K_c:
                if chat_input_active and chat_select_all and chat_input:
                    _clipboard_set_text(chat_input)
                    chat_copy_feedback = "COPIED INPUT!"
                    chat_copy_timer = 1.6
                elif selected_chat_msg_idx is not None:
                    _copy_selected_or_latest_chat(chat_histories[selected_suspect], selected_chat_msg_idx)
                elif chat_input_active and chat_input:
                    _clipboard_set_text(chat_input)
                    chat_copy_feedback = "COPIED INPUT!"
                    chat_copy_timer = 1.6
                else:
                    _copy_selected_or_latest_chat(chat_histories[selected_suspect], None)
                return

        if game_state == "interrogation_dialogue" and chat_input_active:
            if ctrl and event.key == pygame.K_a:
                chat_select_all = bool(chat_input)
                chat_cursor_pos = len(chat_input)
            elif ctrl and event.key == pygame.K_x:
                if chat_input:
                    _clipboard_set_text(chat_input)
                    chat_input = ""
                    chat_cursor_pos = 0
                    chat_select_all = False
            elif ctrl and event.key == pygame.K_v:
                pasted = " ".join(_clipboard_get_text().split())
                if pasted:
                    if chat_select_all:
                        chat_input = pasted[:1000]
                        chat_cursor_pos = len(chat_input)
                        chat_select_all = False
                    else:
                        avail = 1000 - len(chat_input)
                        if avail > 0:
                            ins = pasted[:avail]
                            chat_input = chat_input[:chat_cursor_pos] + ins + chat_input[chat_cursor_pos:]
                            chat_cursor_pos += len(ins)
            elif event.key == pygame.K_RETURN:
                if chat_input.strip() and not chat_waiting:
                    q_txt = chat_input.strip()
                    chat_input = ""
                    chat_cursor_pos = 0
                    chat_select_all = False
                    _submit_interrogation_question(q_txt)
            elif event.key == pygame.K_BACKSPACE:
                if chat_select_all:
                    chat_input = ""
                    chat_cursor_pos = 0
                    chat_select_all = False
                elif chat_cursor_pos > 0:
                    chat_input = chat_input[:chat_cursor_pos - 1] + chat_input[chat_cursor_pos:]
                    chat_cursor_pos -= 1
            elif event.key == pygame.K_DELETE:
                if chat_select_all:
                    chat_input = ""
                    chat_cursor_pos = 0
                    chat_select_all = False
                elif chat_cursor_pos < len(chat_input):
                    chat_input = chat_input[:chat_cursor_pos] + chat_input[chat_cursor_pos + 1:]
            elif event.key == pygame.K_LEFT:
                chat_select_all = False
                chat_cursor_pos = max(0, chat_cursor_pos - 1)
            elif event.key == pygame.K_RIGHT:
                chat_select_all = False
                chat_cursor_pos = min(len(chat_input), chat_cursor_pos + 1)
            elif event.key == pygame.K_HOME:
                chat_select_all = False
                chat_cursor_pos = 0
            elif event.key == pygame.K_END:
                chat_select_all = False
                chat_cursor_pos = len(chat_input)
            elif event.key == pygame.K_UP:
                cur_off = chat_scroll_offsets.get(selected_suspect, chat_scroll_offset)
                new_off = max(0, cur_off - 38)
                chat_scroll_offsets[selected_suspect] = new_off
                chat_scroll_offset = new_off
            elif event.key == pygame.K_DOWN:
                cur_off = chat_scroll_offsets.get(selected_suspect, chat_scroll_offset)
                new_off = min(_chat_max_scroll, cur_off + 38)
                chat_scroll_offsets[selected_suspect] = new_off
                chat_scroll_offset = new_off
            elif getattr(event, "unicode", "") and event.unicode.isprintable() and not ctrl:
                if chat_select_all:
                    chat_input = event.unicode[:1000]
                    chat_cursor_pos = len(chat_input)
                    chat_select_all = False
                elif len(chat_input) < 1000:
                    chat_input = chat_input[:chat_cursor_pos] + event.unicode + chat_input[chat_cursor_pos:]
                    chat_cursor_pos += 1
            return

    if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
        mpos = window_to_game_pos(event.pos)

        if show_options_panel:
            if show_reset_confirm:
                if RESET_CONFIRM_BTN.collidepoint(mpos):
                    pending_settings.clear()
                    pending_settings.update(json.loads(json.dumps(DEFAULT_SETTINGS)))
                    _apply_and_save_pending_settings()
                    show_reset_confirm = False
                    play_sfx("click")
                elif RESET_CANCEL_BTN.collidepoint(mpos):
                    show_reset_confirm = False
                    play_sfx("click")
                return

            if open_dropdown in ("resolution", "text_size"):
                base_rect = _dropdown_rect_for(open_dropdown)
                options = _dropdown_options_for(open_dropdown)
                drop_rect = pygame.Rect(base_rect.x, base_rect.bottom + 2, base_rect.width, len(options) * 26)
                if drop_rect.collidepoint(mpos):
                    idx = (mpos[1] - drop_rect.y) // 26
                    if 0 <= idx < len(options):
                        pending_settings[open_dropdown] = options[idx][1]
                        play_sfx("click")
                    open_dropdown = None
                    return
                open_dropdown = None

            if SETTINGS_CLOSE_X_BTN.collidepoint(mpos):
                show_options_panel = False
                open_dropdown = None
                play_sfx("click")
            elif SETTINGS_APPLY_BTN.collidepoint(mpos):
                _apply_and_save_pending_settings()
                show_options_panel = False
                play_sfx("click")
            elif SETTINGS_RESET_BTN.collidepoint(mpos):
                show_reset_confirm = True
                play_sfx("click")
            elif TOGGLE_MUSIC_RECT.collidepoint(mpos):
                pending_settings["music_enabled"] = not pending_settings["music_enabled"]
                play_sfx("click")
            elif TOGGLE_SFX_RECT.collidepoint(mpos):
                pending_settings["sfx_enabled"] = not pending_settings["sfx_enabled"]
                play_sfx("click")
            elif TOGGLE_FULLSCREEN_RECT.collidepoint(mpos):
                pending_settings["fullscreen"] = not pending_settings["fullscreen"]
                play_sfx("click")
            elif TOGGLE_HINTS_RECT.collidepoint(mpos):
                pending_settings["ai_hints_enabled"] = not pending_settings["ai_hints_enabled"]
                play_sfx("click")
            elif DROPDOWN_RES_RECT.collidepoint(mpos):
                open_dropdown = "resolution"
                play_sfx("click")
            elif DROPDOWN_TEXT_RECT.collidepoint(mpos):
                open_dropdown = "text_size"
                play_sfx("click")
            elif SLIDER_MASTER_RECT.inflate(16, 20).collidepoint(mpos):
                dragging_slider = "master_volume"
                _update_slider_from_x("master_volume", mpos[0])
            elif SLIDER_MUSIC_RECT.inflate(16, 20).collidepoint(mpos):
                dragging_slider = "music_volume"
                _update_slider_from_x("music_volume", mpos[0])
            elif SLIDER_SFX_RECT.inflate(16, 20).collidepoint(mpos):
                dragging_slider = "sfx_volume"
                _update_slider_from_x("sfx_volume", mpos[0])
            elif SLIDER_SPEED_RECT.inflate(16, 20).collidepoint(mpos):
                dragging_slider = "dialogue_speed"
                _update_slider_from_x("dialogue_speed", mpos[0])
            return

        if show_clues_panel:
            if clues_close_button.collidepoint(mpos):
                show_clues_panel = False
                play_sfx("click")
            return

        if game_state == "journal":
            if JNAV_BACK_BTN.collidepoint(mpos):
                _exit_journal_to_previous_screen()
                play_sfx("click")
                return
            if JNAV_AI_PILL_RECT.collidepoint(mpos):
                _toggle_ai_assistant_setting_only()
                play_sfx("click")
                return
            if JNAV_AI_BTN.collidepoint(mpos):
                robot_return_state = game_state
                game_state = "robot_chat"
                theory_chat_input_active = False
                play_sfx("click")
                return
            if JNAV_HOME_BTN.collidepoint(mpos):
                chat_input_active = False
                theory_chat_input_active = False
                if journal_note_field is not None:
                    journal_note_field.active = False
                selected_clue = None
                clue_examined = False
                chapter_notice = ""
                game_state = "menu" if journal_return_state == "investigation" else "chapter_select"
                play_sfx("click")
                return
            if JNAV_JOURNAL_BTN.collidepoint(mpos):
                play_sfx("click")
                return
            if JNAV_SETTINGS_BTN.collidepoint(mpos):
                open_settings_panel()
                play_sfx("click")
                return

        if game_state in GAMEPLAY_NAV_STATES:
            if NAV_AI_PILL_RECT.collidepoint(mpos):
                _toggle_ai_assistant_setting_only()
                play_sfx("click")
                return
            if NAV_AI_BTN.collidepoint(mpos):
                if game_state != "robot_chat":
                    robot_return_state = game_state
                    game_state = "robot_chat"
                    theory_chat_input_active = False
                    play_sfx("click")
                return
            if NAV_HOME_BTN.collidepoint(mpos):
                chat_input_active = False
                theory_chat_input_active = False
                if journal_note_field is not None:
                    journal_note_field.active = False
                selected_clue = None
                clue_examined = False
                chapter_notice = ""
                go_main_menu = (
                    game_state == "investigation"
                    or (game_state == "robot_chat" and robot_return_state == "investigation")
                )
                game_state = "menu" if go_main_menu else "chapter_select"
                play_sfx("click")
                return
            if NAV_JOURNAL_BTN.collidepoint(mpos):
                if game_state != "journal":
                    journal_return_state = game_state
                    ensure_journal_field()
                    if journal_note_field is not None:
                        journal_note_field.active = False
                    game_state = "journal"
                    _auto_refresh_journal_if_needed()
                    play_sfx("click")
                return
            if NAV_SETTINGS_BTN.collidepoint(mpos):
                open_settings_panel()
                play_sfx("click")
                return

        if game_state == "menu":
            if menu_music_button.collidepoint(mpos):
                toggle_music()
                play_sfx("click")
            elif menu_settings_button.collidepoint(mpos):
                open_settings_panel()
                play_sfx("click")
            elif start_menu_btn.collidepoint(mpos):
                open_profile_creation(launch_after_confirm=False)
                play_sfx("click")
            elif select_case_menu_btn.collidepoint(mpos):
                open_case_selection_screen(return_state="menu", launch_on_confirm=False)
                play_sfx("click")
            elif load_menu_btn.collidepoint(mpos):
                play_sfx("click")
                launch_game_from_menu()
            elif exit_menu_btn.collidepoint(mpos):
                play_sfx("click")
                running = False

        elif game_state == "case_select":
            total_h = len(CASE_TYPE_DEFINITIONS) * 76 + 6
            max_scroll = max(0, total_h - CASE_LIST_RECT.height)
            if CASE_BACK_BTN.collidepoint(mpos):
                play_sfx("click")
                game_state = case_select_return_state
            elif CASE_SETTINGS_BTN.collidepoint(mpos):
                open_settings_panel()
                play_sfx("click")
            elif CASE_SELECT_BTN.collidepoint(mpos):
                if pending_case_type is None:
                    case_select_notice = "Please click a case category above first."
                    play_sfx("error")
                else:
                    selected_case_type = pending_case_type
                    lbl = ai_suspects.CASE_CATEGORY_LABELS.get(selected_case_type, selected_case_type)
                    case_select_notice = f"Case selected: {lbl}"
                    play_sfx("clue")
                    if case_select_launch_on_confirm:
                        case_select_launch_on_confirm = False
                        start_case_generation(is_next_story=False)
                    elif case_select_return_state == "menu":
                        game_state = "menu"
            elif CASE_SCROLL_UP_BTN.collidepoint(mpos):
                case_select_scroll = max(0, case_select_scroll - 36)
                play_sfx("click")
            elif CASE_SCROLL_DN_BTN.collidepoint(mpos):
                case_select_scroll = min(max_scroll, case_select_scroll + 36)
                play_sfx("click")
            elif CASE_SCROLL_TRACK.inflate(16, 10).collidepoint(mpos):
                dragging_case_scroll = True
                if max_scroll > 0:
                    ratio = (mpos[1] - CASE_SCROLL_TRACK.y) / max(1, CASE_SCROLL_TRACK.height)
                    case_select_scroll = int(max(0.0, min(1.0, ratio)) * max_scroll)
            elif CASE_LIST_RECT.collidepoint(mpos):
                for idx, item in enumerate(CASE_TYPE_DEFINITIONS):
                    cy = CASE_LIST_RECT.y + 6 + idx * 76 - case_select_scroll
                    card = pygame.Rect(CASE_LIST_RECT.x + 8, cy, CASE_LIST_RECT.width - 16, 68)
                    if card.collidepoint(mpos):
                        pending_case_type = item["id"]
                        selected_case_type = item["id"]
                        lbl = ai_suspects.CASE_CATEGORY_LABELS.get(selected_case_type, selected_case_type)
                        case_select_notice = f"Selected: {lbl}"
                        play_sfx("click")
                        break

        elif game_state == "profile_creation":
            if profile_home_button.collidepoint(mpos):
                profile_active_field = None
                profile_confirm_timer = 0.0
                profile_confirm_locked = False
                play_sfx("click")
                game_state = "menu"
            elif profile_music_button.collidepoint(mpos):
                toggle_music()
                play_sfx("click")
            elif profile_settings_button.collidepoint(mpos):
                open_settings_panel()
                play_sfx("click")
            elif profile_confirm_locked:
                pass
            elif profile_name_rect.collidepoint(mpos):
                profile_active_field = "name"
                play_sfx("click")
            elif profile_submit_btn.collidepoint(mpos):
                confirm_detective_identity()
            else:
                clicked_role = next((r for r in DETECTIVE_ROLES if r["rect"].collidepoint(mpos)), None)
                if clicked_role is not None:
                    detective_profile["role_id"] = clicked_role["id"]
                    detective_profile["role_title"] = clicked_role["title"]
                    detective_profile["gender"] = "Female" if clicked_role["id"] == "analyst" else "Male"
                    profile_error = ""
                    profile_active_field = None
                    play_sfx("click")
                else:
                    profile_active_field = None

        elif game_state == "investigation":
            if not story_book_open and not story_book_opening:
                if BOOK_START_BTN.collidepoint(mpos):
                    story_book_opening = True
                    story_book_anim = 0.0
                    play_sfx("clue")
            elif story_book_open:
                if story_book_page > 0 and BOOK_PREV_BTN.collidepoint(mpos):
                    story_book_page -= 1
                    play_sfx("click")
                elif BOOK_NEXT_BTN.collidepoint(mpos):
                    if story_book_page < 3:
                        story_book_page += 1
                        play_sfx("click")
                    else:
                        play_sfx("clue")
                        game_state = "chapter_select"

        elif game_state == "chapter_select":
            if STORY_INTRO_REOPEN_BTN.collidepoint(mpos):
                chapter_notice = ""
                new_story_error = ""
                story_book_open = True
                story_book_opening = False
                story_book_anim = 1.0
                story_book_page = 0
                play_sfx("click")
                game_state = "investigation"
            elif NEXT_CASE_BTN.collidepoint(mpos):
                if current_case_voted or (4 in completed_chapters):
                    play_sfx("click")
                    start_case_generation(is_next_story=True)
            else:
                for idx, card in enumerate(CHAPTER_LIST_CARDS):
                    if card.collidepoint(mpos):
                        open_chapter(CHAPTER_DEFINITIONS[idx]["id"])
                        break

        elif game_state == "crime_scene":
            if selected_clue is not None:
                box = pygame.Rect(CLUE_MODAL_RECT)
                if clue_examined:
                    box.height = 374
                ex_btn = pygame.Rect(CLUE_EXAMINE_BTN.x, box.bottom - 58, CLUE_EXAMINE_BTN.width, CLUE_EXAMINE_BTN.height)
                col_btn = pygame.Rect(CLUE_COLLECT_BTN.x, box.bottom - 58, CLUE_COLLECT_BTN.width, CLUE_COLLECT_BTN.height)
                if CLUE_MODAL_CLOSE_X.collidepoint(mpos):
                    selected_clue = None
                    clue_examined = False
                    play_sfx("click")
                elif ex_btn.collidepoint(mpos) and not clue_examined:
                    clue_examined = True
                    examined_clues.add(selected_clue["name"])
                    _auto_refresh_journal_if_needed()
                    play_sfx("click")
                elif col_btn.collidepoint(mpos):
                    discovered_clues.add(selected_clue["name"])
                    evaluate_chapter_progression()
                    selected_clue = None
                    clue_examined = False
                    hint_message = ""
                    _auto_refresh_journal_if_needed()
                    play_sfx("clue")
                return

            if CS_EXAMINE_SCENE_BTN.collidepoint(mpos):
                examine_scene_timer = 3.5
                hint_count += 1
                hint_message = _build_scene_hint_text()
                play_sfx("click")
            elif CS_EVIDENCE_LOG_BTN.collidepoint(mpos):
                show_clues_panel = True
                clues_scroll_offset = 0
                play_sfx("click")
            elif CS_NOTES_BTN.collidepoint(mpos):
                journal_return_state = "crime_scene"
                ensure_journal_field()
                game_state = "journal"
                _auto_refresh_journal_if_needed()
                play_sfx("click")
            elif CS_NEXT_CHAPTER_BTN.collidepoint(mpos) and _all_clues_discovered():
                evaluate_chapter_progression()
                play_sfx("click")
                game_state = "suspects"
            elif SCENE_VIEW_RECT.collidepoint(mpos):
                for clue in clues:
                    if clue["rect"].collidepoint(mpos):
                        selected_clue = clue
                        clue_examined = False
                        play_sfx("click")
                        break

        elif game_state == "suspects":
            if PREV_CHAPTER_BTN.collidepoint(mpos):
                play_sfx("click")
                game_state = "crime_scene"
            elif NEXT_CHAPTER_BTN.collidepoint(mpos) and _all_suspects_met():
                evaluate_chapter_progression()
                play_sfx("click")
                game_state = "interrogation_select"
            else:
                for i, btn in enumerate(GALLERY_CARD_BTNS):
                    if btn.collidepoint(mpos) or GALLERY_CARDS[i].collidepoint(mpos):
                        selected_suspect = i
                        met_suspects.add(i)
                        evaluate_chapter_progression()
                        play_sfx("click")
                        game_state = "profile"
                        break

        elif game_state == "profile":
            if PROFILE_CLOSE_X_BTN.collidepoint(mpos):
                play_sfx("click")
                game_state = "suspects"

        elif game_state == "interrogation_select":
            if PREV_CHAPTER_BTN.collidepoint(mpos):
                play_sfx("click")
                game_state = "suspects"
            elif NEXT_CHAPTER_BTN.collidepoint(mpos) and _all_suspects_interrogated():
                evaluate_chapter_progression()
                play_sfx("click")
                open_chapter(4)
            else:
                for i, btn in enumerate(GALLERY_CARD_BTNS):
                    if btn.collidepoint(mpos) or GALLERY_CARDS[i].collidepoint(mpos):
                        selected_suspect = i
                        selected_chat_msg_idx = None
                        chat_select_all = False
                        chat_scroll_offset = chat_scroll_offsets.get(i, 10**6)
                        play_sfx("click")
                        game_state = "interrogation_dialogue"
                        break

        elif game_state == "interrogation_dialogue":
            if CHAT_BACK_TO_BTN.collidepoint(mpos):
                chat_input_active = False
                chat_select_all = False
                play_sfx("click")
                game_state = "interrogation_select"
            elif _chat_copy_btn is not None and _chat_copy_btn.collidepoint(mpos):
                play_sfx("click")
                _copy_selected_or_latest_chat(chat_histories[selected_suspect], selected_chat_msg_idx)
            elif _chat_retry_btn is not None and _chat_retry_btn.collidepoint(mpos):
                if not chat_waiting and last_chat_question.get(selected_suspect):
                    play_sfx("click")
                    _submit_interrogation_question(last_chat_question[selected_suspect])
            elif _chat_scroll_latest_btn is not None and _chat_scroll_latest_btn.collidepoint(mpos):
                chat_scroll_offsets[selected_suspect] = 10**6
                chat_scroll_offset = 10**6
                play_sfx("click")
            elif _chat_scroll_track_rect is not None and _chat_scroll_track_rect.inflate(14, 6).collidepoint(mpos):
                dragging_chat_scroll = True
                if _chat_max_scroll > 0:
                    ratio = (mpos[1] - _chat_scroll_track_rect.y) / max(1, _chat_scroll_track_rect.height)
                    new_off = int(max(0.0, min(1.0, ratio)) * _chat_max_scroll)
                    chat_scroll_offsets[selected_suspect] = new_off
                    chat_scroll_offset = new_off
            elif CHAT_INPUT_BAR_RECT.collidepoint(mpos):
                chat_input_active = True
                chat_select_all = False
            elif CHAT_SEND_BTN.collidepoint(mpos):
                chat_input_active = False
                if chat_input.strip() and not chat_waiting:
                    play_sfx("click")
                    q_txt = chat_input.strip()
                    chat_input = ""
                    chat_cursor_pos = 0
                    chat_select_all = False
                    _submit_interrogation_question(q_txt)
            elif CHAT_PANEL_RECT.collidepoint(mpos):
                chat_input_active = False
                picked = None
                for rect, msg_idx, _msg_txt in reversed(_chat_bubble_hitboxes):
                    if rect.collidepoint(mpos):
                        picked = msg_idx
                        break
                selected_chat_msg_idx = (None if picked == selected_chat_msg_idx else picked)
                if picked is not None:
                    play_sfx("click")
            else:
                chat_input_active = False
                chat_select_all = False

        elif game_state == "robot_chat":
            if CHAT_BACK_TO_BTN.collidepoint(mpos):
                theory_chat_input_active = False
                theory_select_all = False
                play_sfx("click")
                game_state = robot_return_state if robot_return_state != "robot_chat" else "chapter_select"
            elif _chat_copy_btn is not None and _chat_copy_btn.collidepoint(mpos):
                play_sfx("click")
                _copy_selected_or_latest_chat(theory_chat_history, selected_theory_msg_idx)
            elif _chat_retry_btn is not None and _chat_retry_btn.collidepoint(mpos):
                if not theory_chat_waiting and last_theory_question and game_settings["ai_hints_enabled"]:
                    play_sfx("click")
                    _submit_theory_question(last_theory_question)
            elif _chat_scroll_latest_btn is not None and _chat_scroll_latest_btn.collidepoint(mpos):
                theory_chat_scroll_offset = 10**6
                play_sfx("click")
            elif _chat_scroll_track_rect is not None and _chat_scroll_track_rect.inflate(14, 6).collidepoint(mpos):
                dragging_chat_scroll = True
                if _chat_max_scroll > 0:
                    ratio = (mpos[1] - _chat_scroll_track_rect.y) / max(1, _chat_scroll_track_rect.height)
                    theory_chat_scroll_offset = int(max(0.0, min(1.0, ratio)) * _chat_max_scroll)
            elif CHAT_INPUT_BAR_RECT.collidepoint(mpos):
                theory_chat_input_active = True
                theory_select_all = False
            elif CHAT_SEND_BTN.collidepoint(mpos):
                theory_chat_input_active = False
                if theory_chat_input.strip() and not theory_chat_waiting and game_settings["ai_hints_enabled"]:
                    play_sfx("click")
                    question = theory_chat_input.strip()
                    theory_chat_input = ""
                    theory_cursor_pos = 0
                    theory_select_all = False
                    _submit_theory_question(question)
            elif CHAT_PANEL_RECT.collidepoint(mpos):
                theory_chat_input_active = False
                picked = None
                for rect, msg_idx, _msg_txt in reversed(_chat_bubble_hitboxes):
                    if rect.collidepoint(mpos):
                        picked = msg_idx
                        break
                selected_theory_msg_idx = (None if picked == selected_theory_msg_idx else picked)
                if picked is not None:
                    play_sfx("click")
            else:
                theory_chat_input_active = False
                theory_select_all = False

        elif game_state == "journal":
            _handle_mouse_journal(mpos)

        elif game_state == "accusation":
            if PREV_CHAPTER_BTN.collidepoint(mpos):
                play_sfx("click")
                game_state = "interrogation_select"
            elif VOTE_CONFIRM_BTN.collidepoint(mpos) and pending_vote_suspect is not None:
                accused_suspect = pending_vote_suspect
                current_case_voted = True
                if accused_suspect == CULPRIT_INDEX:
                    correct_accusations.add(accused_suspect)
                    play_sfx("clue")
                else:
                    wrong_accusations.add(accused_suspect)
                    play_sfx("error")
                new_story_error = ""
                game_state = "result"
            else:
                for i, card in enumerate(VOTE_CARDS):
                    if card.collidepoint(mpos):
                        pending_vote_suspect = i
                        play_sfx("click")
                        break

        elif game_state == "result":
            if PREV_CHAPTER_BTN.collidepoint(mpos):
                play_sfx("click")
                game_state = "interrogation_select"
            elif RESULT_END_CASE_BTN.collidepoint(mpos):
                completed_chapters.add(4)
                evaluate_chapter_progression()
                play_sfx("clue")
                game_state = "chapter_select"


def step_frame(dt):
    global assistant_reveal_chars, examine_scene_timer, profile_confirm_timer
    global story_book_opening, story_book_open, story_book_anim
    global crime_scene_image, crime_scene_source_size, new_story_error, pending_new_story, game_state
    global chat_waiting, chat_waiting_suspect, chat_wait_elapsed, chat_scroll_offset
    global theory_chat_waiting, theory_wait_elapsed, theory_chat_scroll_offset, theory_retry_available
    global loading_progress, loading_stage_elapsed, chat_copy_timer, chat_copy_feedback

    chars_per_sec = 25.0 + game_settings["dialogue_speed"] * 180.0
    if game_settings["dialogue_speed"] >= 0.98:
        chars_per_sec = 10000.0
    assistant_reveal_chars = min(10**6, assistant_reveal_chars + chars_per_sec * dt)
    for sid in suspect_reveal_chars:
        suspect_reveal_chars[sid] = min(10**6, suspect_reveal_chars[sid] + chars_per_sec * dt)

    if examine_scene_timer > 0.0:
        examine_scene_timer = max(0.0, examine_scene_timer - dt)

    if chat_copy_timer > 0.0:
        chat_copy_timer = max(0.0, chat_copy_timer - dt)
        if chat_copy_timer == 0.0:
            chat_copy_feedback = ""

    if chat_waiting:
        chat_wait_elapsed += dt
    else:
        chat_wait_elapsed = 0.0

    if theory_chat_waiting:
        theory_wait_elapsed += dt
    else:
        theory_wait_elapsed = 0.0

    if story_book_opening:
        story_book_anim = min(1.0, story_book_anim + dt / 0.55)
        if story_book_anim >= 1.0:
            story_book_opening = False
            story_book_open = True

    if profile_confirm_timer > 0.0:
        profile_confirm_timer = max(0.0, profile_confirm_timer - dt)
        if profile_confirm_timer == 0.0 and profile_confirm_locked and game_state == "profile_creation":
            proceed_after_identity_confirmation()

    if game_state == "loading":
        loading_stage_elapsed += dt
        if not case_generation_done:
            stage_floor, stage_ceil, _msg = LOADING_STAGE_BOUNDS.get(
                loading_stage_key, (0.02, 0.16, "Preparing the case...")
            )
            target = min(stage_ceil - 0.005, max(stage_floor, loading_target_progress))
            if loading_progress < target:
                delta = target - loading_progress
                rate = min(0.11, max(0.032, delta * 1.15))
                loading_progress = min(target, loading_progress + rate * dt)
            else:
                headroom = max(0.0, (stage_ceil - 0.004) - loading_progress)
                if headroom > 0.001:
                    crawl = max(0.0018, headroom * 0.045)
                    loading_progress = min(stage_ceil - 0.004, loading_progress + crawl * dt)
            loading_progress = min(0.97, loading_progress)
        elif pending_case is not None:
            if loading_progress < 1.0:
                sweep = min(1.0 - loading_progress, max(0.32, (1.0 - loading_progress) * 2.4) * dt)
                loading_progress = min(1.0, loading_progress + sweep)
            if loading_progress >= 1.0:
                if pending_scene_surface is not None:
                    crime_scene_image = pending_scene_surface
                    crime_scene_source_size = pending_scene_source_size
                else:
                    crime_scene_image, crime_scene_source_size = _load_scene_surface_with_meta(
                        pending_scene_image_path, case_data=pending_case
                    )
                was_next = pending_new_story
                reset_case(
                    new_case=pending_case,
                    new_story_book=pending_story_book,
                    suspect_paths=pending_suspect_image_paths,
                    story_image_paths=pending_story_image_paths,
                    increment_file=was_next,
                )
                game_state = "investigation"
        else:
            new_story_error = case_generation_error or "Case generation failed."
            was_next = pending_new_story
            pending_new_story = False
            game_state = "chapter_select" if was_next else "case_select"

    while not chat_result_queue.empty():
        reply_sid, result = chat_result_queue.get()
        if isinstance(result, dict):
            ai_reply = str(result.get("answer", "")).strip()
            trust_change = int(result.get("trust_change", 0))
            timed_out = bool(result.get("timed_out", False))
        else:
            ai_reply = str(result)
            trust_change = 0
            timed_out = False

        was_at_bottom = True
        if reply_sid == selected_suspect and game_state == "interrogation_dialogue":
            was_at_bottom = chat_scroll_offsets.get(reply_sid, 10**6) >= max(0, _chat_max_scroll - 36)

        chat_histories[reply_sid].append({"role": "assistant", "text": ai_reply})
        suspect_reveal_chars[reply_sid] = 0.0
        if was_at_bottom:
            chat_scroll_offsets[reply_sid] = 10**6
            if reply_sid == selected_suspect:
                chat_scroll_offset = 10**6
        chat_retry_available[reply_sid] = timed_out or _is_error_or_timeout_msg(ai_reply)
        if _is_valid_ai_reply(ai_reply) and 0 <= reply_sid < len(suspects):
            suspect_trust[reply_sid] = max(0, min(100, suspect_trust[reply_sid] + trust_change))
        chat_waiting = False
        chat_waiting_suspect = None
        _sync_interrogation_completion()
        evaluate_chapter_progression()

    while not theory_chat_queue.empty():
        ai_reply = theory_chat_queue.get()
        was_at_bottom = True
        if game_state == "robot_chat":
            was_at_bottom = theory_chat_scroll_offset >= max(0, _chat_max_scroll - 36)
        theory_chat_history.append({"role": "assistant", "text": ai_reply})
        assistant_reveal_chars = 0.0
        if was_at_bottom:
            theory_chat_scroll_offset = 10**6
        theory_retry_available = _is_error_or_timeout_msg(ai_reply)
        theory_chat_waiting = False


def render_frame():
    if game_state == "menu":
        draw_menu()
    elif game_state == "case_select":
        draw_case_select()
    elif game_state == "profile_creation":
        draw_profile_creation()
    elif game_state == "loading":
        draw_loading_screen()
    elif game_state == "investigation":
        draw_investigation()
    elif game_state == "chapter_select":
        draw_chapter_selection()
    elif game_state == "crime_scene":
        draw_crime_scene()
    elif game_state == "suspects":
        draw_suspects()
    elif game_state == "profile":
        draw_profile()
    elif game_state == "interrogation_select":
        draw_interrogation_select()
    elif game_state == "interrogation_dialogue":
        draw_interrogation_dialogue()
    elif game_state == "accusation":
        draw_accusation()
    elif game_state == "result":
        draw_result()
    elif game_state == "journal":
        draw_case_journal()
    elif game_state == "robot_chat":
        draw_robot_chat()

    if show_clues_panel:
        draw_clues_panel()
    elif show_options_panel:
        draw_options_panel()

    _present_screen_to_display()


def main():
    global game_state
    game_state = "menu"
    _ensure_clipboard()
    for _ in range(2):
        render_frame()
        pygame.event.pump()
    while running:
        dt = clock.tick(60) / 1000.0
        for event in pygame.event.get():
            handle_event(event)
        step_frame(dt)
        render_frame()
    pygame.quit()


render_frame()
pygame.event.pump()


if __name__ == "__main__":
    main()

