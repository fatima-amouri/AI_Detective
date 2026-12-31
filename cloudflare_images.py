"""Cloudflare Workers AI image generation (@cf/black-forest-labs/flux-1-schnell).

Reads credentials from environment variables (or local .env without overriding):
- CLOUDFLARE_ACCOUNT_ID / CF_ACCOUNT_ID
- CLOUDFLARE_API_TOKEN / CF_API_TOKEN
- Optional CLOUDFLARE_IMAGE_MODEL

Failures return None so callers fall back to verified local assets.
"""

import base64
import os
import threading
import time

try:
    import requests
except ImportError:
    requests = None

DEFAULT_CF_IMAGE_MODEL = "@cf/black-forest-labs/flux-1-schnell"
_DEFAULT_SCENE_PROMPT = (
    "Dark atmospheric detective noir room interior with warm lamp lighting."
)
_cf_state_lock = threading.Lock()
_cf_quota_exhausted = False
_cf_disabled_until = 0.0
_cf_disable_reason = ""
_cf_logged_disable = False


def is_cf_available():
    if requests is None:
        return False
    account_id, api_token, _model = _get_cf_credentials()
    if not account_id or not api_token:
        return False
    with _cf_state_lock:
        if _cf_quota_exhausted:
            return False
        if _cf_disabled_until > 0.0 and time.monotonic() < _cf_disabled_until:
            return False
    return True


def reset_cf_availability():
    global _cf_quota_exhausted, _cf_disabled_until, _cf_disable_reason, _cf_logged_disable
    with _cf_state_lock:
        _cf_quota_exhausted = False
        _cf_disabled_until = 0.0
        _cf_disable_reason = ""
        _cf_logged_disable = False


def get_cf_status_reason():
    with _cf_state_lock:
        return _cf_disable_reason


def _is_permanent_or_quota_cf_error(status_code, err_detail=""):
    if status_code in (401, 403, 429):
        return True
    lowered = str(err_detail or "").lower()
    return any(
        tok in lowered
        for tok in (
            "quota",
            "rate limit",
            "ratelimit",
            "exceeded",
            "insufficient",
            "daily limit",
            "neuron",
            "billing",
            "unauthorized",
            "authentication",
            "invalid token",
            "forbidden",
        )
    )


def _mark_cf_unavailable(status_code, err_detail=""):
    global _cf_quota_exhausted, _cf_disabled_until, _cf_disable_reason, _cf_logged_disable
    reason = f"HTTP {status_code}: {err_detail}".strip(": ")
    should_log = False
    with _cf_state_lock:
        _cf_quota_exhausted = True
        _cf_disabled_until = time.monotonic() + 3600.0
        _cf_disable_reason = reason
        if not _cf_logged_disable:
            _cf_logged_disable = True
            should_log = True
    if should_log:
        print(f"Cloudflare image API disabled for this session ({reason}); using local fallbacks.")


def _load_local_dotenv():
    for candidate in (
        os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"),
        os.path.join(os.getcwd(), ".env"),
    ):
        if not os.path.isfile(candidate):
            continue
        try:
            with open(candidate, "r", encoding="utf-8") as f:
                for raw_line in f:
                    line = raw_line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    key, val = line.split("=", 1)
                    key = key.strip()
                    val = val.strip().strip('"').strip("'")
                    if key and val and key not in os.environ:
                        os.environ[key] = val
        except OSError:
            pass
        break


_load_local_dotenv()


def _get_cf_credentials():
    account_id = (
        os.getenv("CLOUDFLARE_ACCOUNT_ID")
        or os.getenv("CF_ACCOUNT_ID")
        or ""
    ).strip()
    api_token = (
        os.getenv("CLOUDFLARE_API_TOKEN")
        or os.getenv("CF_API_TOKEN")
        or ""
    ).strip()
    model = (
        os.getenv("CLOUDFLARE_IMAGE_MODEL")
        or DEFAULT_CF_IMAGE_MODEL
    ).strip()
    return account_id, api_token, model


def _detect_image_extension(data):
    """Return canonical file extension for PNG, JPEG, or WebP payloads, else None."""
    if not data or len(data) < 256:
        return None
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if data[:2] == b"\xff\xd8":
        return ".jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    return None


def _sanitize_prompt(prompt):
    cleaned = " ".join(str(prompt or "").split()).strip()
    if len(cleaned) > 1900:
        cleaned = cleaned[:1900].rsplit(" ", 1)[0].strip()
    return cleaned


def _build_cf_payload(model, prompt, num_steps, width=None, height=None):
    clamped_steps = max(1, min(8, int(num_steps)))
    clean_prompt = _sanitize_prompt(prompt) or _DEFAULT_SCENE_PROMPT
    if "flux" in (model or "").lower():
        payload = {"prompt": clean_prompt, "steps": clamped_steps}
        if width and height:
            payload["width"] = int(width)
            payload["height"] = int(height)
        return payload
    return {"prompt": clean_prompt, "num_steps": clamped_steps}


def _extract_error_summary(resp):
    try:
        body = resp.json()
        if isinstance(body, dict):
            return str(body.get("errors") or body)[:400]
    except Exception:
        pass
    try:
        return (resp.text or "")[:400]
    except Exception:
        return "Unreadable error body"


def _post_cf_request(url, headers, payload, timeout):
    return requests.post(url, headers=headers, json=payload, timeout=timeout)


def _retry_payload_for_400(payload, err_detail):
    lowered = err_detail.lower()
    if ("width" in payload or "height" in payload) and any(
        tok in lowered for tok in ("width", "height", "dimension", "aspect", "unexpected")
    ):
        stripped = {k: v for k, v in payload.items() if k not in ("width", "height")}
        return stripped
    if "num_steps" in payload and ("steps" in lowered or "num_steps" in lowered):
        return {"prompt": payload["prompt"], "steps": payload["num_steps"]}
    if "steps" in payload and ("num_steps" in lowered or "unexpected" in lowered):
        return {"prompt": payload["prompt"]}
    return None


def _decode_cf_image_bytes(resp):
    ctype = (resp.headers.get("Content-Type") or "").lower()
    if "application/json" not in ctype and resp.content[:1] != b"{":
        return resp.content

    body = resp.json()
    if isinstance(body, dict) and body.get("success") is False:
        print(f"Cloudflare image API reported failure: {str(body.get('errors', body))[:400]}")
        return None

    result = (body.get("result") or {}) if isinstance(body, dict) else {}
    b64 = result.get("image") or result.get("b64_json")
    if not isinstance(b64, str) or not b64.strip():
        return None
    if "," in b64 and b64.lstrip().startswith("data:image/"):
        b64 = b64.split(",", 1)[1]
    return base64.b64decode(b64.strip())


def _write_atomic_image(output_path, detected_ext, img_bytes):
    stem, _cur_ext = os.path.splitext(output_path)
    final_path = f"{stem}{detected_ext}" if stem else output_path
    parent = os.path.dirname(final_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp_path = f"{final_path}.tmp"
    with open(tmp_path, "wb") as f:
        f.write(img_bytes)
    os.replace(tmp_path, final_path)
    return final_path


def _generate_cf_image(prompt, output_path, num_steps=4, timeout=45, width=None, height=None):
    if not is_cf_available():
        return None
    account_id, api_token, model = _get_cf_credentials()
    if not account_id or not api_token:
        return None

    url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{model}"
    headers = {
        "Authorization": f"Bearer {api_token}",
        "Content-Type": "application/json",
    }
    payload = _build_cf_payload(model, prompt, num_steps, width=width, height=height)

    try:
        resp = _post_cf_request(url, headers, payload, timeout)
        if resp.status_code == 400:
            err_detail = _extract_error_summary(resp)
            if _is_permanent_or_quota_cf_error(resp.status_code, err_detail):
                _mark_cf_unavailable(resp.status_code, err_detail)
                return None
            print(f"Cloudflare image API HTTP 400 for model '{model}': {err_detail}")
            retry_payload = _retry_payload_for_400(payload, err_detail)
            if retry_payload is None:
                return None
            resp = _post_cf_request(url, headers, retry_payload, timeout)
            if resp.status_code != 200:
                retry_detail = _extract_error_summary(resp)
                if _is_permanent_or_quota_cf_error(resp.status_code, retry_detail):
                    _mark_cf_unavailable(resp.status_code, retry_detail)
                    return None
                print(f"Cloudflare image retry HTTP {resp.status_code}: {retry_detail}")
                return None
        elif resp.status_code != 200:
            err_detail = _extract_error_summary(resp)
            if _is_permanent_or_quota_cf_error(resp.status_code, err_detail):
                _mark_cf_unavailable(resp.status_code, err_detail)
                return None
            print(f"Cloudflare image API status {resp.status_code}: {err_detail}")
            return None

        img_bytes = _decode_cf_image_bytes(resp)
        detected_ext = _detect_image_extension(img_bytes)
        if not detected_ext:
            print("Cloudflare returned invalid or empty image payload.")
            return None

        return _write_atomic_image(output_path, detected_ext, img_bytes)
    except Exception as exc:
        print(f"Cloudflare image generation failed: {exc}")
        return None


def _spatial_phrase_for_coords(x, y):
    horiz = "far-left" if x < 0.27 else ("left-center" if x < 0.46 else ("center-right" if x < 0.68 else "far-right"))
    vert = "upper-mid" if y < 0.46 else ("lower-middle height" if y < 0.67 else "lower foreground")
    return f"{vert} {horiz}"


def _anchor_phrase_for_clue(clue):
    clue = clue or {}
    cname = str(clue.get("clue_name") or clue.get("name") or "clue object").strip()
    anchor_name = str(clue.get("furniture") or clue.get("anchor_name") or "").strip()
    spatial_hint = str(clue.get("spatial_hint") or "").strip()
    expected = str(
        clue.get("visual_description") or clue.get("expected_visible_object") or cname
    ).strip()
    if expected.lower().startswith(cname.lower()):
        obj_desc = expected
    else:
        obj_desc = f"{cname}: {expected}"
    x = clue.get("x")
    y = clue.get("y")
    if isinstance(x, (int, float)) and isinstance(y, (int, float)):
        nx, ny = float(x), float(y)
        pos = clue.get("placement_region") or _spatial_phrase_for_coords(nx, ny)
        spot_desc = spatial_hint or anchor_name or pos
        return f"{pos} ({spot_desc}, {int(round(nx * 100))}% x {int(round(ny * 100))}%): realistic {obj_desc}"
    zone = str(clue.get("zone", "")).strip()
    fallback = {
        "left_desk": f"far-left lower-mid wooden surface: realistic {obj_desc}",
        "window_side": f"left-center lower-mid below window: realistic {obj_desc}",
        "center_floor": f"center lower foreground: realistic {obj_desc}",
        "right_cabinet": f"far-right lower-mid cabinet: realistic {obj_desc}",
    }
    return fallback.get(zone, f"realistic {obj_desc}")


def build_scene_prompt(case_data, room_template=None, emphasize_anchors=None):
    if not isinstance(case_data, dict):
        return _DEFAULT_SCENE_PROMPT
    scene_layout = case_data.get("scene_layout") if isinstance(case_data.get("scene_layout"), dict) else {}
    env_text = str(scene_layout.get("environment") or case_data.get("scene_description") or "").strip()
    tmpl_layout = str((room_template or {}).get("furniture_layout", "")).strip()
    room_label = str(scene_layout.get("room_label") or case_data.get("room_label") or "").strip()

    if env_text and tmpl_layout and tmpl_layout.lower() not in env_text.lower():
        base_room = f"{room_label + ': ' if room_label else ''}{env_text} Room layout: {tmpl_layout}"
    else:
        base_room = env_text or tmpl_layout or "Wide-angle dimly lit classic manor interior at night with warm lamps."
    layout_objects = scene_layout.get("objects") if isinstance(scene_layout.get("objects"), list) else None
    clues = case_data.get("clues", [])[:4]
    items_for_prompt = layout_objects[:4] if layout_objects else clues
    placements = "; ".join(_anchor_phrase_for_clue(item) for item in items_for_prompt)
    missing_set = {str(x).strip().lower() for x in (emphasize_anchors or []) if str(x).strip()}
    boost = ""
    if missing_set:
        boosted = []
        for c in clues:
            keys = {
                str(c.get("anchor_id") or "").strip().lower(),
                str(c.get("clue_name") or "").strip().lower(),
                str(c.get("name") or "").strip().lower(),
            }
            if not (keys & missing_set):
                continue
            cname = str(c.get("clue_name") or c.get("name") or "").strip()
            obj_desc = c.get("expected_visible_object") or c.get("visual_description") or cname
            spot = c.get("anchor_name") or c.get("furniture") or c.get("spatial_hint") or "its assigned spot"
            cx, cy = c.get("x"), c.get("y")
            if isinstance(cx, (int, float)) and isinstance(cy, (int, float)):
                boosted.append(f"{cname} ({obj_desc}) at {spot} ({_spatial_phrase_for_coords(float(cx), float(cy))})")
            else:
                boosted.append(f"{cname} ({obj_desc}) at {spot}")
        if boosted:
            boost = (
                " CRITICAL RETRY FIX: Ensure unobstructed, crisp, well-lit, recognizable: "
                + "; ".join(boosted)
                + "."
            )
    tail = (
        " Keep every clue object sharp, realistic, horizontally separated, uncovered, lit by warm lamp pools against navy-charcoal shadows."
        " Strictly NO text, NO words, NO numbers, NO circles, NO UI overlays, NO watermarks."
    )
    prefix = (
        "Photorealistic dark detective noir straight-on wide-angle interior, camera slightly angled downward so table tops, low window sills, center floor, and right furniture sit clearly in lower half. "
        f"{base_room} Four distinct separated physical clue objects clearly visible: {placements}."
    )
    if boost:
        max_prefix = max(400, 1895 - len(boost) - len(tail))
        if len(prefix) > max_prefix:
            prefix = prefix[:max_prefix].rsplit(" ", 1)[0].rstrip(",;:") + "."
    return _sanitize_prompt(f"{prefix}{boost}{tail}")


def generate_scene_image(case_data, output_path, room_template=None, emphasize_anchors=None):
    if not isinstance(case_data, dict) or not is_cf_available():
        return None
    prompt = build_scene_prompt(case_data, room_template=room_template, emphasize_anchors=emphasize_anchors)
    return _generate_cf_image(prompt, output_path, num_steps=4, width=1024, height=768)


def generate_suspect_image(suspect_data, output_path):
    if not isinstance(suspect_data, dict) or not is_cf_available():
        return None
    gender = suspect_data.get("gender", "person")
    age = suspect_data.get("age", 35)
    role = suspect_data.get("role", "suspect")
    appearance = suspect_data.get("appearance", "expressive eyes, tailored look")
    clothing = suspect_data.get("clothing", "formal evening attire")

    prompt = (
        f"Realistic cinematic character portrait of a {age}-year-old {gender}, {role}. "
        f"Appearance: {appearance}. Wearing {clothing}. "
        "Head-and-shoulders framing looking toward camera, dark moody rainy office bokeh backdrop, "
        "soft warm rim light, detective mystery character art. "
        "Strictly NO text, NO labels, NO frames, NO watermarks."
    )
    return _generate_cf_image(prompt, output_path, num_steps=4)


def _describe_suspect_for_prompt(suspect, index):
    if not isinstance(suspect, dict):
        return f"Person {index + 1}"
    name = str(suspect.get("name", f"Suspect {index + 1}")).strip()
    age = suspect.get("age", 35)
    gender = str(suspect.get("gender", "person")).strip()
    role = str(suspect.get("role", "associate")).strip()
    appearance = str(suspect.get("appearance", "distinctive features")).strip()
    clothing = str(suspect.get("clothing", "tailored evening attire")).strip()
    return (
        f"{index + 1}) {name}, a {age}-year-old {gender} ({role}), "
        f"{appearance}, wearing {clothing}"
    )


def build_story_page_prompt(case_data, page_index, page_obj=None):
    """Build a dedicated, visual prompt matching one of the 4 Story Book pages."""
    case_data = case_data if isinstance(case_data, dict) else {}
    idx = max(0, min(3, int(page_index)))
    title = str(case_data.get("title", "Mystery Case")).strip()
    category = str(case_data.get("category", "mystery")).replace("_", " ").strip()
    victim = str(case_data.get("victim", "a person connected to the estate")).strip()
    scene_desc = str(case_data.get("scene_description", "")).strip()
    if not scene_desc:
        scene_desc = "a dimly lit classic manor interior at night with warm lamps and rain outside"

    heading = str((page_obj or {}).get("heading", "")).strip()
    para_text = " ".join(str((page_obj or {}).get("text", "")).split()).strip()
    if not para_text:
        para_text = " ".join(str(case_data.get("description", "")).split()).strip()

    clues = case_data.get("clues", [])[:4]
    clue_phrases = []
    for c in clues:
        if isinstance(c, dict):
            cname = str(c.get("name", "")).strip()
            cdesc = c.get("description", "")
            if isinstance(cdesc, list):
                cdesc = " ".join(str(x) for x in cdesc[:1])
            cdesc = str(cdesc).strip()
            if cname and cdesc:
                clue_phrases.append(f"{cname} ({cdesc[:75]})")
            elif cname:
                clue_phrases.append(cname)
    clue_brief = "; ".join(clue_phrases) if clue_phrases else "subtle physical clues left at the scene"

    suspects = case_data.get("suspects", [])[:3]
    suspect_count = len(suspects) if suspects else 3
    suspects_desc = "; ".join(_describe_suspect_for_prompt(s, i) for i, s in enumerate(suspects))

    style_directive = (
        "Dark cinematic detective-noir painterly illustration, cohesive chiaroscuro lighting, "
        "warm amber lamp pools against deep navy-charcoal shadows, rainy midnight mood, painterly realism. "
        "Strictly NO text, NO words, NO letters, NO captions, NO watermarks, NO logos, NO page numbers, NO book borders."
    )

    if idx == 0:
        subject = (
            f"Story Book Page 1 ({heading or 'WHAT HAPPENED?'}) for '{title}' ({category} mystery). "
            f"Depict the incident and discovery involving {victim} inside {scene_desc}. "
            f"Illustrate this narrative moment: {para_text[:460]}. "
            "Dramatic moody composition conveying shock, tension, and the immediate aftermath."
        )
    elif idx == 1:
        subject = (
            f"Story Book Page 2 ({heading or 'TIMELINE & STRANGE SCENE'}) inside {scene_desc}. "
            f"Focus on the room layout and strange physical details mentioned: {para_text[:400]}. "
            f"Include subtle visual hints of key objects: {clue_brief}. "
            "Atmospheric close-mid room view showing undisturbed evidence and eerie evening stillness."
        )
    elif idx == 2:
        subject = (
            f"Story Book Page 3 ({heading or 'THE PEOPLE PRESENT'}) inside {scene_desc}. "
            f"Group portrait tableau showing EXACTLY {suspect_count} distinct people standing together: "
            f"{suspects_desc}. "
            f"Context: {para_text[:320]}. "
            f"CRITICAL: Show ONLY these exact {suspect_count} suspects matching their ages, genders, features, and clothing; "
            "do NOT invent or add any extra background figures or bystanders."
        )
    else:
        subject = (
            f"Story Book Page 4 ({heading or 'THE INVESTIGATION BEGINS'}) inside {scene_desc}. "
            "Show a lone detective in a dark trench coat and tailored suit beginning the investigation, "
            "leaning slightly toward a desk/table lit by a warm brass lamp and subtle flashlight beam illuminating scattered clues. "
            f"Context: {para_text[:400]}. "
            "Focused, mysterious, resolute noir atmosphere."
        )

    return _sanitize_prompt(f"{subject} {style_directive}")


def generate_story_page_image(case_data, page_index, page_obj, output_path, retries=1):
    if not isinstance(case_data, dict) or not is_cf_available():
        return None
    prompt = build_story_page_prompt(case_data, page_index, page_obj)
    attempts = max(1, 1 + int(retries))
    for attempt in range(attempts):
        if not is_cf_available():
            break
        result = _generate_cf_image(prompt, output_path, num_steps=4)
        if result:
            return result
        if not is_cf_available():
            break
        if attempt + 1 < attempts:
            print(f"Retrying Cloudflare story page {page_index + 1} illustration...")
    return None


def generate_story_image(case_data, output_path):
    return generate_story_page_image(case_data, 0, None, output_path, retries=0)