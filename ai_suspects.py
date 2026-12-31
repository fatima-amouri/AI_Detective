"""Gemini-backed case generation, story book intro, suspect interrogation,
and case-aware AI Assistant logic for AI Detective.

API Keys are read strictly from environment variables (GEMINI_API_KEY).
"""

import json
import math
import os
import random
import re
import threading
from collections import Counter

try:
    from google import genai
except ImportError:
    genai = None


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

MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
GEMINI_TIMEOUT_MS = int(os.getenv("GEMINI_TIMEOUT_MS", "45000"))

API_KEY = os.getenv("GEMINI_API_KEY")
if genai is not None and API_KEY:
    try:
        _client = genai.Client(api_key=API_KEY, http_options={"timeout": GEMINI_TIMEOUT_MS})
    except TypeError:
        _client = genai.Client(api_key=API_KEY)
else:
    _client = None

_lock = threading.Lock()
_chat_epoch = 0

SCENE_SAFE_BOUNDS = {"min_x": 0.10, "max_x": 0.88, "min_y": 0.45, "max_y": 0.82}

ROOM_TEMPLATES = {
    "study_room": {
        "room_type": "study_room",
        "room_label": "Private Study",
        "furniture_layout": (
            "Wide-angle noir interior of a classic manor study at night: a heavy oak writing desk on the left foreground, "
            "a tall rain-streaked arched window above a low oak window bench in the left-center wall, a patterned Persian rug with a low side table "
            "in the center foreground, and a walnut bookcase cabinet with an accessible lower shelf against the right wall."
        ),
        "safe_bounds": dict(SCENE_SAFE_BOUNDS),
        "anchors": [
            {
                "anchor_id": "study_left_desk",
                "anchor_name": "Left Oak Writing Desk",
                "x": 0.18,
                "y": 0.68,
                "hotspot_radius": 0.085,
                "expected_visible_object": "small tray, broken cup, ledger, or document resting on the left oak desk",
                "spatial_hint": "on top of the oak writing desk in the lower-left foreground",
                "legacy_zone": "left_desk",
            },
            {
                "anchor_id": "study_window_sill",
                "anchor_name": "Left-Center Window Bench",
                "x": 0.36,
                "y": 0.60,
                "hotspot_radius": 0.080,
                "expected_visible_object": "smudge, unlatched lock, or small clue on the low sill bench below the left-center window",
                "spatial_hint": "on the low oak window bench directly below the arched window in the left-center",
                "legacy_zone": "window_side",
            },
            {
                "anchor_id": "study_center_rug",
                "anchor_name": "Center Persian Rug & Table",
                "x": 0.57,
                "y": 0.76,
                "hotspot_radius": 0.085,
                "expected_visible_object": "dropped object, paper draft, or metallic clue on the center rug",
                "spatial_hint": "in plain view on the center Persian rug or low center table in the lower foreground",
                "legacy_zone": "center_floor",
            },
            {
                "anchor_id": "study_right_cabinet",
                "anchor_name": "Right Walnut Cabinet",
                "x": 0.80,
                "y": 0.63,
                "hotspot_radius": 0.085,
                "expected_visible_object": "vial, key, notice, or folder on the lower shelf of the right walnut cabinet",
                "spatial_hint": "resting visibly on the lower open shelf of the walnut cabinet on the right side",
                "legacy_zone": "right_cabinet",
            },
        ],
    },
    "bedroom": {
        "room_type": "bedroom",
        "room_label": "Master Bedroom",
        "furniture_layout": (
            "Wide-angle noir interior of a wealthy manor bedroom at night: a wooden vanity desk with warm lamp on the left foreground, "
            "a tall draped rain-streaked window reaching down toward a low floor ledge in the left-center wall, a woven rug in the center foreground beside a dark tufted bed, "
            "and a wooden bedside nightstand on the right."
        ),
        "safe_bounds": dict(SCENE_SAFE_BOUNDS),
        "anchors": [
            {
                "anchor_id": "bedroom_vanity",
                "anchor_name": "Left Wooden Vanity Desk",
                "x": 0.18,
                "y": 0.67,
                "hotspot_radius": 0.085,
                "expected_visible_object": "open jewelry box, case, or personal item on the left vanity surface",
                "spatial_hint": "under the warm lamp on top of the wooden vanity desk on the left",
                "legacy_zone": "left_desk",
            },
            {
                "anchor_id": "bedroom_window",
                "anchor_name": "Left-Center Window Floor",
                "x": 0.36,
                "y": 0.59,
                "hotspot_radius": 0.080,
                "expected_visible_object": "shattered crystal shards or marks on the floor below the tall bedroom window",
                "spatial_hint": "on the floor and low sill directly below the tall curtained window in the left-center",
                "legacy_zone": "window_side",
            },
            {
                "anchor_id": "bedroom_rug",
                "anchor_name": "Center Bedroom Rug",
                "x": 0.57,
                "y": 0.76,
                "hotspot_radius": 0.085,
                "expected_visible_object": "muddy shoe prints or dropped clue across the center rug",
                "spatial_hint": "clearly visible across the center patterned rug in the lower foreground",
                "legacy_zone": "center_floor",
            },
            {
                "anchor_id": "bedroom_nightstand",
                "anchor_name": "Right Bedside Nightstand",
                "x": 0.80,
                "y": 0.65,
                "hotspot_radius": 0.085,
                "expected_visible_object": "folded note, key, or personal clue on the right bedside nightstand",
                "spatial_hint": "visibly resting on top of the wooden bedside nightstand on the right",
                "legacy_zone": "right_cabinet",
            },
        ],
    },
    "kitchen": {
        "room_type": "kitchen",
        "room_label": "Estate Kitchen",
        "furniture_layout": (
            "Wide-angle noir interior of an estate kitchen at night: a wooden butcher-block prep counter on the left foreground, "
            "a rain-streaked pantry window above a low sill counter in the left-center wall, a slate floor beside a central island table in the center foreground, "
            "and a dark wooden china hutch cabinet on the right."
        ),
        "safe_bounds": dict(SCENE_SAFE_BOUNDS),
        "anchors": [
            {
                "anchor_id": "kitchen_counter",
                "anchor_name": "Left Prep Counter",
                "x": 0.18,
                "y": 0.66,
                "hotspot_radius": 0.085,
                "expected_visible_object": "cup, knife, or recipe paper on the left butcher-block counter",
                "spatial_hint": "clearly visible on top of the left wooden prep counter",
                "legacy_zone": "left_desk",
            },
            {
                "anchor_id": "kitchen_window",
                "anchor_name": "Left-Center Pantry Window Ledge",
                "x": 0.36,
                "y": 0.58,
                "hotspot_radius": 0.080,
                "expected_visible_object": "unlatched latch, rag, or smudge on the low ledge below the pantry window",
                "spatial_hint": "on the low counter ledge directly below the left-center pantry window",
                "legacy_zone": "window_side",
            },
            {
                "anchor_id": "kitchen_island",
                "anchor_name": "Center Island & Slate Floor",
                "x": 0.57,
                "y": 0.75,
                "hotspot_radius": 0.085,
                "expected_visible_object": "dropped tool, stain, or footprints at the center island",
                "spatial_hint": "on the lower edge of the center island or slate floor in the lower foreground",
                "legacy_zone": "center_floor",
            },
            {
                "anchor_id": "kitchen_hutch",
                "anchor_name": "Right China Hutch",
                "x": 0.80,
                "y": 0.63,
                "hotspot_radius": 0.085,
                "expected_visible_object": "jar, bottle, or key resting on the lower counter of the right hutch",
                "spatial_hint": "visibly placed on the lower counter shelf of the wooden hutch on the right",
                "legacy_zone": "right_cabinet",
            },
        ],
    },
    "living_room": {
        "room_type": "living_room",
        "room_label": "Manor Living Room",
        "furniture_layout": (
            "Wide-angle noir interior of a manor living room at night: a leather armchair and wooden side table on the left foreground, "
            "a tall bay window with a low cushioned window seat in the left-center wall, a low mahogany coffee table on a Persian rug in the center, "
            "and a carved fireplace mantel sideboard on the right."
        ),
        "safe_bounds": dict(SCENE_SAFE_BOUNDS),
        "anchors": [
            {
                "anchor_id": "living_side_table",
                "anchor_name": "Left Armchair Side Table",
                "x": 0.18,
                "y": 0.68,
                "hotspot_radius": 0.085,
                "expected_visible_object": "glass, letter, or ashtray on the left armchair side table",
                "spatial_hint": "under the soft lamp on the wooden side table in the lower-left foreground",
                "legacy_zone": "left_desk",
            },
            {
                "anchor_id": "living_bay_window",
                "anchor_name": "Left-Center Bay Window Seat",
                "x": 0.36,
                "y": 0.59,
                "hotspot_radius": 0.080,
                "expected_visible_object": "disturbed curtain, broken latch, or mark on the low bay window seat",
                "spatial_hint": "on the low window seat directly beneath the tall bay window in the left-center",
                "legacy_zone": "window_side",
            },
            {
                "anchor_id": "living_coffee_table",
                "anchor_name": "Center Coffee Table & Rug",
                "x": 0.57,
                "y": 0.75,
                "hotspot_radius": 0.085,
                "expected_visible_object": "dropped heirloom, envelope, or smudge on the center coffee table",
                "spatial_hint": "resting visibly on the mahogany coffee table and center rug in the lower foreground",
                "legacy_zone": "center_floor",
            },
            {
                "anchor_id": "living_mantel",
                "anchor_name": "Right Mantel Sideboard",
                "x": 0.80,
                "y": 0.62,
                "hotspot_radius": 0.085,
                "expected_visible_object": "key, ornament, or scorched note on the right sideboard shelf",
                "spatial_hint": "resting visibly on the lower sideboard shelf beside the right fireplace mantel",
                "legacy_zone": "right_cabinet",
            },
        ],
    },
    "office": {
        "room_type": "office",
        "room_label": "Private Office",
        "furniture_layout": (
            "Wide-angle noir interior of a private executive gallery office at night: a wooden drafting table on the left foreground, "
            "a low window desk under a glass-paned window in the left-center wall, a central oak desk with an open ledger in the lower center, "
            "and a dark filing cabinet with a paper shredder on the right."
        ),
        "safe_bounds": dict(SCENE_SAFE_BOUNDS),
        "anchors": [
            {
                "anchor_id": "office_drafting_table",
                "anchor_name": "Left Drafting Table",
                "x": 0.18,
                "y": 0.67,
                "hotspot_radius": 0.085,
                "expected_visible_object": "forged certificate or sealed document on the left drafting table",
                "spatial_hint": "spread out visibly on top of the left drafting table",
                "legacy_zone": "left_desk",
            },
            {
                "anchor_id": "office_window",
                "anchor_name": "Left-Center Window Desk",
                "x": 0.36,
                "y": 0.59,
                "hotspot_radius": 0.080,
                "expected_visible_object": "security stamp pad or device on the low left-center window desk",
                "spatial_hint": "on the low desk directly below the dark glass window in the left-center",
                "legacy_zone": "window_side",
            },
            {
                "anchor_id": "office_center_desk",
                "anchor_name": "Center Executive Desk",
                "x": 0.57,
                "y": 0.74,
                "hotspot_radius": 0.085,
                "expected_visible_object": "open cash book or bank slip on the center executive desk",
                "spatial_hint": "open in the center foreground on the main office desk",
                "legacy_zone": "center_floor",
            },
            {
                "anchor_id": "office_filing_cabinet",
                "anchor_name": "Right Filing Cabinet",
                "x": 0.80,
                "y": 0.64,
                "hotspot_radius": 0.085,
                "expected_visible_object": "shredded paper strips or drawer key by the right filing cabinet",
                "spatial_hint": "spilling visibly beside the lower filing cabinet and shredder on the right",
                "legacy_zone": "right_cabinet",
            },
        ],
    },
    "hallway": {
        "room_type": "hallway",
        "room_label": "Corridor Hallway",
        "furniture_layout": (
            "Wide-angle noir interior of a dimly lit backstage or manor hallway at night: a narrow wooden console table on the left foreground, "
            "a low wood wainscot wall ledge in the left-center wall, a long patterned runner carpet down the center floor, "
            "and a wall keycard dock cabinet on the right."
        ),
        "safe_bounds": dict(SCENE_SAFE_BOUNDS),
        "anchors": [
            {
                "anchor_id": "hallway_console",
                "anchor_name": "Left Console Table",
                "x": 0.18,
                "y": 0.67,
                "hotspot_radius": 0.085,
                "expected_visible_object": "torn memo, ticket, or case tray on the left console table",
                "spatial_hint": "resting visibly on top of the narrow console table on the left",
                "legacy_zone": "left_desk",
            },
            {
                "anchor_id": "hallway_wall_panel",
                "anchor_name": "Left-Center Wall Ledge",
                "x": 0.36,
                "y": 0.58,
                "hotspot_radius": 0.080,
                "expected_visible_object": "unplugged cable or wall sconce clue on the low left-center wall ledge",
                "spatial_hint": "hanging clearly along the lower wainscot wall ledge in the left-center",
                "legacy_zone": "window_side",
            },
            {
                "anchor_id": "hallway_runner",
                "anchor_name": "Center Hallway Runner",
                "x": 0.57,
                "y": 0.76,
                "hotspot_radius": 0.085,
                "expected_visible_object": "dropped silver locket or track marks on the center runner rug",
                "spatial_hint": "lying visibly on the patterned center runner carpet in the foreground",
                "legacy_zone": "center_floor",
            },
            {
                "anchor_id": "hallway_key_dock",
                "anchor_name": "Right Security Key Cabinet",
                "x": 0.80,
                "y": 0.62,
                "hotspot_radius": 0.085,
                "expected_visible_object": "keycard reader or open key dock on the lower right hallway cabinet",
                "spatial_hint": "mounted visibly on the lower section of the right hallway wall cabinet",
                "legacy_zone": "right_cabinet",
            },
        ],
    },
}

ROOM_ORDER = tuple(ROOM_TEMPLATES.keys())

SCENE_ZONE_PRESETS = {
    "left_desk":     (0.10, 0.58, 0.16, 0.20),
    "window_side":   (0.28, 0.50, 0.16, 0.20),
    "center_floor":  (0.49, 0.66, 0.16, 0.20),
    "right_cabinet": (0.72, 0.54, 0.16, 0.20),
}
ZONE_ORDER = ("left_desk", "window_side", "center_floor", "right_cabinet")


def get_room_template(room_type):
    cleaned = str(room_type or "").strip().lower()
    if cleaned in ROOM_TEMPLATES:
        return ROOM_TEMPLATES[cleaned]
    return ROOM_TEMPLATES["study_room"]


def _spatial_region_label(x, y):
    horiz = "far-left" if x < 0.27 else ("left-center" if x < 0.46 else ("center" if x < 0.68 else "right"))
    vert = "upper" if y < 0.46 else ("lower-mid" if y < 0.67 else "lower foreground")
    return f"{vert} {horiz}"


def _anchor_to_hotspot_box(anchor):
    r = float(anchor.get("hotspot_radius", 0.085))
    cx = float(anchor.get("x", 0.5))
    cy = float(anchor.get("y", 0.5))
    nx = max(0.03, min(0.95 - 2 * r, cx - r))
    ny = max(0.08, min(0.94 - 2.1 * r, cy - r * 1.05))
    return [round(nx, 4), round(ny, 4), round(r * 2.0, 4), round(r * 2.1, 4)]


CASE_CATEGORY_LABELS = {
    "theft": "Theft",
    "murder": "Murder",
    "arson": "Arson",
    "missing_person": "Missing Person",
    "blackmail": "Blackmail",
    "fraud": "Fraud",
}


MEANINGFUL_TURNS_REQUIRED = 1

def _new_suspect_interrogation_state():
    return {
        "meaningful_turns": 0,
        "asked_normalized": [],
        "statements": [],
        "contradictions": [],
        "asked_topics": [],
        "topic_counts": {},
        "last_topic": None,
        "last_entity": None,
        "confronted_clues": [],
        "pressure_level": 0,
        "recent_replies": [],
    }


_chat_history = {0: [], 1: [], 2: []}
_interrogation_state = {
    0: _new_suspect_interrogation_state(),
    1: _new_suspect_interrogation_state(),
    2: _new_suspect_interrogation_state(),
}


def reset_suspect_chats():
    """Clear internal suspect dialogue & interrogation progress when a new case begins."""
    global _chat_epoch
    with _lock:
        _chat_epoch += 1
        for sid in (0, 1, 2):
            _chat_history[sid].clear()
            _interrogation_state[sid] = _new_suspect_interrogation_state()


def get_interrogation_progress():
    """Return per-suspect turn counts and completion booleans."""
    with _lock:
        out = {}
        for sid in (0, 1, 2):
            turns = _interrogation_state[sid]["meaningful_turns"]
            out[sid] = {
                "meaningful_turns": turns,
                "required_turns": MEANINGFUL_TURNS_REQUIRED,
                "completed": turns >= MEANINGFUL_TURNS_REQUIRED,
            }
        return out


def get_interrogation_summaries():
    """Return concise suspect statements and contradictions for AI Assistant & Ch 04."""
    with _lock:
        summaries = {}
        case = ACTIVE_CASE or DEFAULT_CASE
        for sid, sdata in enumerate(case.get("suspects", [])):
            st = _interrogation_state.get(sid, {})
            summaries[sid] = {
                "name": sdata.get("name", f"Suspect {sid + 1}"),
                "role": sdata.get("role", ""),
                "meaningful_turns": st.get("meaningful_turns", 0),
                "completed": st.get("meaningful_turns", 0) >= MEANINGFUL_TURNS_REQUIRED,
                "statements": list(st.get("statements", []))[-4:],
                "contradictions": list(st.get("contradictions", []))[-3:],
            }
        return summaries



SUSPECTS = {
    0: {
        "name": "Emma Carter",
        "role": "The Personal Assistant",
        "facts": (
            "Emma has worked as the mansion owner's personal assistant for several years and knows the private rooms well. "
            "Earlier that evening, she went into the bedroom to help prepare the diamond necklace before it was put in the jewelry box. "
            "She says she stayed in the living room around 8:00 PM during the theft and never touched the box again. "
            "She recently argued with the owner about her future job, so she feels nervous and avoids mentioning that argument at first. "
            "Emma is innocent of stealing the necklace."
        ),
        "voice": "Polite, worried, slightly guarded about her job argument, and hurt if accused.",
    },
    1: {
        "name": "Daniel Brooks",
        "role": "The Financial Assistant",
        "facts": (
            "Daniel has handled the family's money and financial papers for years, and he knows how valuable the heirloom necklace is. "
            "Lately, he has had serious money problems. He says he spent the evening in the kitchen and hallway and never went into the bedroom. "
            "Daniel is the actual culprit: around 8:00 PM, while guests were busy downstairs, he slipped into the bedroom, opened the undamaged jewelry box, "
            "took the necklace, broke glass near the window to make it look like an outside break-in, and left muddy footprints and a folded note behind furniture. "
            "His story about where he was in the kitchen and hallway has gaps and changes slightly when questioned. "
            "He must not confess right away; he should deny and make excuses naturally unless pressed with several connected clues."
        ),
        "voice": "Calm, polite, formal, and nervous or evasive when asked about the bedroom, muddy shoes, or the note.",
    },
    2: {
        "name": "Victor Hale",
        "role": "Family Friend & Collector",
        "facts": (
            "Victor is an old family friend who collects rare jewelry. He has admired the diamond necklace before and asked how much it was worth. "
            "He says he spent the whole evening in the living room talking with another guest and never went near the upstairs bedroom. "
            "Victor is innocent of the theft."
        ),
        "voice": "Confident, direct, slightly impatient, and proud of his good name.",
    },
}

DEFAULT_CASE = {
    "title": "The Missing Necklace",
    "category": "theft",
    "victim": "Lady Eleanor Ashwood, wealthy owner of Ashwood Manor",
    "description": (
        "A valuable diamond necklace—a family heirloom passed down for generations—disappeared "
        "during an evening party at Lady Eleanor Ashwood's mansion.\n\n"
        "Earlier that evening, she showed the necklace to her guests and placed it inside a small "
        "jewelry box in her private bedroom. At 8:00 PM, she went back upstairs and found "
        "the box empty, broken glass near the window, and muddy footprints on the floor.\n\n"
        "At first it looked like a break-in from outside, yet three people inside the house had "
        "access that night, and each tells a different story."
    ),
    "room_type": "bedroom",
    "scene_description": (
        "A classic wealthy mansion bedroom at night with a wooden vanity desk on the left holding an open jewelry box, "
        "tall curtained rain-streaked window in the left-center background with broken glass below, dark patterned rug in the lower center, "
        "and a wooden bedside nightstand on the right."
    ),
    "culprit_index": 1,
    "suspects": [
        {
            "name": "Emma Carter",
            "gender": "woman",
            "age": 29,
            "role": "Personal Assistant",
            "occupation": "Personal Assistant",
            "relationship": "Works directly for Lady Ashwood",
            "personality": "Intelligent, composed, and polite, though guarded when asked about her job argument.",
            "background": "Emma has managed Lady Ashwood's schedule, letters, and private errands for three years.",
            "first_impression": "Helpful and poised, though clearly anxious about keeping her position.",
            "appearance": "Shoulder-length auburn hair, green eyes, fair skin, calm posture.",
            "clothing": "Tailored dark navy blazer over a cream blouse.",
            "hidden_facts": "Argued with Lady Ashwood earlier that week about her job contract, but stayed downstairs at 8:00 PM.",
            "description": [
                "She has worked for the owner for years and knows the bedroom well.",
                "She helped prepare the necklace earlier, and recently argued about her job.",
                "She says she stayed in the living room at 8:00 PM and never touched the box again.",
            ],
            "alibi": {
                "claimed_location": "Living Room",
                "time_window": "8:00 PM",
                "witnesses": "Evening dinner guests downstairs",
                "statement": "I stayed downstairs in the living room around 8:00 PM and never went back into the bedroom.",
            },
            "motive_summary": "I was worried about my job contract after a disagreement earlier this week, not about stealing jewelry.",
            "victim_opinion": "Lady Ashwood can be strict about schedules, yet she has trusted me with her household for three years.",
            "speech_tone": "polite, anxious, slightly guarded",
            "personality_markers": ["measured tone", "hesitant around job argument", "hurt by accusations"],
            "knowledge_items": [
                {
                    "topic": "role",
                    "keywords": ["assistant", "schedule", "bedroom", "prepare", "earlier"],
                    "text": "I helped place the diamond necklace inside the velvet box before guests arrived downstairs.",
                    "visibility": "public",
                    "required_clue": "",
                },
                {
                    "topic": "alibi",
                    "keywords": ["living room", "where", "8:00", "pm", "night", "downstairs"],
                    "text": "Around 8:00 PM I remained in the living room assisting guests and never stepped upstairs again.",
                    "visibility": "public",
                    "required_clue": "",
                },
                {
                    "topic": "motive",
                    "keywords": ["argument", "argued", "job", "contract", "fire", "secret"],
                    "text": "Lady Ashwood and I disagreed about my contract renewal earlier this week, which left me anxious.",
                    "visibility": "guarded",
                    "required_clue": "",
                },
                {
                    "topic": "clue_context",
                    "keywords": ["box", "jewelry", "clasp", "velvet", "latch"],
                    "text": "When I closed the jewelry box earlier, the brass clasp worked smoothly and the velvet cushion was intact.",
                    "visibility": "clue_gated",
                    "required_clue": "Empty Jewelry Box",
                },
            ],
            "clue_reactions": {
                "Empty Jewelry Box": {
                    "reaction": "I handled that box before the party to set the necklace inside, then I never touched it again.",
                    "stance": "defensive",
                },
                "Broken Glass": {
                    "reaction": "I did not hear glass break from the living room and know nothing about the bedroom window.",
                    "stance": "unaware",
                },
                "Footprints": {
                    "reaction": "I stayed in clean indoor heels downstairs, so those muddy prints are not mine.",
                    "stance": "unaware",
                },
                "Hidden Note": {
                    "reaction": "I manage correspondence, not financial ledger sheets—I have never seen that note.",
                    "stance": "unaware",
                },
            },
            "other_suspect_notes": {
                "1": "Daniel handles all the estate ledgers and seemed unusually tense near the hallway tonight.",
                "2": "Victor was talking about gemstones downstairs, though I did not see him head upstairs.",
            },
            "unknown_topics": ["Daniel's private debts", "muddy outdoor shoes", "financial ledger paper", "who broke the window crystal"],
        },
        {
            "name": "Daniel Brooks",
            "gender": "man",
            "age": 46,
            "role": "Financial Assistant",
            "occupation": "Financial Assistant",
            "relationship": "Manages family finances and estate ledgers",
            "personality": "Smooth, formal, and calm on the surface, but grows evasive when pressed on times.",
            "background": "Daniel has overseen Ashwood family accounts and debts for nearly a decade.",
            "first_impression": "Measured and cooperative, yet oddly defensive about where he walked at 8:00 PM.",
            "appearance": "Short brown hair, sharp blue eyes, clean-shaven, lean build.",
            "clothing": "Dark charcoal suit, crisp white dress shirt, dark silk tie.",
            "hidden_facts": "Has heavy secret gambling debts. Stole the necklace at 8:00 PM and broke glass to fake an outside break-in.",
            "description": [
                "He manages the family money records and knows what the necklace is worth.",
                "He has serious private debts, and his story about the evening has time gaps.",
                "He claims he stayed in the kitchen and hallway and never entered the bedroom.",
            ],
            "alibi": {
                "claimed_location": "Kitchen and Hallway",
                "time_window": "8:00 PM",
                "witnesses": "None verified in the hallway",
                "statement": "I spent the evening between the kitchen and the downstairs hallway and never entered the bedroom.",
            },
            "motive_summary": "My personal financial affairs are private, and knowing an heirloom's value does not make me a thief.",
            "victim_opinion": "Lady Ashwood relies on my accounting, even if managing a large estate brings constant pressure.",
            "speech_tone": "calm, formal, evasive under time pressure",
            "personality_markers": ["formal phrasing", "deflects timeline gaps", "guarded about finances"],
            "knowledge_items": [
                {
                    "topic": "role",
                    "keywords": ["finance", "money", "ledger", "accounts", "value", "worth"],
                    "text": "I oversee the Ashwood estate accounts and insurance valuations, including the family heirlooms.",
                    "visibility": "public",
                    "required_clue": "",
                },
                {
                    "topic": "alibi",
                    "keywords": ["kitchen", "hallway", "where", "8:00", "pm", "stairs"],
                    "text": "I stepped between the kitchen and hallway around 8:00 PM to check on service staff and never entered the bedroom.",
                    "visibility": "public",
                    "required_clue": "",
                },
                {
                    "topic": "motive",
                    "keywords": ["debt", "debts", "gambling", "money", "trouble"],
                    "text": "Everyone faces temporary cash pressures, detective, yet I keep my personal bills separate from the family estate.",
                    "visibility": "guarded",
                    "required_clue": "",
                },
                {
                    "topic": "clue_context",
                    "keywords": ["note", "paper", "ledger", "margin", "scrap"],
                    "text": "Scrap ledger paper circulates throughout the house for quick memos, so finding a strip upstairs proves nothing about me.",
                    "visibility": "clue_gated",
                    "required_clue": "Hidden Note",
                },
            ],
            "clue_reactions": {
                "Empty Jewelry Box": {
                    "reaction": "I know the necklace is stored there for insurance records, though I had no business inside that bedroom tonight.",
                    "stance": "defensive",
                },
                "Broken Glass": {
                    "reaction": "If glass shattered near the window, an intruder from outside must have panicked and fled.",
                    "stance": "neutral",
                },
                "Footprints": {
                    "reaction": "The rain outside made every threshold damp; I walked near the lower hallway, not across that bedroom rug.",
                    "stance": "defensive",
                },
                "Hidden Note": {
                    "reaction": "Plenty of staff tear strips from old account pads, detective—a random note behind furniture does not place me upstairs.",
                    "stance": "defensive",
                },
            },
            "other_suspect_notes": {
                "0": "Emma knows the bedroom routine better than anyone and seemed visibly rattled tonight.",
                "2": "Victor has been asking detailed questions about the diamond's market price all week.",
            },
            "unknown_topics": ["Emma's private contract terms", "Victor's parlor conversation", "who unlocked the clasp"],
        },
        {
            "name": "Victor Hale",
            "gender": "man",
            "age": 56,
            "role": "Family Friend & Collector",
            "occupation": "Rare Jewelry Collector",
            "relationship": "Old family friend and dinner guest",
            "personality": "Confident, outspoken, and proud of his reputation.",
            "background": "Victor is a wealthy longtime guest who collects antique gemstones.",
            "first_impression": "Blunt and impatient, openly admiring fine jewelry without trying to hide it.",
            "appearance": "Silver-streaked hair, sharp brown eyes, weathered features.",
            "clothing": "Tweed herringbone jacket over a dark collared shirt and tie.",
            "hidden_facts": "Asked about the necklace's price earlier, but spent all evening in the parlor with witnesses.",
            "description": [
                "He is a longtime family friend who collects rare jewelry.",
                "He admired the heirloom earlier and asked how much it was worth.",
                "He says he spent the entire evening talking in the living room downstairs.",
            ],
            "alibi": {
                "claimed_location": "Living Room Parlor",
                "time_window": "All evening",
                "witnesses": "Other dinner guests in the parlor",
                "statement": "I spent the entire evening talking with other guests downstairs in the living room and never went upstairs.",
            },
            "motive_summary": "I collect rare pieces legitimately and have plenty of wealth; admiring craftsmanship is no crime.",
            "victim_opinion": "Eleanor is an old friend, and I certainly have no reason to steal from her home.",
            "speech_tone": "confident, direct, impatient",
            "personality_markers": ["blunt answers", "proud of status", "annoyed by suspicion"],
            "knowledge_items": [
                {
                    "topic": "role",
                    "keywords": ["collector", "jewelry", "gemstones", "worth", "price", "admired"],
                    "text": "I asked what the heirloom was insured for out of collector's curiosity before dinner.",
                    "visibility": "public",
                    "required_clue": "",
                },
                {
                    "topic": "alibi",
                    "keywords": ["living room", "parlor", "where", "guests", "evening", "8:00"],
                    "text": "Several guests saw me seated in the living room throughout the dinner hour.",
                    "visibility": "public",
                    "required_clue": "",
                },
                {
                    "topic": "motive",
                    "keywords": ["motive", "why", "buy", "money", "worth"],
                    "text": "If I want a gemstone, detective, I buy it at auction—I do not creep up mansion stairs.",
                    "visibility": "guarded",
                    "required_clue": "",
                },
            ],
            "clue_reactions": {
                "Empty Jewelry Box": {
                    "reaction": "I only saw the necklace when Eleanor displayed it earlier, never inside her upstairs room.",
                    "stance": "unaware",
                },
                "Broken Glass": {
                    "reaction": "If an amateur broke crystal indoors instead of a window pane, you are looking for someone already in the house.",
                    "stance": "neutral",
                },
                "Footprints": {
                    "reaction": "My dress shoes have not stepped outside in the rain since I arrived at dusk.",
                    "stance": "unaware",
                },
                "Hidden Note": {
                    "reaction": "I have no use for house ledger scraps—check the staff who handle those pads.",
                    "stance": "unaware",
                },
            },
            "other_suspect_notes": {
                "0": "Emma looked awfully nervous tonight, though she usually keeps to her duties.",
                "1": "Brooks slipped away from the dinner crowd more than once and looked uneasy when jewelry came up.",
            },
            "unknown_topics": ["upstairs bedroom layout", "Emma's job dispute", "Daniel's financial records", "ledger paper origin"],
        },
    ],
    "clues": [
        {
            "clue_id": "clue_1",
            "clue_name": "Empty Jewelry Box",
            "name": "Empty Jewelry Box",
            "room": "bedroom",
            "anchor_id": "bedroom_vanity",
            "expected_visible_object": "an open dark velvet jewelry box resting on the left wooden vanity desk",
            "description": [
                "The velvet box sits open on the vanity with the diamond necklace missing.",
                "There are no pry marks or scratches anywhere on the brass clasp.",
                "Whoever opened it knew the latch and did not rush.",
            ],
            "examine_detail": (
                "Closer inspection shows the velvet cushion is neatly lifted rather than torn, "
                "meaning someone unlocked it cleanly from inside the house."
            ),
        },
        {
            "clue_id": "clue_2",
            "clue_name": "Broken Glass",
            "name": "Broken Glass",
            "room": "bedroom",
            "anchor_id": "bedroom_window",
            "expected_visible_object": "glinting shattered crystal shards on the floor below the left-center window",
            "description": [
                "Shattered crystal shards lie on the floor right below the bedroom window.",
                "At first glance it looks like someone broke in from outside.",
                "The window frame itself shows no outside mud or pry marks.",
            ],
            "examine_detail": (
                "Looking closely, the glass pieces scattered outward from an overturned crystal bottle, "
                "not inward from a forced window pane—strong sign of a staged break-in."
            ),
        },
        {
            "clue_id": "clue_3",
            "clue_name": "Footprints",
            "name": "Footprints",
            "room": "bedroom",
            "anchor_id": "bedroom_rug",
            "expected_visible_object": "distinct dark muddy shoe prints crossing the center bedroom rug",
            "description": [
                "Damp, muddy shoe prints cross the center rug toward the vanity desk.",
                "They enter from the interior hallway door, not from the window.",
                "Compare these indoor tracks with each suspect's alibi.",
            ],
            "examine_detail": (
                "The heel spacing indicates a hurried walk from the hallway doorway to the vanity and straight back out, "
                "matching dress shoes worn outdoors shortly before 8:00 PM."
            ),
        },
        {
            "clue_id": "clue_4",
            "clue_name": "Hidden Note",
            "name": "Hidden Note",
            "room": "bedroom",
            "anchor_id": "bedroom_nightstand",
            "expected_visible_object": "a folded scrap of ledger paper resting beside the right bedside nightstand",
            "description": [
                "A folded scrap of paper slipped behind the bedside cabinet.",
                "It reads: 'Upstairs safe room — 8:00 PM while guests are at dinner.'",
                "The note proves the theft was planned ahead of time.",
            ],
            "examine_detail": (
                "The paper is cut from the bottom margin of a financial ledger sheet—the kind handled "
                "only by someone managing the house accounts."
            ),
        },
    ],
    "deduction_links": [
        {
            "clues": ["Empty Jewelry Box", "Broken Glass"],
            "explanation": "An unlocked box plus glass broken from inside shows the theft was an inside job staged to look like a burglary.",
        },
        {
            "clues": ["Footprints", "Hidden Note"],
            "explanation": "Muddy tracks from the hallway doorway and the ledger-paper 8:00 PM note tie directly to Daniel's broken hallway alibi.",
        },
    ],
    "clue_suspect_links": [
        {"clue": "Empty Jewelry Box", "suspect_indices": [0, 1], "explanation": "Both Emma and Daniel knew the bedroom layout and the jewelry box."},
        {"clue": "Footprints", "suspect_indices": [1], "explanation": "Daniel's hallway story fails to explain muddy hallway-to-vanity shoe prints."},
        {"clue": "Hidden Note", "suspect_indices": [1], "explanation": "The ledger-paper planning note matches Daniel's financial workspace."},
    ],
    "solution_summary": (
        "Daniel Brooks faced heavy private debts and knew the heirloom's high value. At 8:00 PM he slipped "
        "from the hallway into the bedroom, opened the box cleanly, broke crystal near the window to fake a burglary, "
        "and dropped a ledger planning note. Emma's job argument and Victor's admiration of gems never placed them upstairs."
    ),
    "key_evidence": [
        "Muddy shoe prints ran from the hallway door to the open box, not the window.",
        "Undamaged jewelry lock and inside glass shards exposed a staged burglary.",
        "Ledger-paper planning note pointed directly to someone working with house accounts.",
        "Daniel Brooks gave shifting excuses about where he stood at 8:00 PM.",
    ],
}

OFFLINE_CASES = [
    DEFAULT_CASE,
    {
        "title": "Shadow Over the Conservatory",
        "category": "murder",
        "room_type": "study_room",
        "victim": "Lord Arthur Sterling, found collapsed in the estate study",
        "description": (
            "During a quiet family dinner at Sterling Hall, Lord Arthur Sterling collapsed in his study "
            "after drinking his evening herbal tea.\n\n"
            "At first it looked like a sudden heart failure, yet a shattered cup, missing drops of medicine, "
            "and a changed draft of his will point toward foul play."
        ),
        "scene_description": (
            "A dark manor study at night with a wooden side table holding a spilled teacup on the left, "
            "rainy arched window behind, a heavy mahogany desk in the lower center with papers, "
            "and an open medicine cabinet on the right."
        ),
        "culprit_index": 1,
        "suspects": [
            {
                "name": "Dr. Claire Monroe",
                "gender": "woman",
                "age": 38,
                "role": "Family Physician",
                "occupation": "Private Physician",
                "relationship": "Treated Lord Sterling's heart condition",
                "personality": "Calm, clinical, and direct under pressure.",
                "background": "Claire prescribed Arthur's regular sleeping drops and monitored his health.",
                "first_impression": "Controlled and professional, though visibly shaken by the tampered medicine.",
                "appearance": "Dark hair pinned neatly, wire-rimmed glasses, steady gaze.",
                "clothing": "Tailored charcoal dress coat over dark slacks.",
                "hidden_facts": "Warned Arthur to cut Julian out of the estate's medical trust, making Julian furious.",
                "description": [
                    "She manages Arthur's regular heart prescriptions.",
                    "She kept a locked medical case in the hall closet.",
                    "She says she never stepped into the study before 9:15 PM.",
                ],
                "alibi": {
                    "claimed_location": "Hallway Medical Closet & Dining Room",
                    "time_window": "8:15 PM - 9:15 PM",
                    "witnesses": "Dinner staff in the main hall",
                    "statement": "I never entered the study before 9:15 PM when I was called to examine Lord Sterling.",
                },
                "motive_summary": "I advised Arthur on his medical trust for his own safety; I had zero reason to harm my patient.",
                "victim_opinion": "Lord Sterling was stubborn about his health, yet I respected him and worked hard to keep him stable.",
                "speech_tone": "calm, clinical, direct",
                "personality_markers": ["medical precision", "composed under questioning", "firm on dosage facts"],
                "knowledge_items": [
                    {
                        "topic": "role",
                        "keywords": ["medicine", "prescription", "sedative", "drops", "cabinet", "heart"],
                        "text": "I refilled the sedative vial yesterday and locked the study cabinet using the spare brass key.",
                        "visibility": "public",
                        "required_clue": "",
                    },
                    {
                        "topic": "alibi",
                        "keywords": ["where", "when", "study", "9:15", "8:30", "time"],
                        "text": "Before 9:15 PM I stayed away from the study while checking supplies in the hall closet.",
                        "visibility": "public",
                        "required_clue": "",
                    },
                    {
                        "topic": "motive",
                        "keywords": ["trust", "medical", "julian", "warned", "argument"],
                        "text": "I advised Arthur to keep Julian off the medical trust account, which made Julian angry earlier.",
                        "visibility": "guarded",
                        "required_clue": "",
                    },
                    {
                        "topic": "clue_context",
                        "keywords": ["vial", "bottle", "sedative", "half", "empty"],
                        "text": "Half that sedative bottle is missing since yesterday—a dangerous dose if poured straight into tea.",
                        "visibility": "clue_gated",
                        "required_clue": "Unlocked Medicine Vial",
                    },
                ],
                "clue_reactions": {
                    "Shattered Teacup": {
                        "reaction": "Thick bitter residue at the cup base indicates concentrated sedative drops were added after brewing.",
                        "stance": "neutral",
                    },
                    "Muddy Bootprint": {
                        "reaction": "I wore clean indoor shoes all evening and never stepped out onto the courtyard terrace.",
                        "stance": "unaware",
                    },
                    "Altered Will Draft": {
                        "reaction": "I have no stake in Arthur's will; only family heirs stood to gain or lose from tomorrow's signing.",
                        "stance": "unaware",
                    },
                    "Unlocked Medicine Vial": {
                        "reaction": "Someone who knew where the spare key hung opened that cabinet without forcing the lock.",
                        "stance": "neutral",
                    },
                },
                "other_suspect_notes": {
                    "1": "Julian reacted angrily when Arthur limited his access to estate money.",
                    "2": "Margaret has served Arthur faithfully for decades and always measures tea carefully.",
                },
                "unknown_topics": ["courtyard movements at 8:30 PM", "who carried the tea tray", "details of Julian's debts"],
            },
            {
                "name": "Julian Thorne",
                "gender": "man",
                "age": 33,
                "role": "Estranged Nephew",
                "occupation": "Failed Investor",
                "relationship": "Lord Sterling's nephew and former heir",
                "personality": "Charming at first, but sharp-tongued and restless when questioned about money.",
                "background": "Julian lost family savings in bad trades and begged Arthur for a final bailout.",
                "first_impression": "Restless and defensive, quick to blame the doctor's prescription.",
                "appearance": "Wavy dark hair, pale skin, sharp jawline.",
                "clothing": "Dark wool overcoat and black turtleneck.",
                "hidden_facts": "Saw the draft will cutting him out completely, slipped extra sedative into Arthur's tea at 8:30 PM.",
                "description": [
                    "He was told tonight he would lose his inheritance.",
                    "He knew where the spare key to the doctor's cabinet hung.",
                    "He claims he spent 8:30 PM outside smoking in the courtyard.",
                ],
                "alibi": {
                    "claimed_location": "Outside Courtyard",
                    "time_window": "8:30 PM",
                    "witnesses": "None—claims he smoked alone",
                    "statement": "I stepped outside into the courtyard around 8:30 PM for a smoke and never came back into the study.",
                },
                "motive_summary": "My uncle and I argued over investments, yet plenty of heirs quarrel without harming family.",
                "victim_opinion": "Arthur grew unfair and stubborn at the end, though he was still my uncle.",
                "speech_tone": "charming, sharp-tongued, defensive",
                "personality_markers": ["restless about money", "blames medical error", "hostile when cornered"],
                "knowledge_items": [
                    {
                        "topic": "alibi",
                        "keywords": ["courtyard", "outside", "smoke", "8:30", "where", "time"],
                        "text": "At 8:30 PM I walked out on the terrace courtyard alone to clear my head after dinner.",
                        "visibility": "public",
                        "required_clue": "",
                    },
                    {
                        "topic": "motive",
                        "keywords": ["will", "inheritance", "money", "trades", "bailout", "debt"],
                        "text": "Arthur threatened to tighten the purse strings over my market losses, which frustrated me.",
                        "visibility": "guarded",
                        "required_clue": "",
                    },
                    {
                        "topic": "role",
                        "keywords": ["cabinet", "key", "spare", "brass", "medicine"],
                        "text": "Anyone raised in Sterling Hall knows where the spare cabinet key hangs on the study wall.",
                        "visibility": "clue_gated",
                        "required_clue": "Unlocked Medicine Vial",
                    },
                    {
                        "topic": "clue_context",
                        "keywords": ["boot", "bootprint", "mud", "dirt", "window", "terrace"],
                        "text": "Terrace dirt tracks easily indoors—perhaps someone else stepped out toward the window earlier.",
                        "visibility": "clue_gated",
                        "required_clue": "Muddy Bootprint",
                    },
                ],
                "clue_reactions": {
                    "Shattered Teacup": {
                        "reaction": "Look at the doctor's prescription before pointing fingers at me—maybe she mixed the dose wrong.",
                        "stance": "defensive",
                    },
                    "Muddy Bootprint": {
                        "reaction": "That damp smear could have blown in or come from staff shoes—it does not prove I walked inside at 8:30 PM.",
                        "stance": "defensive",
                    },
                    "Altered Will Draft": {
                        "reaction": "Arthur always waved draft papers around to threaten me; I assumed it was just another lecture.",
                        "stance": "defensive",
                    },
                    "Unlocked Medicine Vial": {
                        "reaction": "I never touched Monroe's medicine shelf—she holds the prescriptions around here.",
                        "stance": "defensive",
                    },
                },
                "other_suspect_notes": {
                    "0": "Dr. Monroe controls every bottle in that cabinet and wants everyone looking elsewhere.",
                    "2": "Margaret has hovered over Arthur's tea tray for twenty-five years and hates me.",
                },
                "unknown_topics": ["Margaret's kitchen pantry lock", "exact tea brewing steps at 8:15 PM"],
            },
            {
                "name": "Margaret Reed",
                "gender": "woman",
                "age": 57,
                "role": "Head Housekeeper",
                "occupation": "Estate Housekeeper",
                "relationship": "Served the Sterling family for twenty-five years",
                "personality": "Loyal, protective, and outspoken about house routines.",
                "background": "Margaret prepared Lord Sterling's evening tea tray every night at 8:15 PM.",
                "first_impression": "Grieving and stern, eager for the real culprit to be found.",
                "appearance": "Silver-streaked bun, lined face, earnest brown eyes.",
                "clothing": "Simple black housekeeper dress with crisp white apron.",
                "hidden_facts": "Brewed the tea cleanly at 8:15 PM, then went downstairs to lock the kitchen pantry.",
                "description": [
                    "She carried the tea tray to the study door at 8:15 PM.",
                    "She dislikes Julian's frequent demands for money.",
                    "She says the study was empty when she set the tray down.",
                ],
                "alibi": {
                    "claimed_location": "Kitchen Pantry",
                    "time_window": "8:15 PM - 9:00 PM",
                    "witnesses": "Kitchen staff downstairs",
                    "statement": "I set the fresh tea tray inside the empty study at 8:15 PM and went straight downstairs to lock the kitchen pantry.",
                },
                "motive_summary": "I had no motive whatsoever—I cared for Lord Sterling's home for twenty-five years.",
                "victim_opinion": "Lord Sterling was a good master who deserved peaceful retirement, not betrayal under his own roof.",
                "speech_tone": "stern, loyal, outspoken",
                "personality_markers": ["protective of routine", "grieving", "dislikes Julian's greed"],
                "knowledge_items": [
                    {
                        "topic": "alibi",
                        "keywords": ["tea", "tray", "8:15", "kitchen", "pantry", "where"],
                        "text": "At 8:15 PM the study was quiet when I left the clean herbal tea tray on the side table.",
                        "visibility": "public",
                        "required_clue": "",
                    },
                    {
                        "topic": "motive",
                        "keywords": ["julian", "money", "demands", "dislike"],
                        "text": "Julian kept hounding his uncle for cash, and tonight Lord Sterling finally said enough.",
                        "visibility": "guarded",
                        "required_clue": "",
                    },
                    {
                        "topic": "clue_context",
                        "keywords": ["teacup", "cup", "tea", "bitter", "shattered"],
                        "text": "I used plain chamomile leaves from the kitchen tin—nothing bitter ever touched my teapot.",
                        "visibility": "clue_gated",
                        "required_clue": "Shattered Teacup",
                    },
                ],
                "clue_reactions": {
                    "Shattered Teacup": {
                        "reaction": "I brewed pure tea at 8:15 PM; anything bitter inside that cup was poured after I went downstairs.",
                        "stance": "neutral",
                    },
                    "Muddy Bootprint": {
                        "reaction": "I wiped that floor clean before dinner, so fresh terrace mud appeared after 8:15 PM.",
                        "stance": "neutral",
                    },
                    "Altered Will Draft": {
                        "reaction": "I do not read his private legal papers, though I heard the notary was booked for 9:00 AM.",
                        "stance": "unaware",
                    },
                    "Unlocked Medicine Vial": {
                        "reaction": "I never touch the doctor's locked cabinet; the spare key hangs right inside the study wall.",
                        "stance": "unaware",
                    },
                },
                "other_suspect_notes": {
                    "0": "Dr. Monroe is strict and proper—she would never sabotage her own prescription.",
                    "1": "Julian was pacing near the terrace like a caged animal whenever money came up.",
                },
                "unknown_topics": ["medicine dosage details", "private contents of the will draft"],
            },
        ],
        "clues": [
            {
                "name": "Shattered Teacup",
                "room": "study_room",
                "anchor_id": "study_left_desk",
                "expected_visible_object": "porcelain teacup shards and spilled dark tea on the left oak writing desk",
                "description": [
                    "Porcelain shards and dark tea stain the small side table.",
                    "A faint bitter almond scent clings to the bottom rim.",
                    "Someone added something after Margaret left the tray.",
                ],
                "examine_detail": (
                    "Residue inside the cup sits thick at the base, showing concentrated liquid drops "
                    "were poured in minutes before Arthur took a sip."
                ),
            },
            {
                "name": "Muddy Bootprint",
                "room": "study_room",
                "anchor_id": "study_window_sill",
                "expected_visible_object": "a damp courtyard dirt boot smudge below the left-center arched window",
                "description": [
                    "A single damp courtyard dirt smudge sits beside the study French window.",
                    "Dry slippers would not leave fresh garden soil indoors.",
                    "Check who claimed they stayed out in the courtyard.",
                ],
                "examine_detail": (
                    "The tread matches narrow men's dress boots coming IN from the courtyard terrace at 8:30 PM, "
                    "disproving Julian's claim that he stayed outside."
                ),
            },
            {
                "name": "Altered Will Draft",
                "room": "study_room",
                "anchor_id": "study_center_rug",
                "expected_visible_object": "a red-inked will document spread across the low center table",
                "description": [
                    "A freshly typed will lies open across the center desk.",
                    "Julian Thorne's name is crossed out in thick red ink today.",
                    "If signed tomorrow morning, Julian would receive nothing.",
                ],
                "examine_detail": (
                    "A stamped notary appointment for 9:00 AM tomorrow sits paperclipped to the page—Julian "
                    "had only tonight to stop the new will."
                ),
            },
            {
                "name": "Unlocked Medicine Vial",
                "room": "study_room",
                "anchor_id": "study_right_cabinet",
                "expected_visible_object": "a small dark-glass sedative vial resting inside the right walnut cabinet",
                "description": [
                    "A small dark-glass sedative vial sits crooked inside the right cabinet.",
                    "Half the bottle is suddenly empty despite yesterday's refill.",
                    "Whoever took it used the spare brass key from the study wall.",
                ],
                "examine_detail": (
                    "The cabinet lock was opened cleanly with the spare key, not forced, and the cap carries "
                    "a smear of courtyard soot."
                ),
            },
        ],
        "deduction_links": [
            {
                "clues": ["Altered Will Draft", "Unlocked Medicine Vial"],
                "explanation": "Cutting Julian out before tomorrow's 9:00 AM signing gave him urgent motive to use the sedative vial tonight.",
            },
            {
                "clues": ["Shattered Teacup", "Muddy Bootprint"],
                "explanation": "Fresh courtyard boot dirt inside the study proves Julian re-entered from outside right before the tea was poisoned.",
            },
        ],
        "clue_suspect_links": [
            {"clue": "Altered Will Draft", "suspect_indices": [1], "explanation": "Julian stood to lose his entire inheritance the next morning."},
            {"clue": "Muddy Bootprint", "suspect_indices": [1], "explanation": "Julian lied about staying outside while bringing courtyard mud onto the rug."},
        ],
        "solution_summary": (
            "Julian Thorne learned he was being cut out of Lord Sterling's will the next morning. He slipped back "
            "from the courtyard through the French window, unlocked the sedative cabinet, and spiked the tea. "
            "Dr. Monroe and Margaret had no motive to stop the new will."
        ),
        "key_evidence": [
            "Red-ink will draft removing Julian was scheduled for signing at 9:00 AM.",
            "Courtyard bootprint inside the window contradicted Julian's outdoor alibi.",
            "Soot-smudged sedative vial matched heavy residue inside the teacup.",
            "Julian grew hostile when asked about his debts and courtyard timeline.",
        ],
    },
    {
        "title": "Ashes in the Study",
        "category": "arson",
        "room_type": "study_room",
        "victim": "Mercer & Vance Partners, threatened by destroyed financial records",
        "description": (
            "A key company account book was burned inside the estate study right before a morning audit.\n\n"
            "Three people with keys were in the building that night, and someone unlatched a window "
            "to make the fire look like an accident."
        ),
        "scene_description": (
            "A classic mansion study room at night with a charred ledger inside a tray on a left oak desk, "
            "an unlatched window on the left-center wall, a gleaming brass lighter on the center rug, "
            "and a stamped audit notice on the right walnut cabinet."
        ),
        "culprit_index": 0,
        "suspects": [
            {
                "name": "Clara Vance",
                "gender": "woman",
                "age": 39,
                "role": "Business Partner",
                "occupation": "Managing Partner",
                "relationship": "Co-owner facing tomorrow's audit",
                "personality": "Sharp, poised, and controlling, quick to dismiss evidence as coincidence.",
                "background": "Clara manages partner expense payouts and signed off on missing funds.",
                "first_impression": "Composure masks real panic whenever tomorrow's audit is mentioned.",
                "appearance": "Sharp dark eyes, sleek bobbed black hair, poised expression.",
                "clothing": "Tailored charcoal blazer over a cream blouse.",
                "hidden_facts": "Clara embezzled company funds and burned the ledger with her 'C.V.' brass lighter to stop the audit.",
                "description": [
                    "She runs company accounts and stood to lose everything in the audit.",
                    "She says she only stepped into the study at 9:00 PM to grab her coat.",
                    "Her accidental-spark story fails to explain the closed metal tray.",
                ],
                "alibi": {
                    "claimed_location": "Study Doorway (brief coat pickup)",
                    "time_window": "9:00 PM",
                    "witnesses": "None",
                    "statement": "I only stepped into the study at 9:00 PM to grab my coat and saw no intentional fire.",
                },
                "motive_summary": "Routine audit questions happen in every firm; I had everything to lose from burning company records.",
                "victim_opinion": "Mercer & Vance is my life's work, and I want this mess cleared up quietly before morning.",
                "speech_tone": "sharp, poised, dismissive",
                "personality_markers": ["controlling tone", "minimizes evidence", "tense over audit"],
                "knowledge_items": [
                    {
                        "topic": "role",
                        "keywords": ["partner", "accounts", "payouts", "audit", "expense"],
                        "text": "I sign off on quarterly partner expense books and prepared files for tomorrow's review.",
                        "visibility": "public",
                        "required_clue": "",
                    },
                    {
                        "topic": "alibi",
                        "keywords": ["coat", "9:00", "study", "where", "when"],
                        "text": "At 9:00 PM I stepped in briefly just to pick up my coat before heading toward the lobby.",
                        "visibility": "public",
                        "required_clue": "",
                    },
                    {
                        "topic": "clue_context",
                        "keywords": ["lighter", "brass", "c.v.", "initials", "fuel"],
                        "text": "My engraved lighter must have slipped from my coat pocket when I reached for the rack.",
                        "visibility": "clue_gated",
                        "required_clue": "Brass Lighter",
                    },
                ],
                "clue_reactions": {
                    "Charred Ledger": {
                        "reaction": "Old paper near an open window and a drafty lamp can catch fast—it looks like carelessness, not arson.",
                        "stance": "defensive",
                    },
                    "Unlatched Window": {
                        "reaction": "Someone probably opened that latch earlier for fresh air, which knocked sparks onto the desk.",
                        "stance": "defensive",
                    },
                    "Brass Lighter": {
                        "reaction": "I carry a 'C.V.' lighter for cigars, though it must have fallen out of my coat earlier—I never lit any book.",
                        "stance": "defensive",
                    },
                    "Audit Notice": {
                        "reaction": "Standard compliance paperwork always highlights expense signatures; that proves nothing sinister.",
                        "stance": "defensive",
                    },
                },
                "other_suspect_notes": {
                    "1": "Arthur looked terrified about his outer drawer tonight—check what he has been hiding.",
                    "2": "Nora stormed out after a loud contract fight and still holds a spare key.",
                },
                "unknown_topics": ["Arthur's outer-desk debt slips", "Nora's exact drive home"],
            },
            {
                "name": "Arthur Pendelton",
                "gender": "man",
                "age": 58,
                "role": "Night Archivist",
                "occupation": "Senior Archivist",
                "relationship": "Longtime employee sorting office files",
                "personality": "Quiet, tired, and nervous about small personal failings.",
                "background": "Arthur stayed late organizing old folders at the outer desk.",
                "first_impression": "Fidgety about personal debt slips, yet genuinely alarmed by the arson.",
                "appearance": "Thinning silver hair, wire-rimmed glasses, tired eyes.",
                "clothing": "Tweed cardigan over a rumpled oxford shirt.",
                "hidden_facts": "Hid personal debt slips in an outer drawer, but never touched the ledger or lighter.",
                "description": [
                    "He worked late sorting old papers and has private money debts.",
                    "He looks nervous about his side drawer, though he kept away from the study.",
                    "He says he stayed at the outer desk until 8:45 PM.",
                ],
                "alibi": {
                    "claimed_location": "Outer Archivist Desk",
                    "time_window": "Until 8:45 PM",
                    "witnesses": "Night receptionist saw him packing up",
                    "statement": "I stayed at the outer desk sorting archive boxes until 8:45 PM and never set foot inside the inner study.",
                },
                "motive_summary": "My personal debt notices sit in my own drawer, nowhere near the company's current expense books.",
                "victim_opinion": "I have worked faithfully for Mercer & Vance for years and never wanted the firm harmed.",
                "speech_tone": "quiet, nervous, apologetic",
                "personality_markers": ["fidgety", "embarrassed by debts", "honest about timeline"],
                "knowledge_items": [
                    {
                        "topic": "alibi",
                        "keywords": ["outer", "desk", "8:45", "archivist", "where", "when"],
                        "text": "I filed old folders at the outer desk until 8:45 PM and left before any smoke appeared.",
                        "visibility": "public",
                        "required_clue": "",
                    },
                    {
                        "topic": "motive",
                        "keywords": ["debt", "drawer", "slips", "nervous", "money"],
                        "text": "I hid overdue personal bills in my outer drawer out of embarrassment, not company records.",
                        "visibility": "guarded",
                        "required_clue": "",
                    },
                ],
                "clue_reactions": {
                    "Charred Ledger": {
                        "reaction": "I only touch archived binders from past years, never this year's active expense ledger.",
                        "stance": "unaware",
                    },
                    "Unlatched Window": {
                        "reaction": "That study window was latched shut when I dusted the outer hall earlier.",
                        "stance": "neutral",
                    },
                    "Brass Lighter": {
                        "reaction": "I do not smoke and certainly do not own a brass lighter engraved with 'C.V.'",
                        "stance": "unaware",
                    },
                    "Audit Notice": {
                        "reaction": "I knew auditors were coming at 9:00 AM, though Clara handled all those expense receipts.",
                        "stance": "unaware",
                    },
                },
                "other_suspect_notes": {
                    "0": "Ms. Vance stayed behind in the wing after I packed up at 8:45 PM.",
                    "2": "Ms. Mercer left briskly before 8:00 PM looking upset over contract terms.",
                },
                "unknown_topics": ["Clara's expense payouts", "inner study metal tray"],
            },
            {
                "name": "Nora Mercer",
                "gender": "woman",
                "age": 34,
                "role": "Estate Lawyer",
                "occupation": "Corporate Counsel",
                "relationship": "Legal advisor who argued earlier over contract terms",
                "personality": "Assertive, analytical, and impatient with baseless guesses.",
                "background": "Nora visited earlier over a contract dispute and carries a spare building key.",
                "first_impression": "Frustrated over the contract argument, but completely open about leaving early.",
                "appearance": "Auburn hair pinned back, hazel eyes, composed gaze.",
                "clothing": "Navy trench coat and dark formal trousers.",
                "hidden_facts": "Left the building at 7:45 PM before any fire started.",
                "description": [
                    "She argued earlier over contract wording and carries a spare key.",
                    "Her anger when leaving made others wonder about her.",
                    "She says she drove home long before any smoke started.",
                ],
                "alibi": {
                    "claimed_location": "Drove home early",
                    "time_window": "Left at 7:45 PM",
                    "witnesses": "Building parking attendant saw her car leave",
                    "statement": "I left the building at 7:45 PM and drove straight home long before any fire started.",
                },
                "motive_summary": "Contract disputes are handled with redlines and lawyers, not matches inside a study.",
                "victim_opinion": "My family founded half this firm, so seeing records burned before an audit infuriates me.",
                "speech_tone": "assertive, analytical, impatient",
                "personality_markers": ["logical phrasing", "impatient with speculation", "clear departure time"],
                "knowledge_items": [
                    {
                        "topic": "alibi",
                        "keywords": ["7:45", "left", "drove", "home", "car", "where", "when"],
                        "text": "I walked out at 7:45 PM after our meeting—the parking gate logged my car leaving then.",
                        "visibility": "public",
                        "required_clue": "",
                    },
                    {
                        "topic": "motive",
                        "keywords": ["contract", "argued", "dispute", "key", "spare"],
                        "text": "I argued with Clara over partner liability wording, which is why I left early to cool off.",
                        "visibility": "guarded",
                        "required_clue": "",
                    },
                ],
                "clue_reactions": {
                    "Charred Ledger": {
                        "reaction": "Burning only this year's expense pages inside a metal tray shows deliberate destruction, not an accident.",
                        "stance": "neutral",
                    },
                    "Unlatched Window": {
                        "reaction": "If outer sill dust is clean, nobody climbed through from outside—it was staged from indoors.",
                        "stance": "neutral",
                    },
                    "Brass Lighter": {
                        "reaction": "'C.V.' are Clara Vance's exact initials, and she was the only partner left on site after 8:00 PM.",
                        "stance": "neutral",
                    },
                    "Audit Notice": {
                        "reaction": "That fraud referral notice at 9:00 AM puts Clara's signatures right under the microscope.",
                        "stance": "neutral",
                    },
                },
                "other_suspect_notes": {
                    "0": "Clara pushed back hard whenever I asked to review the current expense sheets.",
                    "1": "Arthur is meticulous and timid; I doubt he would set a single match near paper.",
                },
                "unknown_topics": ["events inside the study after 7:45 PM", "Arthur's personal drawer"],
            },
        ],
        "clues": [
            {
                "name": "Charred Ledger",
                "room": "study_room",
                "anchor_id": "study_left_desk",
                "expected_visible_object": "a burned dark account book inside a metal tray on the left oak desk",
                "description": [
                    "Only this year's expense pages were burned inside a metal tray.",
                    "Older books right beside it were untouched.",
                    "Whoever lit it wanted specific money numbers destroyed.",
                ],
                "examine_detail": (
                    "The bottom corners were soaked in lighter fluid inside the metal tray so the ink would turn "
                    "completely illegible before morning."
                ),
            },
            {
                "name": "Unlatched Window",
                "room": "study_room",
                "anchor_id": "study_window_sill",
                "expected_visible_object": "an open brass window latch on the left-center arched window",
                "description": [
                    "The study window stands unlatched from inside, with no outside sill marks.",
                    "Wind could not carry a heavy ledger into a metal tray.",
                    "Someone opened the latch to make the fire look accidental.",
                ],
                "examine_detail": (
                    "Dust on the outer ledge is undisturbed—proving nobody climbed in or out through the window."
                ),
            },
            {
                "name": "Brass Lighter",
                "room": "study_room",
                "anchor_id": "study_center_rug",
                "expected_visible_object": "a small gleaming brass flip lighter resting on the center rug",
                "description": [
                    "A brass lighter marked 'C.V.' lies dropped on the study rug.",
                    "It still smells strongly of fresh lighter fuel and smoke.",
                    "Compare these initials with who claimed she only grabbed a coat.",
                ],
                "examine_detail": (
                    "Fresh scorch residue on the flint wheel proves it was struck repeatedly minutes ago, matching Clara Vance's initials."
                ),
            },
            {
                "name": "Audit Notice",
                "room": "study_room",
                "anchor_id": "study_right_cabinet",
                "expected_visible_object": "a stamped red-sealed audit notice resting on the right walnut cabinet",
                "description": [
                    "A stamped letter sets a full money check for 9:00 AM tomorrow.",
                    "Clara's signature sits next to every questionable expense line.",
                    "Connect this morning deadline to the burned expense pages.",
                ],
                "examine_detail": (
                    "A handwritten margin note warns that missing expense receipts will be referred for fraud charges at 9:00 AM."
                ),
            },
        ],
        "deduction_links": [
            {"clues": ["Charred Ledger", "Audit Notice"], "explanation": "Only expense pages signed by Clara Vance were targeted right before the 9:00 AM check."},
            {"clues": ["Brass Lighter", "Unlatched Window"], "explanation": "Clara's 'C.V.' lighter and inside window latch expose deliberate arson."},
        ],
        "clue_suspect_links": [
            {"clue": "Brass Lighter", "suspect_indices": [0], "explanation": "The 'C.V.' engraved lighter belongs directly to Clara Vance."},
        ],
        "solution_summary": (
            "Clara Vance burned the current-year expense pages using her 'C.V.' lighter to destroy proof of missing money "
            "before the 9:00 AM audit, then unlatched the window as a cover. Arthur's personal debt slips and Nora's contract dispute do not tie them to the fire."
        ),
        "key_evidence": [
            "Only Clara Vance's signed 9:00 AM audit pages were burned inside a metal tray.",
            "Freshly used brass lighter engraved 'C.V.' was dropped on the study rug.",
            "Inside-only window latch with clean outer dust ruled out accidental wind/intrusion.",
            "Clara claimed she only grabbed a coat despite lighter fluid preparation.",
        ],
    },
    {
        "title": "The Vanished Violinist",
        "category": "missing_person",
        "room_type": "hallway",
        "victim": "Elena Rostova, concert violinist missing backstage after rehearsal",
        "description": (
            "Star violinist Elena Rostova disappeared from the backstage corridor of the Royal Conservatory "
            "twenty minutes before her solo recital.\n\n"
            "Her instrument case remained open, a security camera cable hung unplugged, and a quiet rear exit "
            "keycard vanished right when someone insisted she had simply walked out."
        ),
        "scene_description": (
            "A dimly lit concert hall backstage hallway at night with an open velvet table holding a torn ticket on the left, "
            "an unplugged wall security cable near a tall arched doorway left-center, a dropped silver locket on the center carpet, "
            "and a wall keycard dock on the right."
        ),
        "culprit_index": 0,
        "suspects": [
            {
                "name": "Victor Sorin",
                "gender": "man",
                "age": 48,
                "role": "Concert Manager",
                "occupation": "Impresario & Tour Manager",
                "relationship": "Managed Elena's contracts and tour earnings",
                "personality": "Polished, hurried, and quick to steer questions away from money.",
                "background": "Victor collected tour advances while secretly burying Elena's payout disputes.",
                "first_impression": "Overly calm for a manager whose star soloist vanished moments before curtain.",
                "appearance": "Slicked salt-and-pepper hair, trimmed goatee, keen eyes.",
                "clothing": "Black tailored tuxedo jacket with silk lapel.",
                "hidden_facts": "Lured Elena out the back exit into a waiting car after she threatened to expose his contract skimming.",
                "description": [
                    "He handles all concert bookings and took out large tour advances.",
                    "Elena threatened to expose missing royalties right before tonight's show.",
                    "He claims he stayed in the front lobby greeting donors since 7:30 PM.",
                ],
                "alibi": {
                    "claimed_location": "Front Lobby",
                    "time_window": "Since 7:30 PM",
                    "witnesses": "Donors arriving before curtain",
                    "statement": "I stayed out in the front lobby greeting patrons since 7:30 PM and never stepped into the rear corridor.",
                },
                "motive_summary": "Tour accounting disputes happen before big recitals; losing my headliner only hurts my business.",
                "victim_opinion": "Elena is brilliant yet high-strung—I assumed she stepped out for air before going on stage.",
                "speech_tone": "polished, hurried, evasive on money",
                "personality_markers": ["smooth manager talk", "rushes past royalty questions", "feigns calm"],
                "knowledge_items": [
                    {
                        "topic": "role",
                        "keywords": ["manager", "tour", "contract", "royalties", "advances"],
                        "text": "I manage Elena's hall bookings and tour contracts, though accounting errors are easily resolved.",
                        "visibility": "public",
                        "required_clue": "",
                    },
                    {
                        "topic": "alibi",
                        "keywords": ["lobby", "front", "7:30", "7:45", "where", "when"],
                        "text": "Since 7:30 PM I have been greeting sponsors in the front lobby ahead of curtain.",
                        "visibility": "public",
                        "required_clue": "",
                    },
                    {
                        "topic": "clue_context",
                        "keywords": ["note", "torn", "40k", "v.s.", "contract", "royalties"],
                        "text": "Elena and I argued over a routine tour invoice earlier—her scribbled memo twists the numbers.",
                        "visibility": "clue_gated",
                        "required_clue": "Torn Contract Note",
                    },
                ],
                "clue_reactions": {
                    "Torn Contract Note": {
                        "reaction": "Artists jot dramatic memos whenever royalties get delayed, detective—it proves we argued, nothing more.",
                        "stance": "defensive",
                    },
                    "Unplugged Camera Wire": {
                        "reaction": "Backstage cables come loose around stagehands constantly; I do not handle hall security wiring.",
                        "stance": "defensive",
                    },
                    "Dropped Silver Locket": {
                        "reaction": "If she dropped her locket rushing out for fresh air, perhaps Nadia startled her in the corridor.",
                        "stance": "defensive",
                    },
                    "Backdoor Keycard Log": {
                        "reaction": "I stayed in the front lobby—anyone walking past an unguarded desk could pick up a spare keycard.",
                        "stance": "defensive",
                    },
                },
                "other_suspect_notes": {
                    "1": "Nadia has wanted Elena's solo spot all season and argued with her yesterday.",
                    "2": "Thomas admitted leaving his security desk unguarded right when the rear door opened.",
                },
                "unknown_topics": ["stagehand logs in rehearsal room B", "breakroom coffee schedule"],
            },
            {
                "name": "Nadia Volkov",
                "gender": "woman",
                "age": 27,
                "role": "Understudy Soloist",
                "occupation": "Concert Cellist & Understudy",
                "relationship": "Backup performer hoping for stage recognition",
                "personality": "Intense, ambitious, and bluntly honest about her rivalry.",
                "background": "Nadia practiced nearby all evening hoping for a chance to perform.",
                "first_impression": "Sharp and competitive, though openly baffled by the unplugged camera.",
                "appearance": "Dark braided hair, intense gray eyes, poised posture.",
                "clothing": "Burgundy concert gown with dark shawl.",
                "hidden_facts": "Practiced inside rehearsal room B with two stagehands able to vouch for her.",
                "description": [
                    "She stands to perform tonight's solo if Elena fails to appear.",
                    "She argued with Elena yesterday over rehearsal time.",
                    "She says she never left rehearsal room B after 7:15 PM.",
                ],
                "alibi": {
                    "claimed_location": "Rehearsal Room B",
                    "time_window": "After 7:15 PM",
                    "witnesses": "Two stagehands tuning instruments nearby",
                    "statement": "I never left rehearsal room B after 7:15 PM, and two stagehands heard me practicing the whole time.",
                },
                "motive_summary": "Yes, I want to headline on stage, yet I want to beat Elena fairly in front of an audience—not kidnap her.",
                "victim_opinion": "Elena guards every spotlight fiercely, and we clashed yesterday, though she would never abandon her violin.",
                "speech_tone": "intense, ambitious, bluntly honest",
                "personality_markers": ["direct answers", "proud artist", "open about rivalry"],
                "knowledge_items": [
                    {
                        "topic": "alibi",
                        "keywords": ["rehearsal", "room", "7:15", "practice", "stagehands", "where"],
                        "text": "From 7:15 PM onward I practiced nonstop in rehearsal room B with two stagehands present.",
                        "visibility": "public",
                        "required_clue": "",
                    },
                    {
                        "topic": "motive",
                        "keywords": ["rivalry", "solo", "understudy", "argued", "spotlight"],
                        "text": "I fought with Elena yesterday over stage time, yet I have zero access to guard keycards or rear exits.",
                        "visibility": "guarded",
                        "required_clue": "",
                    },
                ],
                "clue_reactions": {
                    "Torn Contract Note": {
                        "reaction": "I heard Elena shouting about missing royalties—she threatened to tell the board about Sorin tonight.",
                        "stance": "neutral",
                    },
                    "Unplugged Camera Wire": {
                        "reaction": "That camera sits near the manager's corridor, not my rehearsal room.",
                        "stance": "unaware",
                    },
                    "Dropped Silver Locket": {
                        "reaction": "Elena never takes off that silver locket voluntarily—if it snapped, someone forced her out.",
                        "stance": "neutral",
                    },
                    "Backdoor Keycard Log": {
                        "reaction": "I do not even have the code to open the security desk cabinet.",
                        "stance": "unaware",
                    },
                },
                "other_suspect_notes": {
                    "0": "Victor keeps touring cash tight while promising Elena payouts that never arrive.",
                    "2": "Thomas is sloppy during breaks, though I have never seen him hurt anyone.",
                },
                "unknown_topics": ["guard cabinet PIN", "alley vehicle outside", "exact contract audit figures"],
            },
            {
                "name": "Thomas Hale",
                "gender": "man",
                "age": 54,
                "role": "Night Security Guard",
                "occupation": "Venue Security",
                "relationship": "Controls backstage camera feeds and rear doors",
                "personality": "Gruff, tired, and defensive about stepping away from his post.",
                "background": "Thomas left his monitor desk briefly to bring coffee from the breakroom.",
                "first_impression": "Guilty about neglecting his desk, yet eager to recover the footage.",
                "appearance": "Stocky build, gray mustache, heavy eyebrows.",
                "clothing": "Dark navy security uniform jacket.",
                "hidden_facts": "Left his master keycard on the desk hook while getting coffee; someone borrowed it.",
                "description": [
                    "He watches the backstage door logs and camera monitors.",
                    "He stepped away for five minutes at 7:40 PM to grab coffee.",
                    "He swears he never unplugged the hallway camera himself.",
                ],
                "alibi": {
                    "claimed_location": "East Breakroom",
                    "time_window": "7:40 PM - 7:45 PM",
                    "witnesses": "Breakroom timeclock log",
                    "statement": "I stepped into the east breakroom from 7:40 PM to 7:45 PM for coffee and left my spare keycard hanging at the desk.",
                },
                "motive_summary": "I earn an hourly wage watching doors—I had nothing to gain from making a soloist vanish on my shift.",
                "victim_opinion": "Miss Rostova was always polite when passing my desk after late rehearsals.",
                "speech_tone": "gruff, tired, defensive",
                "personality_markers": ["guilty about coffee break", "blunt security talk", "wants footage fixed"],
                "knowledge_items": [
                    {
                        "topic": "alibi",
                        "keywords": ["breakroom", "coffee", "7:40", "7:45", "desk", "where"],
                        "text": "My badge clocked into the east breakroom at 7:45 PM while I grabbed a cup of coffee.",
                        "visibility": "public",
                        "required_clue": "",
                    },
                    {
                        "topic": "clue_context",
                        "keywords": ["keycard", "card", "hook", "alley", "7:46", "door"],
                        "text": "I left the spare rear-door card hanging on my desk hook during those five minutes, and someone grabbed it.",
                        "visibility": "clue_gated",
                        "required_clue": "Backdoor Keycard Log",
                    },
                ],
                "clue_reactions": {
                    "Torn Contract Note": {
                        "reaction": "I do not read artist contracts, though I heard Victor arguing loudly near the lobby earlier.",
                        "stance": "unaware",
                    },
                    "Unplugged Camera Wire": {
                        "reaction": "The feed went black right before I got back from coffee—someone knew the exact wall plug.",
                        "stance": "defensive",
                    },
                    "Dropped Silver Locket": {
                        "reaction": "Scuffs toward the alley door tell me she did not walk out peacefully.",
                        "stance": "neutral",
                    },
                    "Backdoor Keycard Log": {
                        "reaction": "At 7:46 PM I was clocked in the east breakroom—whoever slipped out used my spare hook card.",
                        "stance": "defensive",
                    },
                },
                "other_suspect_notes": {
                    "0": "Sorin kept pacing past my hallway post checking whether the alley exit worked.",
                    "1": "Nadia stayed locked in rehearsal room B; I heard her cello from down the corridor.",
                },
                "unknown_topics": ["Elena's royalty dispute", "rehearsal room schedule disputes"],
            },
        ],
        "clues": [
            {
                "name": "Torn Contract Note",
                "room": "hallway",
                "anchor_id": "hallway_console",
                "expected_visible_object": "a torn backstage memo sheet beside an open case on the left console table",
                "description": [
                    "A torn backstage memo sits beside Elena's open violin tray.",
                    "Written in haste: 'Audit royalties tonight — V.S. owes $40k.'",
                    "Someone wanted Elena silenced before she spoke to the board.",
                ],
                "examine_detail": (
                    "The initials 'V.S.' match Victor Sorin, and Elena wrote 'Meet at rear door 7:45' along the tear."
                ),
            },
            {
                "name": "Unplugged Camera Wire",
                "room": "hallway",
                "anchor_id": "hallway_wall_panel",
                "expected_visible_object": "a loose security camera power cable dangling from the left-center wall panel",
                "description": [
                    "The corridor security camera power jack hangs cleanly pulled from the wall.",
                    "It was unplugged just before 7:45 PM without damaging the cord.",
                    "Whoever removed Elena knew exactly where the blind spot began.",
                ],
                "examine_detail": (
                    "A faint smudge of silver cologne-bottle grease or theater tuxedo lint rests on the wall switch cover."
                ),
            },
            {
                "name": "Dropped Silver Locket",
                "room": "hallway",
                "anchor_id": "hallway_runner",
                "expected_visible_object": "a glinting snapped silver locket lying on the center corridor runner carpet",
                "description": [
                    "Elena's cherished silver locket lies snapped open on the corridor carpet.",
                    "A broken clasp link shows she was pulled quickly toward the rear door.",
                    "She did not leave willingly for a casual break.",
                ],
                "examine_detail": (
                    "Scuff marks beside the locket lead straight toward the rear alley exit, stopping beside a fresh cufflink stud."
                ),
            },
            {
                "name": "Backdoor Keycard Log",
                "room": "hallway",
                "anchor_id": "hallway_key_dock",
                "expected_visible_object": "a glowing wall keycard dock and open key cabinet on the right hallway wall",
                "description": [
                    "The digital reader shows the guard's spare card opened the alley door at 7:46 PM.",
                    "Security guard Thomas was clocked in the east breakroom at 7:45 PM.",
                    "Nadia has no access code for the guard desk cabinet.",
                ],
                "examine_detail": (
                    "Door sensor timestamps confirm the alley exit stayed propped for 40 seconds while a manager's sedan pulled out."
                ),
            },
        ],
        "deduction_links": [
            {"clues": ["Torn Contract Note", "Dropped Silver Locket"], "explanation": "Elena planned to confront Victor Sorin at 7:45 right where her locket broke during a struggle."},
            {"clues": ["Unplugged Camera Wire", "Backdoor Keycard Log"], "explanation": "Unplugging the hall feed and using Thomas's spare keycard at 7:46 PM let Victor slip Elena out unseen."},
        ],
        "clue_suspect_links": [
            {"clue": "Torn Contract Note", "suspect_indices": [0], "explanation": "Directly names 'V.S.' (Victor Sorin) in a $40k royalty dispute."},
            {"clue": "Backdoor Keycard Log", "suspect_indices": [0], "explanation": "Rules out Nadia and shows Victor grabbed the guard's keycard during his 7:45 coffee break."},
        ],
        "solution_summary": (
            "Victor Sorin owed Elena $40,000 in stolen royalties and lured her backstage at 7:45 PM. While Thomas "
            "fetched coffee, Victor unplugged the hallway camera, used the spare keycard, and forced Elena out the rear alley. "
            "Nadia stayed in rehearsal room B."
        ),
        "key_evidence": [
            "Torn note named 'V.S.' ($40k debt) and set a 7:45 PM backstage meeting.",
            "Snapped silver locket proved Elena was forced toward the rear alley door.",
            "Alley keycard triggered at 7:46 PM while guard Thomas was in the breakroom.",
            "Victor lied about staying in the front lobby throughout the 7:45 window.",
        ],
    },
    {
        "title": "Letters in the Dark",
        "category": "blackmail",
        "room_type": "study_room",
        "victim": "Judge Howard Mercer, pressured over sealed court records",
        "description": (
            "Retired Judge Howard Mercer received anonymous blackmail demands threatening to expose an old sealed verdict "
            "unless $100,000 in cash was left inside his study safe.\n\n"
            "Tonight the cash vanished from his desk drawer, and three insiders who knew the case file had keys to the study."
        ),
        "scene_description": (
            "A moody private study at night with a burned envelope edge on a left oak desk, "
            "an antique typewriter on a small desk near the left-center window, a bank withdrawal slip on the center rug, "
            "and a small brass drawer key on the right walnut cabinet."
        ),
        "culprit_index": 0,
        "suspects": [
            {
                "name": "Evelyn Shaw",
                "gender": "woman",
                "age": 35,
                "role": "Investigative Journalist",
                "occupation": "Crime Reporter",
                "relationship": "Interviewed the Judge about past trials",
                "personality": "Witty, probing, and coolly calculating under questioning.",
                "background": "Evelyn gained study access while researching Judge Mercer's memoir.",
                "first_impression": "Confident and articulate, asking as many questions as she answers.",
                "appearance": "Sleek dark hair, green eyes, sharp gaze.",
                "clothing": "Camel trench coat over black knitwear.",
                "hidden_facts": "Found the sealed file weeks ago, typed the blackmail demand on the study's spare ribbon, and took the cash.",
                "description": [
                    "She spent weeks inside the study interviewing Judge Mercer.",
                    "She asked sharp questions about an old sealed 1998 ruling.",
                    "She claims she left the house at 7:00 PM before the cash went missing.",
                ],
                "alibi": {
                    "claimed_location": "Left the Estate",
                    "time_window": "7:00 PM",
                    "witnesses": "None verified at the front gate",
                    "statement": "I packed up my notes and left Judge Mercer's house at 7:00 PM before any money went missing.",
                },
                "motive_summary": "As a crime reporter I chase good stories for publication, not dirty hush money.",
                "victim_opinion": "Judge Mercer respected sharp questions, though he stayed oddly secretive about his 1998 verdict.",
                "speech_tone": "witty, calculating, probing",
                "personality_markers": ["turns questions around", "calm composure", "journalist phrasing"],
                "knowledge_items": [
                    {
                        "topic": "role",
                        "keywords": ["memoir", "interview", "1998", "ruling", "journalist", "reporter"],
                        "text": "I interviewed the Judge in his study for weeks and asked about his sealed 1998 trial.",
                        "visibility": "public",
                        "required_clue": "",
                    },
                    {
                        "topic": "alibi",
                        "keywords": ["7:00", "left", "where", "when", "time", "house"],
                        "text": "I wrapped up my interview notes and left the property promptly at 7:00 PM.",
                        "visibility": "public",
                        "required_clue": "",
                    },
                    {
                        "topic": "clue_context",
                        "keywords": ["press", "pass", "badge", "key", "drawer"],
                        "text": "I misplace press badges in interview rooms all the time—leaving one on a shelf proves nothing.",
                        "visibility": "clue_gated",
                        "required_clue": "Hidden Drawer Key",
                    },
                ],
                "clue_reactions": {
                    "Burned Envelope Corner": {
                        "reaction": "Lots of writers use print expressions, detective; that half-burned note does not belong to me.",
                        "stance": "defensive",
                    },
                    "Coded Typewriter Ribbon": {
                        "reaction": "Anyone who sat near the Judge's window desk could strike keys on that old typewriter.",
                        "stance": "defensive",
                    },
                    "Bank Withdrawal Slip": {
                        "reaction": "I knew nothing about the Judge pulling $100,000 in unmarked bills today.",
                        "stance": "unaware",
                    },
                    "Hidden Drawer Key": {
                        "reaction": "My press pass must have slipped behind his cabinet shelf during an earlier interview.",
                        "stance": "defensive",
                    },
                },
                "other_suspect_notes": {
                    "1": "Richard handled every archived box and seemed terrified his sloppy filing exposed secrets.",
                    "2": "Sophia lives under the same roof and noticed that $100,000 withdrawal slip first.",
                },
                "unknown_topics": ["Richard's parlor reading", "Sophia's private check with her father"],
            },
            {
                "name": "Richard Cole",
                "gender": "man",
                "age": 51,
                "role": "Former Court Clerk",
                "occupation": "Private Archivist",
                "relationship": "Handled the Judge's archived boxes for decades",
                "personality": "Proud, formal, and easily offended by hints of disloyalty.",
                "background": "Richard moved Judge Mercer's old trial folders from the courthouse.",
                "first_impression": "Stiff and defensive, worried his sloppy filing allowed a leak.",
                "appearance": "Graying temples, tortoiseshell spectacles, neat mustache.",
                "clothing": "Three-piece brown tweed suit.",
                "hidden_facts": "Accidentally left the sealed box unlocked last Tuesday, but never blackmailed the Judge.",
                "description": [
                    "He cataloged every old trial archive box in the study.",
                    "He felt embarrassed admitting a storage box had been left unlocked.",
                    "He insists he stayed in the parlor reading newspapers all night.",
                ],
                "alibi": {
                    "claimed_location": "Parlor",
                    "time_window": "All evening",
                    "witnesses": "Household staff passing the parlor",
                    "statement": "I sat in the parlor reading evening newspapers all night and never touched the cash drawer.",
                },
                "motive_summary": "I protected the Judge's courthouse files for decades; disloyalty is beneath me.",
                "victim_opinion": "Judge Mercer has been my employer and friend since 1998, and I would never threaten him.",
                "speech_tone": "proud, formal, stiff",
                "personality_markers": ["easily offended", "ashamed of filing slip", "formal diction"],
                "knowledge_items": [
                    {
                        "topic": "alibi",
                        "keywords": ["parlor", "reading", "newspapers", "where", "evening"],
                        "text": "I remained in the parlor reading the evening papers while guests and reporters came and went.",
                        "visibility": "public",
                        "required_clue": "",
                    },
                    {
                        "topic": "motive",
                        "keywords": ["box", "unlocked", "archive", "tuesday", "leak", "1998"],
                        "text": "To my shame, I left the 1998 archive box unlatched last Tuesday while Evelyn was visiting.",
                        "visibility": "guarded",
                        "required_clue": "",
                    },
                ],
                "clue_reactions": {
                    "Burned Envelope Corner": {
                        "reaction": "'Goes to print' sounds like a newspaper reporter's threat, not a former court clerk's.",
                        "stance": "neutral",
                    },
                    "Coded Typewriter Ribbon": {
                        "reaction": "I file handwritten indices—I did not touch that study typewriter tonight.",
                        "stance": "unaware",
                    },
                    "Bank Withdrawal Slip": {
                        "reaction": "Seeing the Judge withdraw that much cash sickened me; someone cornered him badly.",
                        "stance": "unaware",
                    },
                    "Hidden Drawer Key": {
                        "reaction": "I do not keep a press pass—check who owns that laminated badge beside the key.",
                        "stance": "neutral",
                    },
                },
                "other_suspect_notes": {
                    "0": "Ms. Shaw snooped around the 1998 archive shelf every chance she got.",
                    "2": "Sophia only cares about protecting her father's safety.",
                },
                "unknown_topics": ["Sophia's coat pocket discovery", "exact bank withdrawal hour"],
            },
            {
                "name": "Sophia Mercer",
                "gender": "woman",
                "age": 26,
                "role": "Judge's Daughter",
                "occupation": "Gallery Assistant",
                "relationship": "Lives at the estate and helps pay household bills",
                "personality": "Warm, worried, and protective of her father's name.",
                "background": "Sophia noticed large unexplained bank withdrawals and feared her father was in trouble.",
                "first_impression": "Genuinely distressed and eager to catch whoever threatened her father.",
                "appearance": "Soft chestnut hair, brown eyes, gentle features.",
                "clothing": "Olive cardigan and dark tailored skirt.",
                "hidden_facts": "Found the bank slip in her father's coat earlier today, which is why she came to check his desk.",
                "description": [
                    "She saw a $100,000 bank withdrawal slip earlier today.",
                    "She shares a key to the study library.",
                    "She says she only stepped inside to ask her father if he was safe.",
                ],
                "alibi": {
                    "claimed_location": "Upstairs Sitting Room & Brief Study Check",
                    "time_window": "Earlier evening",
                    "witnesses": "Spoke briefly with her father",
                    "statement": "I stepped into the study earlier just to ask my father if he was safe, then stayed upstairs.",
                },
                "motive_summary": "I came to help my father after seeing that huge withdrawal slip, not to steal from him.",
                "victim_opinion": "My father has looked terrified all day, and I just want the blackmailer caught.",
                "speech_tone": "warm, worried, protective",
                "personality_markers": ["distressed", "protective daughter", "direct and cooperative"],
                "knowledge_items": [
                    {
                        "topic": "alibi",
                        "keywords": ["study", "father", "safe", "where", "check"],
                        "text": "I checked on my father earlier after finding the bank receipt, then returned upstairs.",
                        "visibility": "public",
                        "required_clue": "",
                    },
                    {
                        "topic": "clue_context",
                        "keywords": ["bank", "withdrawal", "100000", "$100,000", "slip", "receipt"],
                        "text": "I spotted the $100,000 bank slip in my father's coat at afternoon tea and feared someone was extorting him.",
                        "visibility": "clue_gated",
                        "required_clue": "Bank Withdrawal Slip",
                    },
                ],
                "clue_reactions": {
                    "Burned Envelope Corner": {
                        "reaction": "Whoever threatened to go to print knows newspaper jargon—that points straight at Evelyn.",
                        "stance": "neutral",
                    },
                    "Coded Typewriter Ribbon": {
                        "reaction": "If that was typed at 7:40 PM, then Evelyn never really left at 7:00 PM.",
                        "stance": "neutral",
                    },
                    "Bank Withdrawal Slip": {
                        "reaction": "I saw that exact slip earlier today and begged my father to tell me what was wrong.",
                        "stance": "neutral",
                    },
                    "Hidden Drawer Key": {
                        "reaction": "That is Evelyn Shaw's press pass right next to the cash drawer key.",
                        "stance": "neutral",
                    },
                },
                "other_suspect_notes": {
                    "0": "Evelyn lingered near the study door longer than she claims.",
                    "1": "Richard looked embarrassed over an unlocked box, though he has been loyal to my father for years.",
                },
                "unknown_topics": ["when the typewriter ribbon was installed", "contents of the 1998 court file"],
            },
        ],
        "clues": [
            {
                "name": "Burned Envelope Corner",
                "room": "study_room",
                "anchor_id": "study_left_desk",
                "expected_visible_object": "a scorched cream envelope edge inside an ashtray on the left oak desk",
                "description": [
                    "A scorched cream envelope edge sits in the left ashtray.",
                    "Typed letters read: 'Pay $100k tonight or 1998 goes to print.'",
                    "Whoever wrote it threatened to publish the secret to the press.",
                ],
                "examine_detail": (
                    "The phrasing 'goes to print' and press-style shorthand match a seasoned reporter's wording."
                ),
            },
            {
                "name": "Coded Typewriter Ribbon",
                "room": "study_room",
                "anchor_id": "study_window_sill",
                "expected_visible_object": "an antique dark typewriter with ink ribbon near the left-center window",
                "description": [
                    "The spare ribbon on the Judge's desk typewriter still shows fresh ink impressions.",
                    "Reading backwards reveals the exact demand lines from the blackmail letter.",
                    "It was typed inside this room after 7:30 PM.",
                ],
                "examine_detail": (
                    "Time-stamped ink drying shows it was typed at 7:40 PM—forty minutes after Evelyn claimed she left."
                ),
            },
            {
                "name": "Bank Withdrawal Slip",
                "room": "study_room",
                "anchor_id": "study_center_rug",
                "expected_visible_object": "a printed white bank withdrawal receipt resting on the center rug",
                "description": [
                    "A bank receipt for $100,000 in unmarked bills lies near the rug.",
                    "Judge Mercer withdrew the hush money at 3:00 PM today.",
                    "Only someone inside the house tonight could take the cash bundle.",
                ],
                "examine_detail": (
                    "A crisp wrapper band lies torn under the desk, showing the cash bundle was pocketed in haste."
                ),
            },
            {
                "name": "Hidden Drawer Key",
                "room": "study_room",
                "anchor_id": "study_right_cabinet",
                "expected_visible_object": "a glinting small brass key beside a press card on the right walnut cabinet",
                "description": [
                    "A small brass key rests behind a journalism press pass on the right shelf.",
                    "It opens the cash drawer holding the $100,000 bundle.",
                    "Look at whose press badge sits right beside the key.",
                ],
                "examine_detail": (
                    "The laminated press pass belongs to Evelyn Shaw, dropped behind the shelf as she wiped the drawer."
                ),
            },
        ],
        "deduction_links": [
            {"clues": ["Burned Envelope Corner", "Coded Typewriter Ribbon"], "explanation": "The demand note was typed on the study ribbon at 7:40 PM using journalist press phrasing."},
            {"clues": ["Bank Withdrawal Slip", "Hidden Drawer Key"], "explanation": "Evelyn's press pass lay right beside the cash drawer key that unlocked the $100,000."},
        ],
        "clue_suspect_links": [
            {"clue": "Coded Typewriter Ribbon", "suspect_indices": [0], "explanation": "Proves the blackmail note was typed at 7:40 PM after Evelyn claimed to have left."},
            {"clue": "Hidden Drawer Key", "suspect_indices": [0], "explanation": "Found directly beside Evelyn Shaw's press pass."},
        ],
        "solution_summary": (
            "Evelyn Shaw discovered Judge Mercer's sealed 1998 case file while researching his memoir. She stayed past "
            "her claimed 7:00 PM departure, typed the blackmail threat at 7:40 PM, unlocked the cash drawer, and left her press pass near the key."
        ),
        "key_evidence": [
            "Typewriter ribbon proved the blackmail note was typed at 7:40 PM.",
            "Evelyn Shaw lied about leaving the estate at 7:00 PM.",
            "Drawer key for the $100,000 cash rested beside Evelyn's press pass.",
            "Demand phrasing ('goes to print') matched Evelyn's journalism background.",
        ],
    },
    {
        "title": "The Forged Ledger",
        "category": "fraud",
        "room_type": "office",
        "victim": "Harborview Fine Art Gallery, cheated out of $250,000 in fake sales",
        "description": (
            "An external audit uncovered $250,000 in forged art-valuation certificates and fake buyer invoices "
            "inside Harborview Gallery's private back office.\n\n"
            "Someone used the gallery's official seal after closing time to pocket real auction payouts."
        ),
        "scene_description": (
            "A dark art gallery office at night with a forged certificate on a left drafting table, "
            "a UV stamp pad near the window desk, a double-entry cash book on the central desk, "
            "and shredded invoice strips near a right filing cabinet."
        ),
        "culprit_index": 0,
        "suspects": [
            {
                "name": "Marcus Bennett",
                "gender": "man",
                "age": 44,
                "role": "Senior Art Appraiser",
                "occupation": "Lead Appraiser",
                "relationship": "Signs high-value authenticity certificates",
                "personality": "Smooth, arrogant, and quick to blame clerical mistakes.",
                "background": "Marcus has evaluated paintings for Harborview Gallery for twelve years.",
                "first_impression": "Overconfident and dismissive, insisting no fake could pass his eyes.",
                "appearance": "Dark slicked hair, sharp green eyes, manicured beard.",
                "clothing": "Tailored navy pinstripe suit with silk pocket square.",
                "hidden_facts": "Forged counterfeit certificates using the office UV seal and pocketed buyer deposits into shell accounts.",
                "description": [
                    "His appraisal seal appears on every suspicious painting sold this year.",
                    "He recently bought a luxury yacht far beyond his gallery salary.",
                    "He claims his stamp was stolen while he was out at dinner.",
                ],
                "alibi": {
                    "claimed_location": "Out at Dinner",
                    "time_window": "After closing (around 8:10 PM)",
                    "witnesses": "None verified at restaurant",
                    "statement": "I was out at dinner when someone apparently stole my stamp and misused the office after closing.",
                },
                "motive_summary": "My yacht purchase came from private investments, not from gallery sales commissions.",
                "victim_opinion": "Harborview relies on my twelve years of expertise, though clerical staff constantly misfile invoices.",
                "speech_tone": "smooth, arrogant, dismissive",
                "personality_markers": ["overconfident", "blames clerical errors", "defensive about PIN"],
                "knowledge_items": [
                    {
                        "topic": "role",
                        "keywords": ["appraiser", "seal", "certificate", "paintings", "authenticity"],
                        "text": "I evaluate high-value paintings and affix the senior appraisal seal to approved gallery sales.",
                        "visibility": "public",
                        "required_clue": "",
                    },
                    {
                        "topic": "alibi",
                        "keywords": ["dinner", "where", "8:10", "stamp", "stolen", "closing"],
                        "text": "I left before closing for dinner; someone must have taken my stamp while I was away.",
                        "visibility": "public",
                        "required_clue": "",
                    },
                    {
                        "topic": "motive",
                        "keywords": ["yacht", "boat", "salary", "money", "250000"],
                        "text": "How I finance my boat is private, detective, and my salary here is generous.",
                        "visibility": "guarded",
                        "required_clue": "",
                    },
                    {
                        "topic": "clue_context",
                        "keywords": ["uv", "pin", "stamp", "pad", "code"],
                        "text": "My security PIN is written in a desk note somewhere—anyone snooping could have guessed it.",
                        "visibility": "clue_gated",
                        "required_clue": "UV Security Stamp Pad",
                    },
                ],
                "clue_reactions": {
                    "Forged Appraisal Certificate": {
                        "reaction": "Clerical ink smudges happen daily; someone copied my pen flourish while I was at dinner.",
                        "stance": "defensive",
                    },
                    "UV Security Stamp Pad": {
                        "reaction": "My stamp pad must have been left unlocked or copied—I did not open it tonight.",
                        "stance": "defensive",
                    },
                    "Double-Entry Cash Book": {
                        "reaction": "Anyone could fake my signature code in a back-office ledger to frame me.",
                        "stance": "defensive",
                    },
                    "Shredded Invoice Strips": {
                        "reaction": "I never touched the shredder tonight; check the curator or courier who stayed near closing.",
                        "stance": "defensive",
                    },
                },
                "other_suspect_notes": {
                    "1": "Diane approved all final auction catalogs and is panicking over the audit.",
                    "2": "Lucas had warehouse keys after closing and probably misread which office light was on.",
                },
                "unknown_topics": ["warehouse crate handoff logs", "Diane's exhibition invitations"],
            },
            {
                "name": "Diane Foster",
                "gender": "woman",
                "age": 41,
                "role": "Gallery Curator",
                "occupation": "Exhibitions Director",
                "relationship": "Organizes gallery shows and buyer invitations",
                "personality": "Focused, proud, and anxious about the gallery's reputation.",
                "background": "Diane scheduled the auction night and noticed discrepancies in delivery logs.",
                "first_impression": "Stressed about scandal, yet completely open about her paperwork.",
                "appearance": "Shoulder-length blonde hair, pearl earrings, bright gaze.",
                "clothing": "Cream silk blouse and black blazer.",
                "hidden_facts": "Trusted Marcus's signed certificates blindly without re-checking bank receipts.",
                "description": [
                    "She invites wealthy collectors and schedules gallery shows.",
                    "She approved final catalog listings based on Marcus's seal.",
                    "She says she never handled client wire-transfer ledgers.",
                ],
                "alibi": {
                    "claimed_location": "Main Exhibition Floor",
                    "time_window": "Until closing",
                    "witnesses": "Auction visitors and reception desk",
                    "statement": "I managed collector listings on the exhibition floor and never touched client wire-transfer ledgers.",
                },
                "motive_summary": "My entire career depends on Harborview's good name—a fraud scandal ruins me too.",
                "victim_opinion": "I trusted Marcus's appraisal seal completely and am horrified by what the audit uncovered.",
                "speech_tone": "focused, anxious, cooperative",
                "personality_markers": ["worried about reputation", "open on paperwork", "feels betrayed"],
                "knowledge_items": [
                    {
                        "topic": "role",
                        "keywords": ["curator", "catalog", "exhibitions", "collectors", "seal"],
                        "text": "I schedule shows and approve auction catalogs once Marcus certifies the artwork.",
                        "visibility": "public",
                        "required_clue": "",
                    },
                    {
                        "topic": "alibi",
                        "keywords": ["wire", "ledger", "office", "where", "closing"],
                        "text": "I handle exhibition invites up front and never touch the back-office wire ledgers.",
                        "visibility": "public",
                        "required_clue": "",
                    },
                ],
                "clue_reactions": {
                    "Forged Appraisal Certificate": {
                        "reaction": "That fresh ink shows it was signed tonight, not weeks ago when I filed the catalog.",
                        "stance": "neutral",
                    },
                    "UV Security Stamp Pad": {
                        "reaction": "Only Marcus knows the personal PIN on that UV stamp pad.",
                        "stance": "neutral",
                    },
                    "Double-Entry Cash Book": {
                        "reaction": "I never saw that second cash book—it has Marcus's signature code and boat memos all over it.",
                        "stance": "neutral",
                    },
                    "Shredded Invoice Strips": {
                        "reaction": "Shredding real buyer receipts explains why my catalog totals did not match bank deposits.",
                        "stance": "neutral",
                    },
                },
                "other_suspect_notes": {
                    "0": "Marcus insisted no one else ever touch his PIN-locked UV authenticity stamp.",
                    "2": "Lucas is dependable and always logs crate deliveries on time.",
                },
                "unknown_topics": ["Marcus's offshore bank details", "side-gate lockup timing"],
            },
            {
                "name": "Lucas Webb",
                "gender": "man",
                "age": 29,
                "role": "Auction Courier",
                "occupation": "Transport Coordinator",
                "relationship": "Delivers sold artworks and sealed invoices",
                "personality": "Direct, cautious, and practical.",
                "background": "Lucas transported crated frames between storage and Harborview's back room.",
                "first_impression": "Nervous about losing his job, though straightforward about every delivery log.",
                "appearance": "Short brown hair, honest hazel eyes, lean build.",
                "clothing": "Dark canvas utility jacket over gray shirt.",
                "hidden_facts": "Signed crate handoffs honestly; noticed Marcus staying late alone in the office.",
                "description": [
                    "He delivers crated paintings and signs warehouse receipts.",
                    "He walked past the back office at 8:10 PM locking the side gate.",
                    "He says he saw a desk lamp still glowing inside after Marcus 'left'.",
                ],
                "alibi": {
                    "claimed_location": "Warehouse Side Gate",
                    "time_window": "8:10 PM",
                    "witnesses": "Signed warehouse gate log",
                    "statement": "I was locking the warehouse side gate at 8:10 PM when I saw the back-office desk lamp still glowing.",
                },
                "motive_summary": "I haul crates for an hourly wage and never see buyer deposits or bank wires.",
                "victim_opinion": "Harborview pays my rent, and I log every crate handoff by the book.",
                "speech_tone": "direct, cautious, practical",
                "personality_markers": ["straightforward", "worried about job", "observant of gate times"],
                "knowledge_items": [
                    {
                        "topic": "alibi",
                        "keywords": ["8:10", "gate", "warehouse", "lamp", "light", "where", "saw"],
                        "text": "At 8:10 PM I locked the side gate and noticed Marcus's office lamp still glowing inside.",
                        "visibility": "public",
                        "required_clue": "",
                    },
                    {
                        "topic": "role",
                        "keywords": ["courier", "crates", "deliver", "receipts", "invoices"],
                        "text": "I move crated frames and sign shipping forms, though I have zero access to financial ledgers.",
                        "visibility": "public",
                        "required_clue": "",
                    },
                ],
                "clue_reactions": {
                    "Forged Appraisal Certificate": {
                        "reaction": "I only carry sealed crates; I never sign or stamp appraisal papers.",
                        "stance": "unaware",
                    },
                    "UV Security Stamp Pad": {
                        "reaction": "Couriers do not have the PIN for Mr. Bennett's UV stamp pad.",
                        "stance": "unaware",
                    },
                    "Double-Entry Cash Book": {
                        "reaction": "I have never touched that ledger, though I heard Mr. Bennett bragging about his new yacht.",
                        "stance": "unaware",
                    },
                    "Shredded Invoice Strips": {
                        "reaction": "I heard the shredder humming when I walked past the office window at 8:10 PM.",
                        "stance": "neutral",
                    },
                },
                "other_suspect_notes": {
                    "0": "Mr. Bennett told everyone he left for dinner, yet his office lamp was on at 8:10 PM.",
                    "1": "Ms. Foster stayed out in the main gallery checking display lists until closing.",
                },
                "unknown_topics": ["Marcus's UV PIN code", "offshore transfer details"],
            },
        ],
        "clues": [
            {
                "name": "Forged Appraisal Certificate",
                "room": "office",
                "anchor_id": "office_drafting_table",
                "expected_visible_object": "an embossed valuation certificate resting on the left drafting table",
                "description": [
                    "A high-gloss valuation paper lists a cheap copy at $250,000.",
                    "Only the senior appraiser's embossed seal sits at the bottom.",
                    "The handwriting on the price line matches Marcus's pen flourish.",
                ],
                "examine_detail": (
                    "Fresh ink bleed over the embossed date proves the certificate was signed tonight, not last month."
                ),
            },
            {
                "name": "UV Security Stamp Pad",
                "room": "office",
                "anchor_id": "office_window",
                "expected_visible_object": "an open UV security stamp pad sitting by the left-center window desk",
                "description": [
                    "The gallery's invisible-ink authenticity pad sits open by the window desk.",
                    "Its security code dial is set to Marcus Bennett's personal PIN.",
                    "Someone unlocked it deliberately tonight—it was not left out by mistake.",
                ],
                "examine_detail": (
                    "The PIN cover shows no forced scratches—confirming the person who used it knew Marcus's private code."
                ),
            },
            {
                "name": "Double-Entry Cash Book",
                "room": "office",
                "anchor_id": "office_center_desk",
                "expected_visible_object": "an open double-entry leather cash ledger on the center office desk",
                "description": [
                    "A hidden second ledger records real buyer wires routed to an offshore account.",
                    "The offshore account matches payments for a newly purchased yacht.",
                    "Whoever kept this book stole $250,000 cleanly from gallery sales.",
                ],
                "examine_detail": (
                    "Every payout entry carries Marcus Bennett's signature code and a boat-dock transfer memo."
                ),
            },
            {
                "name": "Shredded Invoice Strips",
                "room": "office",
                "anchor_id": "office_filing_cabinet",
                "expected_visible_object": "piles of shredded invoice strips beside the right filing cabinet",
                "description": [
                    "Cross-cut strips of genuine buyer receipts spill beside the right shredder.",
                    "Real auction prices were replaced with fake low totals in the main register.",
                    "This happened around 8:10 PM while the office lamp was still on.",
                ],
                "examine_detail": (
                    "A torn marina receipt slipped inside the shredder tray bears Marcus Bennett's exact credit card tail."
                ),
            },
        ],
        "deduction_links": [
            {"clues": ["Forged Appraisal Certificate", "UV Security Stamp Pad"], "explanation": "Freshly signed certificates and Marcus's PIN-unlocked UV stamp disprove his stolen-stamp excuse."},
            {"clues": ["Double-Entry Cash Book", "Shredded Invoice Strips"], "explanation": "Diverted yacht wire transfers and shredded real receipts at 8:10 PM confirm Marcus ran the fraud."},
        ],
        "clue_suspect_links": [
            {"clue": "UV Security Stamp Pad", "suspect_indices": [0], "explanation": "Required Marcus Bennett's personal PIN code to open and stamp."},
            {"clue": "Double-Entry Cash Book", "suspect_indices": [0], "explanation": "Routed $250,000 directly toward Marcus's boat-dock account."},
        ],
        "solution_summary": (
            "Marcus Bennett forged high-value certificates with his PIN-protected UV stamp and diverted $250,000 into "
            "an offshore account to pay for his yacht. Diane relied on his signed papers and Lucas was locking the warehouse gate."
        ),
        "key_evidence": [
            "UV authenticity stamp pad was unlocked cleanly using Marcus Bennett's personal PIN.",
            "Second cash ledger routed $250,000 toward Marcus's private yacht transfers.",
            "Fresh ink on forged certificates contradicted Marcus's dinner alibi.",
            "Courier Lucas saw the back-office lamp lit at 8:10 PM while receipts were shredded.",
        ],
    },
]



def _extract_balanced_json_object(text):
    start = text.find("{")
    if start == -1:
        return None
    depth = 0
    in_str = False
    escape = False
    for idx in range(start, len(text)):
        ch = text[idx]
        if escape:
            escape = False
            continue
        if ch == "\\" and in_str:
            escape = True
            continue
        if ch == '"':
            in_str = not in_str
            continue
        if not in_str:
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return text[start : idx + 1]
    return None


def _strip_reasoning_and_fences(raw):
    text = str(raw or "").strip()
    if "<think>" in text:
        text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
        if "<think>" in text:
            text = text.split("<think>", 1)[0].strip()
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, flags=re.IGNORECASE)
    if fence_match:
        text = fence_match.group(1).strip()
    elif text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else text[3:]
        if "```" in text:
            text = text.rsplit("```", 1)[0]
        text = text.strip()
    return text


def _repair_common_json_issues(text):
    """Deterministically repair common LLM JSON formatting glitches without inventing fields:
    - Escape literal newlines/tabs inside JSON strings
    - Escape stray unescaped double quotes inside JSON string values
    - Remove trailing commas before closing '}' or ']'
    """
    src = str(text or "").replace("\u201c", "'").replace("\u201d", "'")
    out = []
    in_str = False
    escape = False
    n = len(src)

    for idx, ch in enumerate(src):
        if escape:
            out.append(ch)
            escape = False
            continue
        if in_str:
            if ch == "\\":
                out.append(ch)
                escape = True
                continue
            if ch == "\n":
                out.append("\\n")
                continue
            if ch == "\r":
                continue
            if ch == "\t":
                out.append("\\t")
                continue
            if ch == '"':
                j = idx + 1
                while j < n and src[j] in (" ", "\t", "\r", "\n"):
                    j += 1
                nxt = src[j] if j < n else ""
                if nxt in ("", ":", ",", "}", "]"):
                    in_str = False
                    out.append(ch)
                else:
                    out.append("'")
                continue
            out.append(ch)
        else:
            if ch == '"':
                in_str = True
            out.append(ch)

    repaired = "".join(out)
    repaired = re.sub(r",(\s*[}\]])", r"\1", repaired)
    return repaired


def _parse_json_response(raw, expect_dict=True):
    if expect_dict and isinstance(raw, dict):
        return raw
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("Gemini returned an empty response.")

    text = _strip_reasoning_and_fences(raw)
    if not text:
        raise ValueError("Gemini returned no JSON content.")

    candidates = [text]
    extracted = _extract_balanced_json_object(text)
    if extracted and extracted != text:
        candidates.append(extracted)

    last_err = None
    for cand in candidates:
        try:
            parsed = json.loads(cand)
            if expect_dict and not isinstance(parsed, dict):
                raise ValueError(f"Expected JSON object but got {type(parsed).__name__}.")
            return parsed
        except json.JSONDecodeError as exc:
            last_err = exc

    for cand in candidates:
        repaired = _repair_common_json_issues(cand)
        extracted_rep = _extract_balanced_json_object(repaired) or repaired
        for attempt_txt in (repaired, extracted_rep):
            try:
                parsed = json.loads(attempt_txt)
                if expect_dict and not isinstance(parsed, dict):
                    raise ValueError(f"Expected JSON object but got {type(parsed).__name__}.")
                return parsed
            except json.JSONDecodeError as exc:
                last_err = exc

    raise ValueError(f"Invalid JSON from Gemini: {last_err}") from last_err


def _normalize_category(case_type):
    if not case_type:
        return None
    cleaned = str(case_type).strip().lower().replace(" ", "_")
    aliases = {
        "missing_persons": "missing_person",
        "missing": "missing_person",
    }
    cleaned = aliases.get(cleaned, cleaned)
    return cleaned if cleaned in CASE_CATEGORY_LABELS else None


def build_scene_layout(case_data):
    if not isinstance(case_data, dict):
        return {}
    raw_room = str(case_data.get("room_type") or "study_room").strip().lower()
    template = get_room_template(raw_room)
    anchor_map = {a["anchor_id"]: a for a in template.get("anchors", [])}
    room_label = str(case_data.get("room_label") or template["room_label"]).strip()
    env_desc = str(case_data.get("scene_description") or template["furniture_layout"]).strip()

    objects = []
    furniture = []
    for clue in case_data.get("clues", [])[:4]:
        if not isinstance(clue, dict):
            continue
        nx = float(clue.get("x", 0.5))
        ny = float(clue.get("y", 0.5))
        rad = float(clue.get("hotspot_radius", 0.085))
        aid = str(clue.get("anchor_id", "")).strip()
        anchor_ref = anchor_map.get(aid, {})
        region = str(clue.get("placement_region") or _spatial_region_label(nx, ny))
        spot = str(clue.get("anchor_name") or anchor_ref.get("anchor_name") or region).strip()
        spatial_hint = str(clue.get("spatial_hint") or anchor_ref.get("spatial_hint") or "").strip()
        vis = str(clue.get("expected_visible_object") or clue.get("name") or "evidence item").strip()
        clue["placement_region"] = region
        if spatial_hint:
            clue["spatial_hint"] = spatial_hint
        if not clue.get("hotspot"):
            clue["hotspot"] = _anchor_to_hotspot_box({"x": nx, "y": ny, "hotspot_radius": rad})
        if spot and spot not in furniture:
            furniture.append(spot)
        objects.append({
            "clue_id": clue.get("clue_id", ""),
            "clue_name": clue.get("clue_name") or clue.get("name") or "",
            "anchor_id": aid,
            "anchor_name": spot,
            "furniture": spot,
            "spatial_hint": spatial_hint,
            "x": nx,
            "y": ny,
            "hotspot_radius": rad,
            "placement_region": region,
            "visual_description": vis,
            "expected_visible_object": vis,
            "hotspot": list(clue["hotspot"]),
        })

    layout = {
        "room_type": raw_room if raw_room in ROOM_TEMPLATES else template["room_type"],
        "room_label": room_label,
        "environment": env_desc,
        "furniture": furniture,
        "objects": objects,
    }
    case_data["scene_layout"] = layout
    return layout


def _bind_clues_to_room_template(case_data, strict=False):
    clues = case_data.get("clues", [])
    if not isinstance(clues, list) or len(clues) != 4:
        return False

    raw_room = str(case_data.get("room_type") or clues[0].get("room") or "study_room").strip().lower()
    if raw_room not in ROOM_TEMPLATES:
        if strict:
            return False
        raw_room = "study_room"

    template = ROOM_TEMPLATES[raw_room]
    anchors = template["anchors"]
    anchor_by_id = {a["anchor_id"]: a for a in anchors}
    bounds = template["safe_bounds"]
    case_data["room_type"] = raw_room
    case_data["room_label"] = template["room_label"]

    used_anchor_ids = set()
    all_explicit_anchors_valid = True

    for idx, clue in enumerate(clues):
        if not isinstance(clue, dict):
            return False

        cname = str(clue.get("clue_name") or clue.get("name") or f"Clue {idx + 1}").strip()
        clue["clue_id"] = str(clue.get("clue_id") or f"clue_{idx + 1}").strip()
        clue["clue_name"] = cname
        clue["name"] = cname
        clue["room"] = raw_room

        req_anchor_id = str(clue.get("anchor_id", "")).strip()
        chosen = None
        if req_anchor_id in anchor_by_id and req_anchor_id not in used_anchor_ids:
            chosen = anchor_by_id[req_anchor_id]
        else:
            all_explicit_anchors_valid = False
            if strict:
                return False
            legacy_zone = str(clue.get("zone", "")).strip()
            for cand in anchors:
                if cand["anchor_id"] not in used_anchor_ids and cand["legacy_zone"] == legacy_zone:
                    chosen = cand
                    break
            if chosen is None:
                for cand in anchors:
                    if cand["anchor_id"] not in used_anchor_ids:
                        chosen = cand
                        break

        if chosen is None:
            return False

        used_anchor_ids.add(chosen["anchor_id"])
        clue["anchor_id"] = chosen["anchor_id"]
        clue["anchor_name"] = chosen["anchor_name"]
        clue["spatial_hint"] = chosen.get("spatial_hint", "")
        clue["x"] = float(chosen["x"])
        clue["y"] = float(chosen["y"])
        clue["hotspot_radius"] = float(chosen["hotspot_radius"])
        clue["placement_region"] = _spatial_region_label(clue["x"], clue["y"])
        clue["zone"] = chosen["legacy_zone"]
        clue["hotspot"] = _anchor_to_hotspot_box(chosen)

        vis = str(clue.get("expected_visible_object", "")).strip()
        if not vis:
            vis = f"{cname} ({chosen['expected_visible_object']})"
        clue["expected_visible_object"] = vis

        if not (
            bounds["min_x"] <= clue["x"] <= bounds["max_x"]
            and bounds["min_y"] <= clue["y"] <= bounds["max_y"]
        ):
            return False

    build_scene_layout(case_data)
    return len(used_anchor_ids) == 4 and (all_explicit_anchors_valid or not strict)


def validate_case_hotspots(case_data):
    """Validate that all 4 clues bind cleanly to unique safe anchors inside a known room template."""
    return _bind_clues_to_room_template(case_data, strict=False)


_DIALOGUE_VISIBILITY_LEVELS = ("public", "guarded", "clue_gated")
_DIALOGUE_CLUE_STANCES = ("neutral", "defensive", "unaware")

_SPOILER_CONFESSION_PHRASES = (
    "actual culprit",
    "is the culprit",
    "was the culprit",
    "i am guilty",
    "i'm guilty",
    "i committed",
    "i stole the",
    "i poisoned",
    "i murdered",
    "i killed",
    "i burned the",
    "i forged",
    "i blackmailed",
    "i kidnapped",
    "i lured",
    "faked an outside break-in",
    "fake a burglary",
    "staged the break-in",
    "staged a burglary",
)

_TONE_KEYWORDS = (
    ("calm", "calm"),
    ("formal", "formal"),
    ("polite", "polite"),
    ("anxious", "anxious"),
    ("nervous", "nervous"),
    ("guarded", "guarded"),
    ("evasive", "evasive"),
    ("defensive", "defensive"),
    ("confident", "confident"),
    ("outspoken", "outspoken"),
    ("impatient", "impatient"),
    ("blunt", "blunt"),
    ("clinical", "clinical"),
    ("direct", "direct"),
    ("sharp", "sharp"),
    ("witty", "witty"),
    ("warm", "warm"),
    ("gruff", "gruff"),
    ("proud", "proud"),
    ("quiet", "quiet"),
    ("assertive", "assertive"),
)

_KNOWN_LOCATIONS = (
    "rehearsal room b",
    "living room parlor",
    "living room",
    "east breakroom",
    "breakroom",
    "front lobby",
    "outer desk",
    "kitchen pantry",
    "kitchen",
    "hallway",
    "courtyard",
    "parlor",
    "exhibition floor",
    "warehouse side gate",
    "side gate",
    "bedroom",
    "study",
    "office",
    "outside",
    "downstairs",
    "upstairs",
    "dinner",
)


def _is_spoiler_confession_text(text):
    low = " ".join(str(text or "").lower().split())
    if not low:
        return False
    return any(phrase in low for phrase in _SPOILER_CONFESSION_PHRASES)


def _sanitize_dialogue_text(text, fallback_text=""):
    cleaned = " ".join(str(text or "").strip().split())
    if not cleaned or _is_spoiler_confession_text(cleaned):
        return " ".join(str(fallback_text or "").strip().split())
    return cleaned


def _extract_alibi_hints_from_text(lines, room_label):
    joined = " ".join(str(x or "").strip() for x in (lines or []) if str(x or "").strip())
    low = joined.lower()

    time_match = re.search(r"\b(\d{1,2}(?::\d{2})?\s*(?:am|pm))\b", joined, flags=re.IGNORECASE)
    if time_match:
        time_window = time_match.group(1).upper()
    elif "all evening" in low or "entire evening" in low:
        time_window = "All evening"
    elif "all night" in low:
        time_window = "All night"
    elif "after closing" in low:
        time_window = "After closing"
    else:
        time_window = "During the incident window"

    claimed_location = ""
    for loc in _KNOWN_LOCATIONS:
        if loc in low:
            claimed_location = loc.title()
            break
    if not claimed_location:
        claimed_location = f"Elsewhere near the {str(room_label or 'estate').lower()}"

    if any(tok in low for tok in ("guests", "stagehands", "patrons", "staff", "attendant", "witness")):
        witnesses = "People nearby during the evening"
    elif any(tok in low for tok in ("alone", "gaps", "nobody")):
        witnesses = "None verified"
    else:
        witnesses = "Unverified"

    return claimed_location, time_window, witnesses


def _derive_speech_tone_and_markers(suspect):
    pers = str(suspect.get("personality", "")).strip()
    imp = str(suspect.get("first_impression", "")).strip()
    combined = f"{pers} {imp}".lower()
    tones = []
    for kw, label in _TONE_KEYWORDS:
        if kw in combined and label not in tones:
            tones.append(label)
        if len(tones) >= 3:
            break
    speech_tone = ", ".join(tones) if tones else "measured, cautious"

    markers = []
    for raw in re.split(r"[,;.]", pers):
        part = " ".join(raw.strip().split())
        if part and not _is_spoiler_confession_text(part):
            markers.append(part[:60])
        if len(markers) >= 3:
            break
    if not markers:
        markers = [f"speaks from {suspect.get('role', 'associate').lower()} perspective", "cautious under pressure"]
    return speech_tone, markers


def _extract_keywords_from_text(text, max_terms=4):
    stop = {
        "with", "that", "this", "from", "they", "them", "their", "there", "have", "been",
        "were", "about", "after", "before", "into", "around", "never", "only", "when",
        "where", "what", "which", "while", "some", "someone", "inside", "outside", "night",
        "evening", "detective", "could", "would", "should", "said", "says", "claimed",
    }
    words = []
    for tok in re.findall(r"[a-z0-9':.-]+", str(text or "").lower()):
        cleaned = tok.strip(".,!?;:'\"")
        if len(cleaned) >= 4 and cleaned not in stop and cleaned not in words:
            words.append(cleaned)
        if len(words) >= max_terms:
            break
    return words or ["case", "evening"]


def _build_default_clue_reaction(suspect, clue_name, is_linked, claimed_location):
    role_low = str(suspect.get("role", "associate")).strip().lower()
    if is_linked:
        return {
            "reaction": (
                f"I had no reason to leave anything near {clue_name}, detective—as the {role_low}, "
                f"I stayed by {claimed_location}."
            ),
            "stance": "defensive",
        }
    return {
        "reaction": f"I know nothing about {clue_name}, detective, and stayed near {claimed_location}.",
        "stance": "unaware",
    }


def _normalize_suspect_dialogue_profile(
    suspect,
    suspect_idx,
    all_suspects,
    clues,
    clue_suspect_links,
    room_label,
    victim,
):
    desc_lines = [str(d).strip() for d in suspect.get("description", []) if str(d).strip()]
    role = str(suspect.get("role", "Associate")).strip()
    relationship = str(suspect.get("relationship", "Connected to the victim")).strip()

    hint_loc, hint_time, hint_wit = _extract_alibi_hints_from_text(desc_lines, room_label)
    hint_loc_phrase = f"the {hint_loc}" if not hint_loc.lower().startswith(("the ", "a ", "an ", "my ", "outside")) else hint_loc
    hint_time_phrase = (
        hint_time[0].lower() + hint_time[1:]
        if hint_time.lower().startswith(("all ", "around ", "since ", "after ", "before ", "between ", "from "))
        else f"around {hint_time}"
    )
    fallback_alibi_stmt = (
        _sanitize_dialogue_text(
            desc_lines[2] if len(desc_lines) >= 3 else "",
            f"I was at {hint_loc_phrase} {hint_time_phrase} and had nothing to do with this.",
        )
    )
    if not fallback_alibi_stmt.lower().startswith(("i ", "i'", "my ", "around ", "at ", "during ")):
        fallback_alibi_stmt = f"I stayed at {hint_loc_phrase} {hint_time_phrase} and stayed clear of the trouble."

    raw_alibi = suspect.get("alibi")
    if not isinstance(raw_alibi, dict):
        raw_alibi = {}
    suspect["alibi"] = {
        "claimed_location": _sanitize_dialogue_text(raw_alibi.get("claimed_location"), hint_loc),
        "time_window": _sanitize_dialogue_text(raw_alibi.get("time_window"), hint_time),
        "witnesses": _sanitize_dialogue_text(raw_alibi.get("witnesses"), hint_wit),
        "statement": _sanitize_dialogue_text(raw_alibi.get("statement"), fallback_alibi_stmt),
    }

    fallback_motive = (
        f"Whatever personal pressures I carry as the {role.lower()}, they give me no reason to commit a crime."
    )
    if len(desc_lines) >= 2 and not _is_spoiler_confession_text(desc_lines[1]):
        mid_line = desc_lines[1].strip()
        if mid_line.lower().startswith(("i ", "i'", "my ", "everyone ")):
            fallback_motive = mid_line
    suspect["motive_summary"] = _sanitize_dialogue_text(suspect.get("motive_summary"), fallback_motive)

    victim_short = str(victim or "the victim").split(",")[0].strip() or "the victim"
    fallback_victim_opinion = f"I knew {victim_short} through my work ({relationship.lower()}), and this situation is troubling."
    suspect["victim_opinion"] = _sanitize_dialogue_text(suspect.get("victim_opinion"), fallback_victim_opinion)

    derived_tone, derived_markers = _derive_speech_tone_and_markers(suspect)
    suspect["speech_tone"] = _sanitize_dialogue_text(suspect.get("speech_tone"), derived_tone)
    raw_markers = suspect.get("personality_markers")
    cleaned_markers = []
    if isinstance(raw_markers, list):
        for m in raw_markers[:4]:
            cm = _sanitize_dialogue_text(m, "")
            if cm and cm not in cleaned_markers:
                cleaned_markers.append(cm)
    suspect["personality_markers"] = cleaned_markers or derived_markers

    clue_names = [str(c.get("name") or c.get("clue_name") or "").strip() for c in (clues or [])]
    valid_clue_set = {cn for cn in clue_names if cn}
    linked_clues_for_sid = set()
    for link in (clue_suspect_links or []):
        if isinstance(link, dict) and suspect_idx in (link.get("suspect_indices") or []):
            cn = str(link.get("clue", "")).strip()
            if cn in valid_clue_set:
                linked_clues_for_sid.add(cn)

    raw_kitems = suspect.get("knowledge_items")
    cleaned_kitems = []
    if isinstance(raw_kitems, list):
        for item in raw_kitems[:6]:
            if not isinstance(item, dict):
                continue
            text = _sanitize_dialogue_text(item.get("text"), "")
            if not text:
                continue
            topic = str(item.get("topic", "general")).strip().lower() or "general"
            vis = str(item.get("visibility", "public")).strip().lower()
            if vis not in _DIALOGUE_VISIBILITY_LEVELS:
                vis = "public"
            req_clue = str(item.get("required_clue", "")).strip()
            if vis == "clue_gated" and req_clue not in valid_clue_set:
                vis = "guarded"
                req_clue = ""
            elif vis != "clue_gated":
                req_clue = ""
            raw_kw = item.get("keywords")
            kws = []
            if isinstance(raw_kw, list):
                for k in raw_kw[:6]:
                    ck = str(k or "").strip().lower()
                    if ck and ck not in kws:
                        kws.append(ck)
            if not kws:
                kws = _extract_keywords_from_text(f"{topic} {text}")
            cleaned_kitems.append({
                "topic": topic,
                "keywords": kws,
                "text": text,
                "visibility": vis,
                "required_clue": req_clue,
            })

    existing_topics = {it["topic"] for it in cleaned_kitems}
    alibi_obj = suspect["alibi"]
    default_kitems = [
        {
            "topic": "role",
            "keywords": _extract_keywords_from_text(f"{role} {relationship}"),
            "text": f"As the {role}, my connection here is straightforward: {relationship.lower()}.",
            "visibility": "public",
            "required_clue": "",
        },
        {
            "topic": "alibi",
            "keywords": _extract_keywords_from_text(
                f"where when alibi {alibi_obj['claimed_location']} {alibi_obj['time_window']}"
            ),
            "text": alibi_obj["statement"],
            "visibility": "public",
            "required_clue": "",
        },
        {
            "topic": "motive",
            "keywords": _extract_keywords_from_text(f"motive why secret {suspect['motive_summary']}"),
            "text": suspect["motive_summary"],
            "visibility": "guarded",
            "required_clue": "",
        },
    ]
    for d_item in default_kitems:
        if d_item["topic"] not in existing_topics and len(cleaned_kitems) < 4:
            cleaned_kitems.append(d_item)
            existing_topics.add(d_item["topic"])
    if not any(it["topic"] == "clue_context" for it in cleaned_kitems):
        for cn in sorted(linked_clues_for_sid)[:2]:
            if len(cleaned_kitems) >= 6:
                break
            cleaned_kitems.append({
                "topic": "clue_context",
                "keywords": _extract_keywords_from_text(cn),
                "text": (
                    f"Even if {cn} looks connected to my routine, I stayed at {alibi_obj['claimed_location']}."
                ),
                "visibility": "clue_gated",
                "required_clue": cn,
            })
    suspect["knowledge_items"] = cleaned_kitems

    raw_reactions = suspect.get("clue_reactions")
    reaction_map = {}
    if isinstance(raw_reactions, dict):
        for cn, val in raw_reactions.items():
            c_key = str(cn or "").strip()
            if c_key not in valid_clue_set:
                continue
            if isinstance(val, dict):
                r_txt = _sanitize_dialogue_text(val.get("reaction"), "")
                stance = str(val.get("stance", "neutral")).strip().lower()
            else:
                r_txt = _sanitize_dialogue_text(val, "")
                stance = "defensive" if c_key in linked_clues_for_sid else "neutral"
            if stance not in _DIALOGUE_CLUE_STANCES:
                stance = "defensive" if c_key in linked_clues_for_sid else "neutral"
            if r_txt:
                reaction_map[c_key] = {"reaction": r_txt, "stance": stance}
    elif isinstance(raw_reactions, list):
        for item in raw_reactions:
            if not isinstance(item, dict):
                continue
            c_key = str(item.get("clue_name") or item.get("clue") or "").strip()
            if c_key not in valid_clue_set:
                continue
            r_txt = _sanitize_dialogue_text(item.get("reaction"), "")
            stance = str(item.get("stance", "neutral")).strip().lower()
            if stance not in _DIALOGUE_CLUE_STANCES:
                stance = "defensive" if c_key in linked_clues_for_sid else "neutral"
            if r_txt:
                reaction_map[c_key] = {"reaction": r_txt, "stance": stance}

    final_reactions = {}
    claimed_loc = suspect["alibi"]["claimed_location"]
    for cn in clue_names:
        if not cn:
            continue
        if cn in reaction_map:
            final_reactions[cn] = reaction_map[cn]
        else:
            final_reactions[cn] = _build_default_clue_reaction(
                suspect, cn, cn in linked_clues_for_sid, claimed_loc
            )
    suspect["clue_reactions"] = final_reactions

    raw_notes = suspect.get("other_suspect_notes")
    notes_map = {}
    if isinstance(raw_notes, dict):
        for k, v in raw_notes.items():
            try:
                other_idx = int(k)
            except (TypeError, ValueError):
                continue
            if 0 <= other_idx < len(all_suspects) and other_idx != suspect_idx:
                txt = _sanitize_dialogue_text(v, "")
                if txt:
                    notes_map[str(other_idx)] = txt
    elif isinstance(raw_notes, list):
        for item in raw_notes:
            if not isinstance(item, dict):
                continue
            try:
                other_idx = int(item.get("suspect_index"))
            except (TypeError, ValueError):
                continue
            if 0 <= other_idx < len(all_suspects) and other_idx != suspect_idx:
                txt = _sanitize_dialogue_text(item.get("opinion"), "")
                if txt:
                    notes_map[str(other_idx)] = txt

    for other_idx, other in enumerate(all_suspects):
        if other_idx == suspect_idx:
            continue
        key = str(other_idx)
        if key not in notes_map:
            oname = str(other.get("name", f"Suspect {other_idx + 1}")).strip()
            orole = str(other.get("role", "associate")).strip().lower()
            notes_map[key] = f"I mostly kept to myself and cannot vouch for what {oname} ({orole}) did tonight."
    suspect["other_suspect_notes"] = notes_map

    raw_unknown = suspect.get("unknown_topics")
    cleaned_unknown = []
    if isinstance(raw_unknown, list):
        for ut in raw_unknown[:6]:
            cut = _sanitize_dialogue_text(ut, "")
            if cut and cut not in cleaned_unknown:
                cleaned_unknown.append(cut)
    if len(cleaned_unknown) < 2:
        for other_idx, other in enumerate(all_suspects):
            if other_idx != suspect_idx:
                oname = str(other.get("name", f"Suspect {other_idx + 1}")).split()[0]
                cand = f"{oname}'s private whereabouts"
                if cand not in cleaned_unknown:
                    cleaned_unknown.append(cand)
        if room_label and len(cleaned_unknown) < 3:
            cand_room = f"unwitnessed events inside the {room_label.lower()}"
            if cand_room not in cleaned_unknown:
                cleaned_unknown.append(cand_room)
    suspect["unknown_topics"] = cleaned_unknown[:5]


def _normalize_case_dialogue_profiles(case_data):
    if not isinstance(case_data, dict):
        return case_data
    suspects = case_data.get("suspects", [])
    if not isinstance(suspects, list):
        return case_data
    clues = case_data.get("clues", [])
    cs_links = case_data.get("clue_suspect_links", [])
    room_label = case_data.get("room_label") or get_room_template(case_data.get("room_type")).get("room_label", "Room")
    victim = case_data.get("victim", "")
    for idx, suspect in enumerate(suspects):
        if isinstance(suspect, dict):
            _normalize_suspect_dialogue_profile(
                suspect,
                idx,
                suspects,
                clues,
                cs_links,
                room_label,
                victim,
            )
    return case_data


def _case_fallback(reason="", exclude_title=None, case_type=None):
    """Return an offline case matching case_type strictly without silent category swaps."""
    norm_type = _normalize_category(case_type)
    if norm_type is not None:
        pool = [c for c in OFFLINE_CASES if c.get("category") == norm_type]
    else:
        pool = list(OFFLINE_CASES)

    if not pool:
        pool = [DEFAULT_CASE]

    candidates = [c for c in pool if not exclude_title or c["title"] != exclude_title]
    if not candidates:
        candidates = pool

    chosen = candidates[0] if (exclude_title is None and norm_type is not None) else random.choice(candidates)
    case = json.loads(json.dumps(chosen))
    case.setdefault("scene_description", case.get("description", "A mysterious mansion room at night."))
    validate_case_hotspots(case)
    _normalize_case_dialogue_profiles(case)
    if reason:
        case["_fallback_reason"] = reason
    return case


ACTIVE_CASE = _case_fallback(case_type="theft")



def _room_prompt_reference():
    lines = []
    for rtype, tmpl in ROOM_TEMPLATES.items():
        alist = ", ".join(
            f"{a['anchor_id']} ({a['anchor_name']} @ x={a['x']}, y={a['y']})"
            for a in tmpl["anchors"]
        )
        lines.append(f"- {rtype}: {alist}")
    return "\n".join(lines)


CORE_CASE_PROMPT = f"""Mystery writer for AI Detective. Return ONLY valid JSON (no markdown).
Choose ONE room_type from the predefined rooms below and bind each of the 4 clues to one DISTINCT anchor_id in that chosen room.

PREDEFINED ROOMS AND FIXED ANCHORS:
{_room_prompt_reference()}

Schema:
{{
  "title": "short original title",
  "category": "theft | murder | arson | missing_person | blackmail | fraud",
  "room_type": "study_room | bedroom | kitchen | living_room | office | hallway",
  "victim": "victim name and brief 1-line situation",
  "description": "Clear mystery summary in simple everyday English (75-110 words, 3 short paragraphs using \\n\\n).",
  "scene_description": "Wide-angle room visual matching room_type and placing each expected_visible_object at its anchor furniture",
  "culprit_index": 0,
  "suspects": [
    {{
      "name": "...",
      "gender": "woman or man",
      "age": 30,
      "role": "...",
      "relationship": "how they know victim",
      "hidden_facts": "secret truth for roleplay",
      "description": ["fact 1", "fact 2", "fact 3"]
    }}
  ],
  "clues": [
    {{
      "clue_id": "clue_1",
      "clue_name": "...",
      "room": "same room_type",
      "anchor_id": "exact anchor_id from chosen room_type",
      "expected_visible_object": "clear physical object appearance visible at that anchor",
      "description": ["line 1", "line 2", "line 3"],
      "examine_detail": "closer observation revealed on examine"
    }}
  ],
  "solution_summary": "2-3 simple sentences explaining culprit, clues, and why the other two suspects are innocent.",
  "key_evidence": ["point 1", "point 2", "point 3", "point 4"]
}}
RULES: Simple everyday English. Exactly 3 suspects and 4 clues. All 4 clues must share ONE room_type and use 4 DIFFERENT valid anchor_ids from that room. Never invent anchor_ids or raw pixel coordinates. Never use unescaped double quotes inside JSON strings (use single quotes if quoting speech). Factual spoiler-free descriptions."""

ENRICH_CASE_PROMPT = """Enrich these 3 detective suspects with profile details, structured dialogue knowledge, and clue links. Return ONLY valid JSON (no markdown):
{
  "suspects_extra": [
    {
      "occupation": "brief job title",
      "personality": "1 short neutral sentence",
      "background": "1-2 short neutral sentences",
      "first_impression": "1 short neutral sentence without revealing guilt",
      "appearance": "hair, eyes, build, face details for portrait art",
      "clothing": "specific outfit details",
      "alibi": {
        "claimed_location": "short room or place name",
        "time_window": "short time window",
        "witnesses": "who can vouch or None",
        "statement": "1 short first-person sentence stating alibi"
      },
      "motive_summary": "1 short first-person sentence on personal worry or motive without confessing",
      "victim_opinion": "1 short first-person sentence on the victim",
      "speech_tone": "2-3 tone words",
      "personality_markers": ["short marker 1", "short marker 2"],
      "knowledge_items": [
        {
          "topic": "role | alibi | motive | observation | clue_context",
          "keywords": ["kw1", "kw2", "kw3"],
          "text": "1 short isolated sentence of what ONLY this suspect knows",
          "visibility": "public | guarded | clue_gated",
          "required_clue": "exact clue name if clue_gated else empty string"
        }
      ],
      "clue_reactions": [
        {"clue_name": "exact clue name", "reaction": "1 short sentence in character without confessing", "stance": "neutral | defensive | unaware"}
      ],
      "other_suspect_notes": [
        {"suspect_index": 0, "opinion": "1 short sentence about that other suspect"}
      ],
      "unknown_topics": ["outside topic 1", "outside topic 2"]
    }
  ],
  "deduction_links": [
    {"clues": ["exact clue 1", "exact clue 2"], "explanation": "short logical connection"}
  ],
  "clue_suspect_links": [
    {"clue": "exact clue name", "suspect_indices": [0], "explanation": "why relevant"}
  ]
}
RULES: Keep every item concise (1 short sentence). Each suspect ONLY knows what they personally did, saw, or heard; never leak another suspect's secrets or rooms they did not enter. NEVER confess or reveal who the culprit is in any suspect dialogue field."""

_CORE_CASE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "title": {"type": "STRING"},
        "category": {"type": "STRING"},
        "room_type": {"type": "STRING"},
        "victim": {"type": "STRING"},
        "description": {"type": "STRING"},
        "scene_description": {"type": "STRING"},
        "culprit_index": {"type": "INTEGER"},
        "suspects": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "name": {"type": "STRING"},
                    "gender": {"type": "STRING"},
                    "age": {"type": "INTEGER"},
                    "role": {"type": "STRING"},
                    "relationship": {"type": "STRING"},
                    "hidden_facts": {"type": "STRING"},
                    "description": {"type": "ARRAY", "items": {"type": "STRING"}},
                },
                "required": ["name", "gender", "age", "role", "relationship", "hidden_facts", "description"],
            },
        },
        "clues": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "clue_id": {"type": "STRING"},
                    "clue_name": {"type": "STRING"},
                    "room": {"type": "STRING"},
                    "anchor_id": {"type": "STRING"},
                    "expected_visible_object": {"type": "STRING"},
                    "description": {"type": "ARRAY", "items": {"type": "STRING"}},
                    "examine_detail": {"type": "STRING"},
                },
                "required": ["clue_id", "clue_name", "room", "anchor_id", "expected_visible_object", "description", "examine_detail"],
            },
        },
        "solution_summary": {"type": "STRING"},
        "key_evidence": {"type": "ARRAY", "items": {"type": "STRING"}},
    },
    "required": [
        "title", "category", "room_type", "victim", "description",
        "scene_description", "culprit_index", "suspects", "clues",
        "solution_summary", "key_evidence",
    ],
}

_ENRICH_CASE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "suspects_extra": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "occupation": {"type": "STRING"},
                    "personality": {"type": "STRING"},
                    "background": {"type": "STRING"},
                    "first_impression": {"type": "STRING"},
                    "appearance": {"type": "STRING"},
                    "clothing": {"type": "STRING"},
                    "alibi": {
                        "type": "OBJECT",
                        "properties": {
                            "claimed_location": {"type": "STRING"},
                            "time_window": {"type": "STRING"},
                            "witnesses": {"type": "STRING"},
                            "statement": {"type": "STRING"},
                        },
                        "required": ["claimed_location", "time_window", "witnesses", "statement"],
                    },
                    "motive_summary": {"type": "STRING"},
                    "victim_opinion": {"type": "STRING"},
                    "speech_tone": {"type": "STRING"},
                    "personality_markers": {"type": "ARRAY", "items": {"type": "STRING"}},
                    "knowledge_items": {
                        "type": "ARRAY",
                        "items": {
                            "type": "OBJECT",
                            "properties": {
                                "topic": {"type": "STRING"},
                                "keywords": {"type": "ARRAY", "items": {"type": "STRING"}},
                                "text": {"type": "STRING"},
                                "visibility": {"type": "STRING"},
                                "required_clue": {"type": "STRING"},
                            },
                            "required": ["topic", "keywords", "text", "visibility", "required_clue"],
                        },
                    },
                    "clue_reactions": {
                        "type": "ARRAY",
                        "items": {
                            "type": "OBJECT",
                            "properties": {
                                "clue_name": {"type": "STRING"},
                                "reaction": {"type": "STRING"},
                                "stance": {"type": "STRING"},
                            },
                            "required": ["clue_name", "reaction", "stance"],
                        },
                    },
                    "other_suspect_notes": {
                        "type": "ARRAY",
                        "items": {
                            "type": "OBJECT",
                            "properties": {
                                "suspect_index": {"type": "INTEGER"},
                                "opinion": {"type": "STRING"},
                            },
                            "required": ["suspect_index", "opinion"],
                        },
                    },
                    "unknown_topics": {"type": "ARRAY", "items": {"type": "STRING"}},
                },
                "required": [
                    "occupation", "personality", "background", "first_impression", "appearance", "clothing",
                    "alibi", "motive_summary", "victim_opinion", "speech_tone", "personality_markers",
                    "knowledge_items", "clue_reactions", "other_suspect_notes", "unknown_topics",
                ],
            },
        },
        "deduction_links": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "clues": {"type": "ARRAY", "items": {"type": "STRING"}},
                    "explanation": {"type": "STRING"},
                },
                "required": ["clues", "explanation"],
            },
        },
        "clue_suspect_links": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "clue": {"type": "STRING"},
                    "suspect_indices": {"type": "ARRAY", "items": {"type": "INTEGER"}},
                    "explanation": {"type": "STRING"},
                },
                "required": ["clue", "suspect_indices", "explanation"],
            },
        },
    },
    "required": ["suspects_extra", "deduction_links", "clue_suspect_links"],
}

_STORY_BOOK_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "pages": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "heading": {"type": "STRING"},
                    "text": {"type": "STRING"},
                },
                "required": ["heading", "text"],
            },
        },
    },
    "required": ["pages"],
}

_VISION_CHECK_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "room_matches": {"type": "BOOLEAN"},
        "missing_anchors": {"type": "ARRAY", "items": {"type": "STRING"}},
        "reason": {"type": "STRING"},
    },
    "required": ["room_matches", "missing_anchors", "reason"],
}


def _is_deadline_or_timeout_error(exc):
    msg = str(exc or "").upper()
    return (
        "504" in msg
        or "DEADLINE_EXCEEDED" in msg
        or "TIMED OUT" in msg
        or "TIMEOUT" in msg
    )


def _is_quota_exceeded_error(exc):
    if exc is None:
        return False
    status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    if status == 429:
        return True
    msg = str(exc or "").upper()
    return any(
        tok in msg
        for tok in (
            "429",
            "RESOURCE_EXHAUSTED",
            "EXCEEDED YOUR CURRENT QUOTA",
            "QUOTA",
            "RATE_LIMIT",
            "RATE LIMIT",
            "TOO MANY REQUESTS",
            "DAILY LIMIT",
            "GENERATEREQUESTSPERDAY",
        )
    )


def _extract_gemini_response_text(resp):
    if resp is None:
        return ""
    txt = getattr(resp, "text", None)
    if isinstance(txt, str) and txt.strip():
        return txt
    parsed = getattr(resp, "parsed", None)
    if isinstance(parsed, dict):
        return parsed
    parts_txt = []
    for cand in (getattr(resp, "candidates", None) or []):
        content = getattr(cand, "content", None)
        for part in (getattr(content, "parts", None) or []):
            ptxt = getattr(part, "text", None)
            if isinstance(ptxt, str) and ptxt:
                parts_txt.append(ptxt)
    return "".join(parts_txt)


def _gemini_generate_json(prompt, temperature=0.75, max_output_tokens=2600, response_schema=None, contents=None):
    if _client is None:
        raise RuntimeError("Gemini client not configured")
    config = {
        "temperature": temperature,
        "response_mime_type": "application/json",
        "max_output_tokens": max_output_tokens,
    }
    if response_schema is not None:
        config["response_schema"] = response_schema
    if "2.5" in (MODEL_NAME or ""):
        config["thinking_config"] = {"thinking_budget": 0}

    req_contents = contents if contents is not None else [{"role": "user", "parts": [{"text": prompt}]}]
    resp = None
    for _ in range(3):
        try:
            resp = _client.models.generate_content(
                model=MODEL_NAME,
                contents=req_contents,
                config=config,
            )
            break
        except Exception as exc:
            err_l = str(exc).lower()
            if "thinking_config" in config and ("thinking" in err_l or isinstance(exc, TypeError)):
                config.pop("thinking_config", None)
                continue
            if "response_schema" in config and (
                "response_schema" in err_l or "schema" in err_l or isinstance(exc, TypeError)
            ):
                config.pop("response_schema", None)
                continue
            raise

    raw_text = _extract_gemini_response_text(resp)
    return _parse_json_response(raw_text, expect_dict=True)


def _validate_and_normalize_case(data, norm_type=None, exclude_title=None):
    if not isinstance(data, dict):
        raise ValueError("Case payload must be a JSON object.")

    title = str(data.get("title", "")).strip()
    description = str(data.get("description", "")).strip()
    victim = str(data.get("victim", "")).strip()
    scene_description = str(data.get("scene_description", "")).strip()
    solution_summary = str(data.get("solution_summary", "")).strip()
    raw_ci = data.get("culprit_index", -1)
    if isinstance(raw_ci, bool):
        culprit_index = -1
    else:
        try:
            culprit_index = int(raw_ci) if raw_ci is not None else -1
        except (TypeError, ValueError):
            culprit_index = -1

    suspects = data.get("suspects", [])
    clues = data.get("clues", [])
    deduction_links = data.get("deduction_links", [])
    clue_suspect_links = data.get("clue_suspect_links", [])
    key_evidence = data.get("key_evidence", [])

    if not title or (exclude_title and title.lower() == exclude_title.lower()):
        raise ValueError("Missing or repeated case title.")
    if not description or len(description) < 20:
        raise ValueError("Missing or incomplete description.")
    if not victim:
        raise ValueError("Missing victim description.")
    if not solution_summary or len(solution_summary) < 12:
        raise ValueError("Missing or incomplete solution_summary.")
    if culprit_index not in (0, 1, 2):
        raise ValueError("culprit_index must be 0, 1, or 2.")
    if not isinstance(suspects, list) or len(suspects) != 3:
        raise ValueError("Exactly 3 suspects are required.")
    if not isinstance(clues, list) or len(clues) != 4:
        raise ValueError("Exactly 4 clues are required.")
    if any(not isinstance(s, dict) for s in suspects):
        raise ValueError("Each suspect must be an object.")
    if any(not isinstance(c, dict) for c in clues):
        raise ValueError("Each clue must be an object.")

    raw_room = str(data.get("room_type") or clues[0].get("room") or "study_room").strip().lower()
    if raw_room not in ROOM_TEMPLATES:
        raw_room = "study_room"
    template = ROOM_TEMPLATES[raw_room]
    anchors = template["anchors"]
    anchor_by_id = {a["anchor_id"]: a for a in anchors}
    used_anchors = set()

    cleaned_clues = []
    for idx, clue in enumerate(clues):
        name = str(clue.get("clue_name") or clue.get("name") or "").strip()
        lines = clue.get("description", [])
        if not name:
            raise ValueError("A clue is missing its name.")
        if not isinstance(lines, list) or len(lines) == 0:
            raise ValueError(f"Clue '{name}' is missing description lines.")
        norm_lines = [str(line).strip() for line in lines[:3] if str(line).strip()]
        while len(norm_lines) < 3:
            norm_lines.append(f"Further detail ties {name} to the events of the evening.")

        req_anchor = str(clue.get("anchor_id", "")).strip()
        if req_anchor in anchor_by_id and req_anchor not in used_anchors:
            anchor = anchor_by_id[req_anchor]
        else:
            legacy_zone = str(clue.get("zone", "")).strip()
            anchor = next(
                (a for a in anchors if a["anchor_id"] not in used_anchors and a["legacy_zone"] == legacy_zone),
                None,
            ) or next(a for a in anchors if a["anchor_id"] not in used_anchors)
        used_anchors.add(anchor["anchor_id"])

        examine_detail = str(clue.get("examine_detail", "")).strip()
        if not examine_detail:
            examine_detail = f"Looking closely at {name}, fine marks confirm it relates directly to someone inside the room."
        expected_obj = str(clue.get("expected_visible_object", "")).strip() or f"{name} ({anchor['expected_visible_object']})"

        cleaned_clues.append({
            "clue_id": str(clue.get("clue_id") or f"clue_{idx + 1}").strip(),
            "clue_name": name,
            "name": name,
            "room": raw_room,
            "anchor_id": anchor["anchor_id"],
            "anchor_name": anchor["anchor_name"],
            "x": float(anchor["x"]),
            "y": float(anchor["y"]),
            "hotspot_radius": float(anchor["hotspot_radius"]),
            "expected_visible_object": expected_obj,
            "zone": anchor["legacy_zone"],
            "hotspot": _anchor_to_hotspot_box(anchor),
            "description": norm_lines[:3],
            "examine_detail": examine_detail,
        })

    clue_names = {c["name"] for c in cleaned_clues}
    cleaned_deduction_links = []
    if isinstance(deduction_links, list):
        for link in deduction_links:
            if not isinstance(link, dict):
                continue
            lc = link.get("clues", [])
            exp = str(link.get("explanation", "")).strip()
            if isinstance(lc, list) and len(lc) == 2 and lc[0] != lc[1] and all(x in clue_names for x in lc) and exp:
                cleaned_deduction_links.append({"clues": lc, "explanation": exp})

    cleaned_clue_suspect_links = []
    if isinstance(clue_suspect_links, list):
        for link in clue_suspect_links:
            if not isinstance(link, dict):
                continue
            cn = link.get("clue", "")
            sidx = link.get("suspect_indices", [])
            exp = str(link.get("explanation", "")).strip()
            if (
                cn in clue_names
                and isinstance(sidx, list)
                and sidx
                and all(isinstance(i, int) and not isinstance(i, bool) and i in (0, 1, 2) for i in sidx)
                and exp
            ):
                cleaned_clue_suspect_links.append({"clue": cn, "suspect_indices": sidx, "explanation": exp})

    cleaned_suspects = []
    for idx, suspect in enumerate(suspects):
        name = str(suspect.get("name", "")).strip()
        role = str(suspect.get("role", "")).strip()
        lines = suspect.get("description", [])
        if not name or not role:
            raise ValueError("Each suspect needs a name and role.")
        if not isinstance(lines, list) or not lines:
            raise ValueError(f"Suspect '{name}' needs description lines.")
        norm_lines = [str(line).strip() for line in lines[:3] if str(line).strip()]
        while len(norm_lines) < 3:
            norm_lines.append(f"{name} serves as the {role} and was inside the building tonight.")

        gender = str(suspect.get("gender", "man" if idx != 0 else "woman")).strip().lower()
        if gender in ("female", "f"):
            gender = "woman"
        elif gender in ("male", "m"):
            gender = "man"
        if gender not in ("woman", "man"):
            gender = "woman" if idx == 0 else "man"

        try:
            age = int(suspect.get("age", 34 + idx * 5))
        except (TypeError, ValueError):
            age = 34 + idx * 5
        age = max(19, min(78, age))

        default_app = (
            "composed gaze, neat hair, sharp features"
            if gender == "woman"
            else "sharp eyes, neatly styled hair, serious expression"
        )
        default_cloth = f"tailored evening attire suited for a {role}"
        appearance = str(suspect.get("appearance", "")).strip() or default_app
        clothing = str(suspect.get("clothing", "")).strip() or default_cloth

        cleaned_suspect = {
            "name": name,
            "role": role,
            "occupation": str(suspect.get("occupation", role)).strip() or role,
            "relationship": str(suspect.get("relationship", "Connected to the victim")).strip(),
            "personality": str(suspect.get("personality", norm_lines[0])).strip(),
            "background": str(suspect.get("background", " ".join(norm_lines[:2]))).strip(),
            "first_impression": str(suspect.get("first_impression", norm_lines[2])).strip(),
            "hidden_facts": str(suspect.get("hidden_facts", " ".join(norm_lines))).strip(),
            "gender": gender,
            "age": age,
            "appearance": appearance,
            "clothing": clothing,
            "description": norm_lines[:3],
        }
        for dkey in (
            "alibi",
            "motive_summary",
            "victim_opinion",
            "speech_tone",
            "personality_markers",
            "knowledge_items",
            "clue_reactions",
            "other_suspect_notes",
            "unknown_topics",
        ):
            if dkey in suspect:
                cleaned_suspect[dkey] = suspect[dkey]
        cleaned_suspects.append(cleaned_suspect)

    if not isinstance(key_evidence, list) or not key_evidence:
        key_evidence = [l["explanation"] for l in cleaned_deduction_links[:2]] + [
            f"{c['name']}: {c['description'][0]}" for c in cleaned_clues[:2]
        ]

    final_category = norm_type or _normalize_category(data.get("category")) or "theft"
    candidate = {
        "title": title,
        "category": final_category,
        "room_type": raw_room,
        "room_label": template["room_label"],
        "victim": victim,
        "description": description,
        "scene_description": scene_description or template["furniture_layout"],
        "culprit_index": culprit_index,
        "suspects": cleaned_suspects,
        "clues": cleaned_clues,
        "deduction_links": cleaned_deduction_links,
        "clue_suspect_links": cleaned_clue_suspect_links,
        "solution_summary": solution_summary or f"{cleaned_suspects[culprit_index]['name']} committed the crime using their access to the scene.",
        "key_evidence": [str(item) for item in key_evidence[:4]],
    }
    candidate["_hotspots_verified"] = validate_case_hotspots(candidate)
    if not candidate["_hotspots_verified"]:
        raise ValueError("Generated clues could not be bound cleanly to room anchors.")
    build_scene_layout(candidate)
    _normalize_case_dialogue_profiles(candidate)
    return candidate


def validate_scene_with_vision(image_path, case_data):
    clues = (case_data or {}).get("clues", [])
    if not image_path or not os.path.isfile(image_path) or not clues:
        return {"checked": False, "valid": False, "room_matches": False, "missing_anchors": [c.get("anchor_id", "") for c in clues], "reason": "Image missing"}

    if _client is None or genai is None:
        return {"checked": False, "valid": True, "room_matches": True, "missing_anchors": [], "reason": "Vision client unavailable"}

    try:
        from google.genai import types as genai_types
    except Exception:
        return {"checked": False, "valid": True, "room_matches": True, "missing_anchors": [], "reason": "Vision types unavailable"}

    ext = os.path.splitext(image_path)[1].lower()
    mime = "image/png" if ext == ".png" else ("image/webp" if ext == ".webp" else "image/jpeg")
    try:
        with open(image_path, "rb") as f:
            img_bytes = f.read()
    except OSError as exc:
        return {"checked": False, "valid": False, "room_matches": False, "missing_anchors": [], "reason": str(exc)}

    room_type = case_data.get("room_type") or clues[0].get("room", "study_room")
    tmpl = get_room_template(room_type)
    anchor_lines = "\n".join(
        f"- {c.get('anchor_id')}: {c.get('clue_name') or c.get('name')} near normalized (x={c.get('x')}, y={c.get('y')}) — expected: {c.get('expected_visible_object')}"
        for c in clues
    )
    prompt = (
        f"Inspect this detective game crime scene image.\n"
        f"Expected room: {tmpl['room_label']} ({room_type}). Layout: {tmpl['furniture_layout']}\n"
        f"Expected clue objects at normalized (0..1, 0..1) positions:\n{anchor_lines}\n"
        "Verify strictly:\n"
        "1. Does the room clearly match the expected interior room type without text or UI overlays?\n"
        "2. Is each listed clue object clearly recognizable and located near its expected normalized region?\n"
        "List every anchor_id whose expected clue object is missing, blurred beyond recognition, or placed in the wrong region.\n"
        'Return ONLY JSON: {"room_matches": true, "missing_anchors": ["anchor_id_if_clearly_absent"], "reason": "short summary"}'
    )
    try:
        parsed = _gemini_generate_json(
            prompt,
            temperature=0.1,
            max_output_tokens=300,
            response_schema=_VISION_CHECK_SCHEMA,
            contents=[
                genai_types.Part.from_bytes(data=img_bytes, mime_type=mime),
                prompt,
            ],
        )
        room_ok = bool(parsed.get("room_matches", True))
        valid_ids = {c.get("anchor_id") for c in clues}
        missing = [str(a).strip() for a in (parsed.get("missing_anchors") or []) if str(a).strip() in valid_ids]
        is_valid = room_ok and len(missing) == 0
        return {
            "checked": True,
            "valid": is_valid,
            "room_matches": room_ok,
            "missing_anchors": missing,
            "reason": str(parsed.get("reason", "")).strip(),
        }
    except Exception as exc:
        print(f"Scene vision validation skipped safely: {exc}")
        return {"checked": False, "valid": True, "room_matches": True, "missing_anchors": [], "reason": str(exc)}


def _enrich_case_stage2(candidate):
    """Best-effort compact Stage 2 enrichment for portrait details, dialogue knowledge & deduction links.
    Never fails Stage 1 if Gemini times out or returns partial JSON.
    """
    if _client is None:
        return _normalize_case_dialogue_profiles(candidate)
    suspect_brief = "\n".join(
        f"{i}. {s['name']} ({s['gender']}, age {s['age']}, {s['role']}, relationship: {s.get('relationship', '')}): {' '.join(s['description'])}"
        for i, s in enumerate(candidate.get("suspects", []))
    )
    clue_names = [c["name"] for c in candidate.get("clues", [])]
    clue_brief = "\n".join(
        f"- {c['name']}: {(c.get('description') or [''])[0]}"
        for c in candidate.get("clues", [])
    )
    stage2_prompt = (
        f"{ENRICH_CASE_PROMPT}\n\n"
        f"Case: {candidate['title']} ({candidate['category']})\n"
        f"Room: {candidate.get('room_label', candidate.get('room_type', ''))}\n"
        f"Victim: {candidate.get('victim', '')}\n"
        f"Suspects:\n{suspect_brief}\n"
        f"Clue names: {json.dumps(clue_names)}\n"
        f"Clues:\n{clue_brief}"
    )
    try:
        extra = _gemini_generate_json(
            stage2_prompt,
            temperature=0.45,
            max_output_tokens=2400,
            response_schema=_ENRICH_CASE_SCHEMA,
        )
        s_extra = extra.get("suspects_extra", [])
        if isinstance(s_extra, list):
            for idx, item in enumerate(s_extra[:3]):
                if idx < len(candidate["suspects"]) and isinstance(item, dict):
                    target = candidate["suspects"][idx]
                    for field in ("occupation", "personality", "background", "first_impression", "appearance", "clothing"):
                        val = str(item.get(field, "")).strip()
                        if val:
                            target[field] = val
                    for sfield in ("motive_summary", "victim_opinion", "speech_tone"):
                        val = str(item.get(sfield, "")).strip()
                        if val:
                            target[sfield] = val
                    if isinstance(item.get("alibi"), dict) and item["alibi"]:
                        target["alibi"] = item["alibi"]
                    for lfield in ("personality_markers", "knowledge_items", "clue_reactions", "other_suspect_notes", "unknown_topics"):
                        val = item.get(lfield)
                        if isinstance(val, (list, dict)) and val:
                            target[lfield] = val
        valid_clues = set(clue_names)
        d_links = extra.get("deduction_links", [])
        if isinstance(d_links, list):
            cleaned_d = []
            for link in d_links:
                if isinstance(link, dict):
                    lc = link.get("clues", [])
                    exp = str(link.get("explanation", "")).strip()
                    if isinstance(lc, list) and len(lc) == 2 and lc[0] != lc[1] and all(x in valid_clues for x in lc) and exp:
                        cleaned_d.append({"clues": lc, "explanation": exp})
            if cleaned_d:
                candidate["deduction_links"] = cleaned_d
        cs_links = extra.get("clue_suspect_links", [])
        if isinstance(cs_links, list):
            cleaned_cs = []
            for link in cs_links:
                if isinstance(link, dict):
                    cn = link.get("clue", "")
                    sidx = link.get("suspect_indices", [])
                    exp = str(link.get("explanation", "")).strip()
                    if (
                        cn in valid_clues
                        and isinstance(sidx, list)
                        and sidx
                        and all(isinstance(i, int) and not isinstance(i, bool) and i in (0, 1, 2) for i in sidx)
                        and exp
                    ):
                        cleaned_cs.append({"clue": cn, "suspect_indices": sidx, "explanation": exp})
            if cleaned_cs:
                candidate["clue_suspect_links"] = cleaned_cs
    except Exception as exc:
        print(f"Stage 2 enrichment skipped safely ({exc}); keeping valid Stage 1 case.")
    return _normalize_case_dialogue_profiles(candidate)


def generate_case(exclude_title=None, case_type=None, stage_callback=None):
    """Generate a fresh case matching case_type via staged Gemini calls,
    with safe fallback to strict category offline cases on errors/timeouts.
    """
    global ACTIVE_CASE
    norm_type = _normalize_category(case_type)

    def _notify(msg):
        if callable(stage_callback):
            try:
                stage_callback(msg)
            except Exception:
                pass

    preferred_culprit = random.choice([0, 1, 2])
    category_rule = (
        f"REQUIRED CATEGORY: '{norm_type}' ({CASE_CATEGORY_LABELS[norm_type]}). "
        if norm_type
        else "Choose an engaging mystery category. "
    )
    avoid_line = f"Do NOT reuse '{exclude_title}'. " if exclude_title else ""
    stage1_prompt = (
        f"{CORE_CASE_PROMPT}\n{category_rule}{avoid_line}"
        f"Set culprit_index to {preferred_culprit}."
    )

    last_error = None
    gemini_timed_out = False
    gemini_quota_hit = False

    if _client is not None:
        for attempt in range(2):
            try:
                _notify("Designing mystery core (Stage 1/2)...")
                temp = 0.78 if attempt == 0 else 0.40
                data = _gemini_generate_json(
                    stage1_prompt,
                    temperature=temp,
                    max_output_tokens=2600,
                    response_schema=_CORE_CASE_SCHEMA,
                )
                candidate = _validate_and_normalize_case(data, norm_type=norm_type, exclude_title=exclude_title)
                _notify("Detailing suspect dossiers (Stage 2/2)...")
                candidate = _enrich_case_stage2(candidate)
                ACTIVE_CASE = candidate
                print("NEW CASE GENERATED (GEMINI):", ACTIVE_CASE["title"], f"[{candidate['category']}]")
                return ACTIVE_CASE
            except Exception as error:
                last_error = error
                print(f"GEMINI CASE GENERATION ATTEMPT {attempt + 1} FAILED:", error)
                if _is_quota_exceeded_error(error):
                    gemini_quota_hit = True
                    break
                if _is_deadline_or_timeout_error(error):
                    gemini_timed_out = True
                    break

    if gemini_quota_hit:
        reason = "Gemini quota exhausted (429 RESOURCE_EXHAUSTED)"
    elif gemini_timed_out:
        reason = "Gemini timed out (504 DEADLINE_EXCEEDED)"
    elif last_error:
        reason = f"Case AI failed: {last_error}"
    else:
        reason = "Online Gemini API key unavailable"
    ACTIVE_CASE = _case_fallback(
        reason,
        exclude_title=exclude_title,
        case_type=norm_type,
    )
    return ACTIVE_CASE



def _build_offline_story_book_intro(case_data):
    """Build 4 balanced simple-English pages cleanly from any valid case dictionary."""
    title = case_data.get("title", "The Mystery Case")
    victim = case_data.get("victim", "Someone inside the house")
    suspects = case_data.get("suspects", [])
    clues = case_data.get("clues", [])
    raw_desc = str(case_data.get("description", "")).replace("\n\n", " ").replace("\n", " ").strip()

    s_names = ", ".join(s.get("name", "a suspect") for s in suspects[:3]) or "three people"
    s_roles = "; ".join(
        f"{s.get('name', 'Unknown')} ({s.get('role', 'associate')})"
        for s in suspects[:3]
    )
    first_clues = ", ".join(c.get("name", "a clue") for c in clues[:2]) or "several odd marks"

    page1 = (
        f"Trouble struck tonight in '{title}'. The case centers on {victim}. "
        f"{raw_desc.split('.')[0].strip()}. Everything seemed peaceful just before the discovery, "
        "leaving everyone in the building shocked and uneasy."
    )
    page2 = (
        f"Earlier that evening, normal routines masked what was about to happen. "
        f"When people looked closer, they noticed {first_clues} and signs that someone tried to cover their tracks. "
        "Nothing about the timeline feels like pure bad luck."
    )
    page3 = (
        f"Three people were close enough to be involved: {s_roles}. "
        f"Each of them—{s_names}—had a reason to be near the scene and a personal story about where they went. "
        "One story hides a careful lie."
    )
    page4 = (
        "Now the doors are shut, and the truth rests in small details. "
        "Search the room carefully, study each suspect's background, and compare every answer against the physical clues. "
        "Your investigation begins right now."
    )

    return {
        "title": title,
        "pages": [
            {"heading": "WHAT HAPPENED?", "text": page1},
            {"heading": "TIMELINE & STRANGE SCENE", "text": page2},
            {"heading": "THE PEOPLE PRESENT", "text": page3},
            {"heading": "THE INVESTIGATION BEGINS", "text": page4},
        ],
    }


def generate_story_book_intro(case_data, case_type=None):
    """Generate a connected 4-page simple-English book intro for case_data.
    Explicitly accepts optional case_type so all call sites stay compatible.
    Never fails the case—falls back cleanly to an offline 4-page intro from case_data.
    """
    if not isinstance(case_data, dict):
        case_data = ACTIVE_CASE or DEFAULT_CASE

    if _client is None:
        return _build_offline_story_book_intro(case_data)

    cat_label = CASE_CATEGORY_LABELS.get(_normalize_category(case_type or case_data.get("category")), "Mystery")
    suspect_brief = "\n".join(
        f"- {s.get('name')}: {s.get('role')} ({s.get('relationship', '')}). {' '.join(s.get('description', []))}"
        for s in case_data.get("suspects", [])
    )
    clue_brief = ", ".join(c.get("name", "") for c in case_data.get("clues", []))

    prompt = f"""Write a 4-page Story Introduction for a detective game book in VERY SIMPLE, natural everyday English.
Do NOT spoil or hint who the culprit is.
Each page must have ONE complete, clear paragraph of 45 to 60 words (short easy sentences, never cut mid-sentence).

Case Title: {case_data.get('title')}
Category: {cat_label}
Victim: {case_data.get('victim', 'Unknown')}
Case Summary: {case_data.get('description')}
Suspects:
{suspect_brief}
Scene Clues: {clue_brief}

Return ONLY valid JSON with this structure:
{{
  "pages": [
    {{"heading": "WHAT HAPPENED?", "text": "Page 1 paragraph introducing the victim, setting, and incident."}},
    {{"heading": "TIMELINE & STRANGE SCENE", "text": "Page 2 paragraph explaining the evening events and suspicious details."}},
    {{"heading": "THE PEOPLE PRESENT", "text": "Page 3 paragraph introducing the 3 suspects and their relationships."}},
    {{"heading": "THE INVESTIGATION BEGINS", "text": "Page 4 paragraph explaining what remains unknown and inviting the detective to investigate."}}
  ]
}}
"""
    try:
        data = _gemini_generate_json(
            prompt,
            temperature=0.55,
            max_output_tokens=1400,
            response_schema=_STORY_BOOK_SCHEMA,
        )
        pages = data.get("pages", [])
        if not isinstance(pages, list) or len(pages) != 4:
            raise ValueError("Expected 4 pages.")
        expected_headings = [
            "WHAT HAPPENED?",
            "TIMELINE & STRANGE SCENE",
            "THE PEOPLE PRESENT",
            "THE INVESTIGATION BEGINS",
        ]
        cleaned_pages = []
        for idx, p in enumerate(pages):
            if not isinstance(p, dict):
                raise ValueError(f"Page {idx + 1} must be an object.")
            txt = str(p.get("text", "")).strip()
            if len(txt.split()) < 18:
                raise ValueError(f"Page {idx + 1} text too short.")
            cleaned_pages.append({
                "heading": expected_headings[idx],
                "text": txt,
            })
        return {"title": case_data.get("title", ""), "pages": cleaned_pages}
    except Exception as error:
        print("Story book intro Gemini fallback:", error)
        return _build_offline_story_book_intro(case_data)



_GREETING_INPUTS = {
    "hi", "hello", "hey", "greetings", "good morning", "good afternoon",
    "good evening", "hi there", "hello there", "hey there", "hi detective",
}
_GOODBYE_INPUTS = {
    "bye", "goodbye", "good bye", "see you", "farewell", "bye now", "see ya",
}
_THANKS_INPUTS = {
    "thanks", "thank you", "thx", "thank you very much", "appreciate it",
    "ok thanks", "okay thanks", "thanks a lot",
}
_UNCLEAR_FILLER = {
    "ok", "okay", "hmm", "hm", "uh", "um", "yes", "no", "nope", "yeah",
    "idk", "what", "why", "how", "huh", "test", "testing", "asdf", "qwerty",
}
_INVESTIGATIVE_KEYWORDS = {
    "case", "crime", "mystery", "clue", "clues", "evidence", "proof", "alibi",
    "motive", "reason", "purpose", "victim", "deceased", "suspect", "suspects",
    "culprit", "guilty", "innocent", "steal", "stole", "stolen", "theft", "thief",
    "robbery", "kill", "killed", "murder", "poison", "poisoned", "arson", "burn",
    "burned", "fire", "blackmail", "fraud", "forge", "forged", "money", "debt",
    "debts", "note", "letter", "ledger", "contract", "will", "audit", "key",
    "keycard", "door", "window", "lock", "locked", "safe", "vault", "combination",
    "code", "password", "pin", "bank", "account", "withdrawal", "camera",
    "security", "guard", "witness", "witnesses", "vouch", "heard", "hear", "saw",
    "see", "seen", "notice", "noticed", "happen", "happened", "tonight",
    "evening", "night", "spent", "spend", "doing", "truth", "secret", "secrets",
    "hide", "hid", "hidden", "lie", "lied", "lying", "liar", "weapon", "blood",
    "glass", "footprint", "footprints", "bootprint", "call", "phone", "message",
    "email", "office", "room", "house", "home", "inside", "outside", "mansion",
    "gallery", "warehouse", "study", "hallway", "parlor", "bedroom", "kitchen",
    "courtyard", "terrace", "rehearsal", "breakroom", "lobby", "role", "job",
    "work", "occupation", "background", "relationship", "visit", "visited",
    "visiting", "meet", "meeting", "met", "problem", "problems", "issue",
    "issues", "trouble", "tension", "conflict", "argued", "argument", "fight",
    "dispute", "explain", "confess", "accuse", "else", "others", "everyone",
}

_DLG_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "you", "your", "yours",
    "was", "were", "are", "is", "be", "have", "had", "has", "did", "does", "not",
    "but", "all", "any", "can", "could", "would", "should", "will", "just",
    "only", "about", "into", "near", "around", "tell", "say", "said", "ask",
    "asked", "detective", "please", "thank", "thanks", "really", "very", "more",
    "some", "here", "there", "then", "than", "him", "her", "his", "she", "he",
    "they", "them", "their", "what", "when", "where", "who", "whom", "which",
    "how", "why", "that", "one", "get", "got", "let", "give",
}

_DLG_CONTRACTIONS = (
    (r"\bweren't\b", "were not"),
    (r"\bwasn't\b", "was not"),
    (r"\bdidn't\b", "did not"),
    (r"\bdoesn't\b", "does not"),
    (r"\bdon't\b", "do not"),
    (r"\bcan't\b", "cannot"),
    (r"\bcouldn't\b", "could not"),
    (r"\bwouldn't\b", "would not"),
    (r"\bisn't\b", "is not"),
    (r"\baren't\b", "are not"),
    (r"\byou're\b", "you are"),
    (r"\bwhat's\b", "what is"),
    (r"\bwhere's\b", "where is"),
    (r"\bwho's\b", "who is"),
    (r"\bi'm\b", "i am"),
)

_DLG_SYNONYMS = {
    "whereabouts": "where",
    "location": "where",
    "located": "where",
    "present": "where",
    "place": "where",
    "spot": "where",
    "spend": "stay",
    "spent": "stay",
    "spending": "stay",
    "stayed": "stay",
    "staying": "stay",
    "remain": "stay",
    "remained": "stay",
    "house": "inside",
    "home": "inside",
    "manor": "inside",
    "building": "inside",
    "timeline": "time",
    "schedule": "time",
    "hour": "time",
    "hours": "time",
    "clock": "time",
    "evening": "night",
    "tonight": "night",
    "doing": "activity",
    "activity": "activity",
    "reason": "motive",
    "reasons": "motive",
    "motives": "motive",
    "purpose": "motive",
    "secret": "motive",
    "secrets": "motive",
    "worry": "motive",
    "worried": "motive",
    "visit": "visit",
    "visited": "visit",
    "visiting": "visit",
    "meet": "meet",
    "meeting": "meet",
    "met": "meet",
    "problem": "problem",
    "problems": "problem",
    "issue": "problem",
    "issues": "problem",
    "trouble": "problem",
    "tension": "problem",
    "conflict": "problem",
    "grudge": "problem",
    "debt": "money",
    "debts": "money",
    "cash": "money",
    "funds": "money",
    "salary": "money",
    "royalties": "money",
    "inheritance": "money",
    "finances": "money",
    "financial": "money",
    "argument": "argued",
    "argue": "argued",
    "disagree": "argued",
    "disagreed": "argued",
    "disagreement": "argued",
    "fight": "argued",
    "fought": "argued",
    "clash": "argued",
    "clashed": "argued",
    "dispute": "argued",
    "job": "role",
    "work": "role",
    "occupation": "role",
    "career": "role",
    "position": "role",
    "duties": "role",
    "proof": "witness",
    "prove": "witness",
    "vouch": "witness",
    "verify": "witness",
    "verified": "witness",
    "witnesses": "witness",
    "corroborate": "witness",
    "talk": "speak",
    "talking": "speak",
    "spoke": "speak",
    "noticed": "notice",
    "saw": "see",
    "seen": "see",
    "seeing": "see",
    "heard": "hear",
    "footprints": "footprint",
    "bootprint": "footprint",
    "bootprints": "footprint",
    "shoe": "footprint",
    "shoes": "footprint",
    "tracks": "footprint",
    "muddy": "mud",
    "dirt": "mud",
    "teacup": "tea",
    "cup": "tea",
    "shards": "glass",
    "broken": "glass",
    "shattered": "glass",
    "lying": "lie",
    "liar": "lie",
    "lied": "lie",
    "lies": "lie",
}

_FOLLOWUP_PHRASES = {
    "why", "why not", "how", "how so", "are you sure", "you sure", "sure",
    "really", "tell me more", "more", "more details", "can you explain",
    "could you explain", "please explain", "explain", "explain that",
    "explain more", "what do you mean", "meaning", "prove it",
    "can you prove it", "go on", "and then", "what else", "elaborate",
    "why is that", "what happened next", "can you clarify",
}

_GENERIC_CLUE_STOPWORDS = {
    "empty", "broken", "hidden", "muddy", "altered", "unlocked", "charred",
    "unlatched", "torn", "unplugged", "dropped", "burned", "coded", "forged",
    "shredded", "double", "entry", "small", "silver", "brass", "dark", "backdoor",
    "security", "corner", "draft", "strip", "strips", "note", "window", "key",
    "glass", "paper", "slip", "room", "desk", "table", "door", "cash",
}

_DISTINCTIVE_CLUE_SYNONYMS = {
    "necklace": ("Empty Jewelry Box",),
    "jewelry": ("Empty Jewelry Box",),
    "velvet": ("Empty Jewelry Box",),
    "clasp": ("Empty Jewelry Box",),
    "crystal": ("Broken Glass",),
    "shards": ("Broken Glass",),
    "footprint": ("Footprints",),
    "footprints": ("Footprints",),
    "mud": ("Footprints", "Muddy Bootprint"),
    "muddy": ("Footprints", "Muddy Bootprint"),
    "ledger": ("Hidden Note", "Charred Ledger", "Double-Entry Cash Book"),
    "teacup": ("Shattered Teacup",),
    "porcelain": ("Shattered Teacup",),
    "bootprint": ("Muddy Bootprint",),
    "terrace": ("Muddy Bootprint",),
    "sedative": ("Unlocked Medicine Vial",),
    "vial": ("Unlocked Medicine Vial",),
    "medicine": ("Unlocked Medicine Vial",),
    "will": ("Altered Will Draft",),
    "charred": ("Charred Ledger",),
    "lighter": ("Brass Lighter",),
    "c.v.": ("Brass Lighter",),
    "unlatched": ("Unlatched Window",),
    "audit": ("Audit Notice",),
    "locket": ("Dropped Silver Locket",),
    "keycard": ("Backdoor Keycard Log",),
    "alley": ("Backdoor Keycard Log",),
    "camera": ("Unplugged Camera Wire",),
    "wire": ("Unplugged Camera Wire",),
    "cable": ("Unplugged Camera Wire",),
    "royalties": ("Torn Contract Note",),
    "v.s.": ("Torn Contract Note",),
    "envelope": ("Burned Envelope Corner",),
    "typewriter": ("Coded Typewriter Ribbon",),
    "ribbon": ("Coded Typewriter Ribbon",),
    "withdrawal": ("Bank Withdrawal Slip",),
    "100000": ("Bank Withdrawal Slip",),
    "press": ("Hidden Drawer Key",),
    "badge": ("Hidden Drawer Key",),
    "appraisal": ("Forged Appraisal Certificate",),
    "certificate": ("Forged Appraisal Certificate",),
    "uv": ("UV Security Stamp Pad",),
    "stamp": ("UV Security Stamp Pad",),
    "pin": ("UV Security Stamp Pad",),
    "shredded": ("Shredded Invoice Strips",),
    "shredder": ("Shredded Invoice Strips",),
    "invoice": ("Shredded Invoice Strips",),
    "yacht": ("Double-Entry Cash Book",),
}

_ACCUSATION_TERMS = (
    "liar", "lying", "you lied", "stole", "thief", "guilty", "confess",
    "did it", "you did", "admit it", "blame you", "accuse", "murderer",
    "killer", "arsonist", "blackmailer", "fraudster", "culprit", "you killed",
    "you poisoned", "you burned", "you forged", "you took", "you lured",
)

_ROOM_MATCH_WORDS = (
    "living room parlor", "living room", "rehearsal room b", "rehearsal room",
    "east breakroom", "breakroom", "front lobby", "outer desk",
    "kitchen pantry", "kitchen", "hallway", "courtyard", "parlor",
    "exhibition floor", "warehouse side gate", "side gate", "warehouse",
    "tool shed", "shed", "bedroom", "study", "office", "corridor",
    "dinner", "upstairs", "downstairs", "outside",
)

_OUTSIDE_LOCATION_HINTS = ("outside", "gate", "courtyard", "garden", "alley", "terrace", "street", "shed")
_VICTIM_TITLE_WORDS = {"lady", "lord", "sir", "dr", "mr", "ms", "mrs", "miss", "professor", "director", "curator", "heir"}


def _dlg_preprocess_text(message):
    low = str(message or "").lower()
    for pat, repl in _DLG_CONTRACTIONS:
        low = re.sub(pat, repl, low)
    cleaned = re.sub(r"[^\w\s']", " ", low).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    return low, cleaned


def _classify_simple_intent(message):
    _, cleaned = _dlg_preprocess_text(message)
    if not cleaned or len(cleaned) < 2 or not re.search(r"[a-z]{2,}", cleaned):
        return "unclear"

    words = cleaned.split()
    q_markers = ("where", "what", "why", "who", "when", "how", "tell", "about", "know", "clue", "alibi", "victim")

    if cleaned in _GREETING_INPUTS:
        return "greeting"
    if len(words) <= 3 and words[0] in ("hi", "hello", "hey") and not any(q in words for q in q_markers):
        return "greeting"

    if cleaned in _GOODBYE_INPUTS:
        return "goodbye"
    if len(words) <= 3 and words[0] in ("bye", "goodbye"):
        return "goodbye"

    if cleaned in _THANKS_INPUTS:
        return "thanks"
    if len(words) <= 4 and any(t in words for t in ("thank", "thanks")) and not any(q in words for q in q_markers):
        return "thanks"

    if cleaned in _UNCLEAR_FILLER:
        return "unclear"
    if len(words) == 1:
        w = words[0]
        if len(w) <= 2:
            return "unclear"
        if len(w) >= 4 and not re.search(r"[aeiouy]", w):
            return "unclear"
    return None


def _dlg_normalize_token(tok):
    w = tok.strip(".,!?;:'\"").lower()
    if not w:
        return ""
    if w in _DLG_SYNONYMS:
        w = _DLG_SYNONYMS[w]
    if len(w) > 5 and w.endswith("ies"):
        w = w[:-3] + "y"
    elif len(w) > 5 and w.endswith("ing"):
        w = w[:-3]
    elif len(w) > 4 and w.endswith("ed"):
        w = w[:-1] if w.endswith(("ced", "ved", "zed")) else w[:-2]
    elif len(w) > 4 and w.endswith("s") and not w.endswith("ss"):
        w = w[:-1]
    return _DLG_SYNONYMS.get(w, w)


def _dlg_tokenize(text, include_bigrams=True):
    unigrams = []
    for raw in re.findall(r"[a-z0-9':.-]+", str(text or "").lower()):
        cleaned = raw.strip(".,!?;:'\"")
        if len(cleaned) <= 1 or cleaned in _DLG_STOPWORDS:
            continue
        norm = _dlg_normalize_token(cleaned)
        if norm and norm not in _DLG_STOPWORDS and len(norm) >= 2:
            unigrams.append(norm)
    if not include_bigrams:
        return unigrams
    return unigrams + [f"{unigrams[i]}_{unigrams[i + 1]}" for i in range(len(unigrams) - 1)]


def _dlg_tfidf_vectors(docs):
    if not docs:
        return [], {}
    tokenized = [_dlg_tokenize(d, include_bigrams=True) for d in docs]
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
        tf = Counter(terms)
        total = float(len(terms))
        vec = {t: (cnt / total) * idf.get(t, 1.0) for t, cnt in tf.items()}
        norm = math.sqrt(sum(v * v for v in vec.values()))
        vectors.append({t: v / norm for t, v in vec.items()} if norm > 0.0 else {})
    return vectors, idf


def _dlg_cosine_similarity(vec_a, vec_b):
    if not vec_a or not vec_b:
        return 0.0
    if len(vec_a) > len(vec_b):
        vec_a, vec_b = vec_b, vec_a
    return sum(val * vec_b[k] for k, val in vec_a.items() if k in vec_b)


def _dlg_tfidf_best_match(query, candidates):
    if not candidates:
        return None, 0.0
    q_terms_uni = set(_dlg_tokenize(query, include_bigrams=False))
    cand_docs = []
    for item in candidates:
        kws = " ".join(str(k) for k in item.get("keywords", []))
        cand_docs.append(f"{item.get('topic', '')} {kws} {kws} {item.get('text', '')}")
    vectors, _ = _dlg_tfidf_vectors([query] + cand_docs)
    q_vec = vectors[0]
    best_item = None
    best_score = 0.0
    for idx, item in enumerate(candidates):
        cos = _dlg_cosine_similarity(q_vec, vectors[idx + 1])
        item_kws = {_dlg_normalize_token(k) for k in item.get("keywords", []) if k}
        kw_hits = len(q_terms_uni & item_kws)
        bonus = min(0.42, kw_hits * 0.16)
        score = cos + bonus
        if score > best_score:
            best_score = score
            best_item = item
    return best_item, best_score


def _dlg_extract_times(text):
    low = str(text or "").lower()
    out = []
    for m in re.finditer(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", low):
        hr, mn, ap = int(m.group(1)), int(m.group(2) or 0), m.group(3)
        if 1 <= hr <= 12 and 0 <= mn < 60:
            mins = (hr % 12 + (12 if ap == "pm" else 0)) * 60 + mn
            out.append((mins, f"{hr}:{mn:02d} {ap.upper()}"))
    for m in re.finditer(r"\b(\d{1,2}):(\d{2})\b(?!\s*(?:am|pm))", low):
        hr, mn = int(m.group(1)), int(m.group(2))
        if 0 <= hr <= 23 and 0 <= mn < 60:
            mins = hr * 60 + mn
            if not any(prev == mins for prev, _ in out):
                out.append((mins, f"{hr % 12 or 12}:{mn:02d} {'AM' if hr < 12 else 'PM'}"))
    if re.search(r"\bmidnight\b", low) and not out:
        out.append((0, "midnight"))
    if re.search(r"\bnoon\b", low) and not out:
        out.append((720, "noon"))
    return out


def _dlg_extract_rooms(text):
    low = str(text or "").lower()
    found = []
    for room in _ROOM_MATCH_WORDS:
        if re.search(rf"\b{re.escape(room)}\b", low):
            nr = "hallway" if room == "corridor" else room
            if nr not in found and not any(nr in prev and nr != prev for prev in found):
                found.append(nr)
    return found


def _dlg_find_mentioned_clues(lowered, all_clues):
    matches = []
    seen = set()
    tokens = set(re.findall(r"[a-z0-9'.-]+", lowered))
    clue_by_name = {}
    for c in (all_clues or []):
        cname = str(c.get("clue_name") or c.get("name") or "").strip()
        if cname:
            clue_by_name[cname] = c

    for cname, c in clue_by_name.items():
        if cname.lower() in lowered:
            if cname not in seen:
                matches.append(c)
                seen.add(cname)

    if not matches:
        for cname, c in clue_by_name.items():
            words = [w for w in cname.lower().split() if len(w) >= 3]
            sig_words = [w for w in words if w not in _GENERIC_CLUE_STOPWORDS]
            if len(words) >= 2 and all(w in lowered for w in words):
                matches.append(c)
                seen.add(cname)
            elif len(sig_words) == 1 and re.search(rf"\b{re.escape(sig_words[0])}\b", lowered):
                matches.append(c)
                seen.add(cname)
            elif len(sig_words) >= 2 and sum(1 for w in sig_words if re.search(rf"\b{re.escape(w)}\b", lowered)) >= 2:
                matches.append(c)
                seen.add(cname)

    if not matches:
        for kw, target_names in _DISTINCTIVE_CLUE_SYNONYMS.items():
            if kw in tokens or (len(kw) >= 4 and re.search(rf"\b{re.escape(kw)}\b", lowered)):
                for tname in target_names:
                    if tname in clue_by_name and tname not in seen:
                        matches.append(clue_by_name[tname])
                        seen.add(tname)

    return matches


def _dlg_find_mentioned_suspect(lowered, all_suspects, self_sid, st=None):
    for idx, s in enumerate(all_suspects or []):
        if idx == self_sid:
            continue
        name = str(s.get("name", "")).strip()
        if name and name.lower() in lowered:
            return idx, s
        for part in name.lower().split():
            if len(part) >= 3 and part not in ("dr.", "ms.", "mr.") and re.search(rf"\b{re.escape(part)}\b", lowered):
                return idx, s
    for idx, s in enumerate(all_suspects or []):
        if idx == self_sid:
            continue
        role_words = [
            w for w in re.findall(r"[a-z]+", str(s.get("role", "")).lower())
            if len(w) >= 4 and w not in (
                "family", "friend", "former", "senior", "assistant", "night",
                "head", "estate", "personal", "private", "chief", "staff", "guest", "house",
            )
        ]
        if any(re.search(rf"\b{re.escape(w)}\b", lowered) for w in role_words):
            return idx, s

    if st and isinstance(st.get("last_entity"), tuple) and st["last_entity"][0] == "suspect":
        ref_sid = st["last_entity"][1]
        if 0 <= ref_sid < len(all_suspects or []) and ref_sid != self_sid:
            has_pronoun = bool(re.search(r"\b(him|her|them|he|she|they)\b", lowered))
            victim_cue = bool(re.search(r"\b(victim|visit|visiting|meet|meeting|wanted to see)\b", lowered))
            if has_pronoun and not victim_cue and str(st.get("last_topic", "")).startswith("suspect:"):
                return ref_sid, all_suspects[ref_sid]
    return None, None


def _dlg_extract_victim_signals(lowered, case, st, other_sid):
    victim_raw = str(case.get("victim", "")).split(",")[0]
    victim_tokens = [
        re.sub(r"[^\w]", "", part.lower())
        for part in victim_raw.split()
        if len(part) >= 3
    ]
    explicit_name = any(
        re.search(rf"\b{re.escape(vt)}\b", lowered)
        for vt in victim_tokens
        if vt not in _VICTIM_TITLE_WORDS
    )
    explicit_kw = any(
        k in lowered
        for k in ("victim", "deceased", "relationship", "feel about", "think of", "know him", "know her", "get along")
    )
    if explicit_name or explicit_kw:
        return True

    has_pronoun = bool(re.search(r"\b(him|her)\b", lowered))
    if has_pronoun and other_sid is None:
        if re.search(r"\b(meet|meeting|visit|visiting|see|saw|problem|problems|issue|issues|trouble|argued|argument|conflict|tension|about|with)\b", lowered):
            return True
        if st and st.get("last_topic") in ("victim", "motive_victim", "motive"):
            return True
    return False


def _is_relevant_investigative_question(message, case, suspect_data):
    low, _ = _dlg_preprocess_text(message)
    tokens = set(re.findall(r"[a-z0-9']+", low))
    if not tokens:
        return False

    norm_tokens = {_dlg_normalize_token(t) for t in tokens if len(t) >= 2} | tokens
    if norm_tokens & _INVESTIGATIVE_KEYWORDS:
        return True
    if _dlg_extract_rooms(low) or _dlg_extract_times(low):
        return True
    if any(term in low for term in _ACCUSATION_TERMS):
        return True

    case_vocab = set()
    for txt in (
        case.get("title", ""),
        case.get("victim", ""),
        case.get("description", ""),
        case.get("category", ""),
    ):
        for w in re.findall(r"[a-z0-9']+", str(txt).lower()):
            if len(w) >= 3 and w not in _DLG_STOPWORDS:
                case_vocab.add(w)
    for ut in (suspect_data or {}).get("unknown_topics", []):
        for w in re.findall(r"[a-z0-9']+", str(ut).lower()):
            if len(w) >= 3 and w not in _DLG_STOPWORDS:
                case_vocab.add(w)
    for ki in (suspect_data or {}).get("knowledge_items", []):
        for w in re.findall(r"[a-z0-9']+", str(ki.get("text", "")).lower()):
            if len(w) >= 4 and w not in _DLG_STOPWORDS:
                case_vocab.add(w)
        for kw in ki.get("keywords", []):
            w = str(kw).strip().lower()
            if len(w) >= 3 and w not in _DLG_STOPWORDS:
                case_vocab.add(w)

    norm_vocab = {_dlg_normalize_token(v) for v in case_vocab} | case_vocab
    meaningful_overlap = {t for t in (norm_tokens & norm_vocab) if len(t) >= 4 and t not in _DLG_STOPWORDS}
    return bool(meaningful_overlap)


def _dlg_detect_contradiction(case, suspect_id, message, suspect_data, discovered_set, matched_clue_name, st):
    low, _ = _dlg_preprocess_text(message)
    alibi = suspect_data.get("alibi", {})
    claimed_loc = str(alibi.get("claimed_location", "")).lower()
    claimed_time = str(alibi.get("time_window", ""))
    cs_links = case.get("clue_suspect_links", [])

    if matched_clue_name and matched_clue_name in discovered_set:
        linked_to_self = any(
            isinstance(lk, dict)
            and lk.get("clue") == matched_clue_name
            and suspect_id in (lk.get("suspect_indices") or [])
            for lk in cs_links
        )
        stance = (suspect_data.get("clue_reactions") or {}).get(matched_clue_name, {}).get("stance", "neutral")
        if linked_to_self or stance == "defensive":
            return True, "clue_link", matched_clue_name

    msg_rooms = _dlg_extract_rooms(low)
    alibi_rooms = _dlg_extract_rooms(claimed_loc)
    scene_room = str(case.get("room_type", "")).replace("_", " ").lower()
    scene_room_short = scene_room.replace(" room", "").strip()
    msg_times = _dlg_extract_times(low)
    alibi_times = _dlg_extract_times(claimed_time)

    confrontation_cues = (
        "contradict", "conflict", "doesn't match", "does not match", "explain",
        "prove", "saw you", "you were in", "you entered", "you went",
        "not in", "lie", "lying", "alibi", "why were you in", "why did you go",
    )
    has_confront_tone = any(c in low for c in confrontation_cues)

    if msg_rooms and alibi_rooms:
        mentions_scene = any(
            r == scene_room or r == scene_room_short or (scene_room_short and scene_room_short in r)
            for r in msg_rooms
        )
        conflicts_claimed = any(r not in alibi_rooms and not any(r in ar or ar in r for ar in alibi_rooms) for r in msg_rooms)
        if (mentions_scene or conflicts_claimed) and (has_confront_tone or bool(msg_times)):
            return True, "room_alibi_conflict", matched_clue_name or ""

    if msg_times and alibi_times and has_confront_tone:
        m_min = msg_times[0][0]
        a_min = alibi_times[0][0]
        if len(alibi_times) >= 2:
            t_start, t_end = min(t[0] for t in alibi_times), max(t[0] for t in alibi_times)
            outside_window = (m_min < t_start - 15) or (m_min > t_end + 15)
        else:
            outside_window = abs(m_min - a_min) >= 45
        if outside_window:
            return True, "time_alibi_conflict", matched_clue_name or ""

    for prev_stmt in st.get("statements", []):
        prev_rooms = _dlg_extract_rooms(prev_stmt)
        if prev_rooms and msg_rooms and has_confront_tone:
            if any(mr in prev_rooms and mr not in alibi_rooms for mr in msg_rooms):
                return True, "prior_statement_conflict", matched_clue_name or ""

    return False, "", ""


def _dlg_analyze_question(case, suspect_id, message, suspect_data, discovered_set, st):
    low, cleaned = _dlg_preprocess_text(message)
    words = cleaned.split()
    tokens_uni = _dlg_tokenize(low, include_bigrams=False)
    token_set = set(tokens_uni) | set(words)

    all_suspects = case.get("suspects", [])
    all_clues = case.get("clues", [])
    matched_clues = _dlg_find_mentioned_clues(low, all_clues)
    discovered_hits = [c for c in matched_clues if (c.get("clue_name") or c.get("name")) in discovered_set]
    other_sid, other_suspect = _dlg_find_mentioned_suspect(low, all_suspects, suspect_id, st=st)
    rooms = _dlg_extract_rooms(low)
    times = _dlg_extract_times(low)
    mentions_victim = _dlg_extract_victim_signals(low, case, st, other_sid)
    has_accusation = any(term in low for term in _ACCUSATION_TERMS)

    matched_clue_name = (discovered_hits[0].get("clue_name") or discovered_hits[0].get("name")) if discovered_hits else None
    is_contra, contra_kind, contra_clue = _dlg_detect_contradiction(
        case, suspect_id, message, suspect_data, discovered_set, matched_clue_name, st
    )

    is_followup = (
        bool(st.get("last_topic"))
        and not matched_clues
        and (other_sid is None or bool(re.search(r"\b(why|how|sure|explain|mean|more|prove)\b", cleaned)))
        and (
            cleaned in _FOLLOWUP_PHRASES
            or (
                len(words) <= 6
                and any(
                    p in cleaned
                    for p in ("tell me more", "you sure", "what do you mean", "can you explain", "could you explain", "explain that", "prove it", "clarify")
                )
            )
        )
    )

    allowed_kitems = [
        ki for ki in suspect_data.get("knowledge_items", [])
        if ki.get("visibility") != "clue_gated" or ki.get("required_clue") in discovered_set
    ]
    best_ki, best_ki_sim = _dlg_tfidf_best_match(low, allowed_kitems)

    unknowns = suspect_data.get("unknown_topics", [])
    unknown_cands = [{"topic": "unknown", "keywords": _extract_keywords_from_text(ut), "text": ut} for ut in unknowns]
    best_unknown, best_unknown_sim = _dlg_tfidf_best_match(low, unknown_cands)

    alibi_cues = {"where", "alibi", "stay", "inside", "room", "location", "place", "walked", "went", "house"}
    time_cues = {"when", "time", "night", "activity", "schedule", "around", "before", "after", "during"}
    motive_cues = {"motive", "why", "problem", "argued", "money", "visit", "meet", "gain", "benefit", "personal"}
    victim_cues = {"victim", "relationship", "victim_rel", "know"}
    bg_cues = {"role", "background", "career", "years", "duties"}
    witness_cues = {"witness", "alone", "nobody"}

    alibi_score = 0.28 * len(token_set & alibi_cues)
    if any(p in cleaned for p in ("where were you", "spent the evening", "spend the evening", "inside the house", "at that time", "last night")):
        alibi_score += 0.48
    if rooms:
        alibi_score += 0.30

    timeline_score = 0.24 * len(token_set & time_cues)
    if times:
        timeline_score += 0.45
    if any(p in cleaned for p in ("what were you doing", "around ", "at that time", "that evening", "last night")):
        timeline_score += 0.35

    motive_score = 0.28 * len(token_set & motive_cues)
    if any(p in cleaned for p in ("reason for", "why did you", "personal problem", "personal problems", "wanted to see", "visit the", "meeting ")):
        motive_score += 0.46

    victim_score = (0.55 if mentions_victim else 0.0) + 0.22 * len(token_set & victim_cues)
    motive_victim_score = 0.0
    if mentions_victim and (motive_score >= 0.28 or any(p in cleaned for p in ("visit", "meet", "reason", "problem", "why"))):
        motive_victim_score = 0.50 + 0.45 * min(1.0, motive_score) + 0.25

    other_suspects_plural = any(
        p in low for p in ("other suspect", "other suspects", "everyone else", "the others", "anyone else", "who else")
    )
    bg_score = 0.30 * len(token_set & bg_cues)
    if any(p in cleaned for p in ("who are you", "what do you do", "tell me about yourself", "your job", "your role", "your background")):
        bg_score += 0.55

    witness_score = 0.36 * len(token_set & witness_cues)
    if any(p in cleaned for p in ("anyone see you", "who saw you", "anyone with you", "can anyone vouch")):
        witness_score += 0.58

    intent_scores = {
        "follow_up": 0.95 if is_followup else 0.0,
        "clue": 0.98 if matched_clues else 0.0,
        "other_suspect": 0.94 if (other_sid is not None or other_suspects_plural) else 0.0,
        "contradiction": 0.90 if is_contra else 0.0,
        "accusation": 0.88 if has_accusation else 0.0,
        "motive_victim": round(motive_victim_score, 4),
        "alibi": round(min(1.0, alibi_score), 4),
        "timeline": round(min(1.0, timeline_score), 4),
        "motive": round(min(1.0, motive_score), 4),
        "victim": round(min(1.0, victim_score), 4),
        "witness": round(min(1.0, witness_score), 4),
        "background": round(min(1.0, bg_score), 4),
        "knowledge": round(min(1.0, best_ki_sim * 1.15), 4) if best_ki else 0.0,
    }

    priority_order = (
        "follow_up", "clue", "other_suspect", "contradiction", "accusation",
        "motive_victim", "witness", "alibi", "timeline", "motive", "victim",
        "background", "knowledge",
    )
    top_intent = max(
        priority_order,
        key=lambda k: (intent_scores[k], -priority_order.index(k)),
    )
    top_score = intent_scores[top_intent]

    if top_score < 0.28 and best_ki_sim >= 0.20:
        top_intent = "knowledge"
        top_score = max(top_score, min(0.72, best_ki_sim * 1.25))

    is_relevant = _is_relevant_investigative_question(message, case, suspect_data) or top_score >= 0.35

    known_pool_tokens = set(_INVESTIGATIVE_KEYWORDS)
    for ki in allowed_kitems:
        known_pool_tokens.update(_dlg_tokenize(f"{ki.get('text', '')} {' '.join(ki.get('keywords', []))}", include_bigrams=False))
    for ut in unknowns:
        known_pool_tokens.update(_dlg_tokenize(ut, include_bigrams=False))
    known_pool_tokens.update(_dlg_tokenize(f"{suspect_data.get('alibi', {}).get('claimed_location', '')} {suspect_data.get('role', '')} {case.get('title', '')}", include_bigrams=False))
    content_tokens = [w for w in words if len(w) >= 4 and w not in _DLG_STOPWORDS]
    unrecognized_cnt = sum(1 for w in content_tokens if w not in known_pool_tokens and _dlg_normalize_token(w) not in known_pool_tokens)
    if content_tokens and unrecognized_cnt >= max(1, (len(content_tokens) + 1) // 2) and top_score < 0.45 and top_intent in ("knowledge", "motive"):
        top_intent = "unknown"
        top_score = min(top_score, 0.25)

    if best_unknown_sim >= 0.24 and top_score < 0.45 and top_intent in ("knowledge", "alibi", "timeline", "motive"):
        if best_unknown_sim > best_ki_sim + 0.05:
            top_intent = "unknown"
            top_score = max(0.22, best_unknown_sim)

    if top_score >= 0.60:
        conf_tier = "high"
    elif top_score >= 0.35:
        conf_tier = "medium"
    elif is_relevant:
        conf_tier = "low"
    else:
        conf_tier = "none"

    if conf_tier in ("low", "none") and not is_followup and not matched_clues and other_sid is None and not is_contra and not has_accusation:
        if top_intent not in ("alibi", "timeline", "motive", "victim", "motive_victim", "background", "witness") or top_score < 0.28:
            top_intent = "unrelated" if not is_relevant else "unknown"

    return {
        "low": low,
        "cleaned": cleaned,
        "words": words,
        "tokens_uni": tokens_uni,
        "is_followup": is_followup,
        "matched_clues": matched_clues,
        "discovered_hits": discovered_hits,
        "other_sid": other_sid,
        "other_suspect": other_suspect,
        "other_suspects_plural": other_suspects_plural,
        "rooms": rooms,
        "times": times,
        "mentions_victim": mentions_victim,
        "has_accusation": has_accusation,
        "is_contradiction": is_contra,
        "contra_kind": contra_kind,
        "contra_clue": contra_clue,
        "best_ki": best_ki,
        "best_ki_sim": best_ki_sim,
        "best_unknown": best_unknown,
        "best_unknown_sim": best_unknown_sim,
        "intent_scores": intent_scores,
        "top_intent": top_intent,
        "confidence": round(top_score, 3),
        "confidence_tier": conf_tier,
        "is_relevant": is_relevant,
    }


def _dlg_format_loc(loc):
    s = str(loc or "my post").strip()
    if not s:
        return "my post"
    low = s.lower()
    if low.startswith("outside "):
        rest = s[8:].strip()
        if rest and not rest.lower().startswith(("the ", "a ", "an ")):
            return f"outside near the {rest}"
        return s
    if low.startswith(("the ", "a ", "an ", "my ", "near ", "inside ", "outside", "downstairs", "upstairs", "in ", "at ", "by ")):
        return s
    return f"the {s}"


def _dlg_format_time_phrase(time_window):
    tw = str(time_window or "that evening").strip()
    if tw.lower().startswith(("since", "after", "around", "before", "between", "from", "all ")):
        return tw[0].lower() + tw[1:] if len(tw) > 1 and tw[0].isupper() else tw
    return f"around {tw}"


def _dlg_has_verified_witness(witnesses):
    wit_low = str(witnesses or "").strip().lower()
    return bool(wit_low) and not any(w in wit_low for w in ("none", "unverified", "nobody", "no one"))


def _dlg_style_profile(suspect_data):
    tone = str(suspect_data.get("speech_tone", "")).lower()
    markers = " ".join(str(m).lower() for m in suspect_data.get("personality_markers", []))
    combined = f"{tone} {markers}"
    if any(w in combined for w in ("anxious", "nervous", "worried", "tense", "flustered", "apologetic")):
        return "anxious"
    if any(w in combined for w in ("sharp", "impatient", "blunt", "gruff", "defensive", "guarded")):
        return "sharp"
    if any(w in combined for w in ("proud", "confident", "arrogant", "poised", "aristocratic")):
        return "proud"
    if any(w in combined for w in ("calm", "formal", "clinical", "measured", "composed", "methodical")):
        return "calm"
    if any(w in combined for w in ("warm", "polite", "earnest", "kind", "friendly")):
        return "warm"
    return "measured"


def _dlg_pick_variant(variants, st, offset=0):
    recent = [txt for _, txt in st.get("recent_replies", [])]
    n = len(variants)
    if not n:
        return ""
    start = (len(recent) + offset) % n
    for step in range(n):
        cand = variants[(start + step) % n]
        if cand not in recent and not any(cand[:32] in r for r in recent[-2:]):
            return cand
    return variants[start]


def _dlg_format_with_tone(text, suspect_data, intent, is_repeat=False, is_contradiction=False, pressure=0, st=None):
    st = st or {}
    body = " ".join(str(text or "").strip().split())
    if _is_spoiler_confession_text(body):
        alibi_stmt = suspect_data.get("alibi", {}).get("statement", "")
        body = alibi_stmt or f"As the {suspect_data.get('role', 'associate')}, I have told you what I know, detective."

    style = _dlg_style_profile(suspect_data)
    recent_texts = [r for _, r in st.get("recent_replies", [])[-2:]]
    prefix = ""

    if is_repeat:
        rep_map = {
            "sharp": ["I already answered that, detective. ", "You heard me the first time, detective. "],
            "anxious": ["Like I just told you, detective—", "I already explained that, detective—"],
            "proud": ["As I already made clear, detective, ", "My answer has not changed, detective: "],
            "calm": ["As noted earlier, detective, ", "To reiterate my earlier answer, detective: "],
            "warm": ["As I mentioned a moment ago, detective, ", "I have already shared what I know on that, detective: "],
            "measured": ["As I told you earlier, detective, ", "Again, detective, "],
        }
        prefix = _dlg_pick_variant(rep_map[style], st, offset=1)
        if prefix.endswith(", ") and body and body[0].isupper() and not body.startswith(("I ", "I'")):
            body = body[0].lower() + body[1:]
    elif is_contradiction or pressure >= 2:
        press_map = {
            "calm": ["Let us keep the documented facts straight, detective. ", "Do not jump ahead of the facts, detective. "],
            "anxious": ["Wait—you are reading too much into this, detective. ", "Please—do not twist what happened, detective. "],
            "sharp": ["Hold on, detective—do not put words in my mouth. ", "Stop reaching for blame without proof, detective. "],
            "proud": ["I expect sharper evidence than that, detective. ", "Do not confuse speculation with truth, detective. "],
            "warm": ["Please hear me out before assuming the worst, detective. ", "Wait, detective—that is not how it happened. "],
            "measured": ["Hold on, detective—check the timeline carefully. ", "Let us look closely at what is actually verified, detective. "],
        }
        prefix = _dlg_pick_variant(press_map[style], st, offset=2)
    elif intent == "accusation":
        acc_map = {
            "proud": ["Watch how lightly you throw accusations, detective. ", "You are out of line accusing me like that. "],
            "anxious": ["Please listen carefully—I swear I am innocent, detective. ", "No, detective, you have the wrong person! "],
            "sharp": ["Careful where you point that accusation, detective. ", "Blaming me wastes valuable time. "],
            "calm": ["An accusation needs solid proof, detective, not guesswork. "],
            "warm": ["Please believe me, detective—I would never do such a thing. "],
            "measured": ["I deny that completely, detective. "],
        }
        prefix = _dlg_pick_variant(acc_map[style], st, offset=3)
    elif intent in ("alibi", "timeline", "motive_victim", "motive", "victim", "witness"):
        lead_map = {
            "calm": ["To be precise, detective, ", "Speaking plainly, detective, "],
            "anxious": ["I want to be honest with you, detective—", "Please believe me, detective—"],
            "sharp": ["Look, detective—", "I will tell you straight, detective: "],
            "proud": ["Let me make my position clear, detective. ", "For the record, detective, "],
            "warm": ["Of course, detective—", "I will answer openly, detective: "],
            "measured": ["", ""],
        }
        cand = _dlg_pick_variant(lead_map[style], st)
        if cand and not any(cand.strip() and cand.strip() in prev for prev in recent_texts):
            if cand.endswith("—") and "—" in body[:8]:
                pass
            else:
                if cand.endswith((", ", "—")):
                    body = _dlg_lower_lead(body)
                prefix = cand

    combined = f"{prefix}{body}".strip()
    if _is_spoiler_confession_text(combined):
        combined = f"I stayed at {suspect_data.get('alibi', {}).get('claimed_location', 'my post')} and did not commit this crime, detective."

    sentences = re.split(r"(?<=[.!?])\s+", combined)
    if len(sentences) > 3:
        combined = " ".join(sentences[:3]).strip()
    return combined


def _dlg_repeat_unigrams(text):
    keep_interrogatives = {"where", "when", "why", "who", "how"}
    drop_words = _DLG_STOPWORDS - keep_interrogatives
    out = set()
    for raw in re.findall(r"[a-z0-9']+", str(text or "").lower()):
        cleaned = raw.strip("'")
        if len(cleaned) <= 1 or cleaned in drop_words:
            continue
        norm = _dlg_normalize_token(cleaned)
        if norm and norm not in drop_words and len(norm) >= 2:
            out.add(norm)
    return out


def _dlg_is_semantic_repeat(message, topic, st):
    norm_q = re.sub(r"[^\w\s]", "", (message or "").lower()).strip()
    if not norm_q:
        return False
    asked = st.get("asked_normalized", [])
    if norm_q in asked:
        return True
    prev_qs = []
    for stmt in st.get("statements", []):
        if stmt.startswith("Q: ") and "->" in stmt:
            prev_qs.append(stmt[3:].split("->", 1)[0].strip())
    if not prev_qs:
        return False

    q_uni = _dlg_repeat_unigrams(message)
    q_times = {m for m, _ in _dlg_extract_times(message)}
    q_rooms = set(_dlg_extract_rooms(message))
    same_topic = bool(topic and st.get("topic_counts", {}).get(topic, 0) > 0)
    for pq in prev_qs:
        p_uni = _dlg_repeat_unigrams(pq)
        if q_uni and p_uni:
            inter = len(q_uni & p_uni)
            union = len(q_uni | p_uni)
            jaccard = (inter / float(union)) if union else 0.0
            overlap = inter / float(min(len(q_uni), len(p_uni)))
            p_times = {m for m, _ in _dlg_extract_times(pq)}
            p_rooms = set(_dlg_extract_rooms(pq))
            adds_entity = bool((q_times - p_times) or (q_rooms - p_rooms))
            if jaccard >= (0.55 if (same_topic and not adds_entity) else 0.85):
                return True
            if same_topic and not adds_entity and overlap >= 0.80:
                return True

    if not same_topic:
        return False
    vectors, _ = _dlg_tfidf_vectors([message] + prev_qs)
    q_vec = vectors[0]
    for pvec in vectors[1:]:
        if _dlg_cosine_similarity(q_vec, pvec) >= 0.80:
            return True
    return False


def _dlg_lower_lead(text):
    t = str(text or "").strip()
    if len(t) > 1 and t[0].isupper() and not t.startswith(("I ", "Dr.", "Mr.", "Ms.", "Mrs.", "Lady", "Lord")):
        return t[0].lower() + t[1:]
    return t


def _dlg_assemble_alibi_answer(suspect_data, analysis, st, case):
    alibi = suspect_data.get("alibi", {})
    raw_loc = alibi.get("claimed_location", "my post")
    loc = _dlg_format_loc(raw_loc)
    tw = alibi.get("time_window", "that evening")
    tw_phrase = _dlg_format_time_phrase(tw)
    wit = alibi.get("witnesses", "Unverified")
    wit_low = _dlg_lower_lead(wit)
    stmt = alibi.get("statement") or f"I stayed at {loc} {tw_phrase}."
    low = analysis["low"]
    times = analysis["times"]

    asks_inside = any(w in low for w in ("inside", "in the house", "building", "manor"))
    if asks_inside:
        loc_low = str(raw_loc).lower()
        is_outside = any(h in loc_low for h in _OUTSIDE_LOCATION_HINTS)
        scene_lbl = str(case.get("room_label") or case.get("room_type", "the crime scene")).replace("_", " ").lower()
        if is_outside:
            if _dlg_has_verified_witness(wit):
                return f"No, I was at {loc} {tw_phrase}, outside the {scene_lbl}, and {wit_low} saw me there."
            return f"No, I was at {loc} {tw_phrase}, outside the {scene_lbl}, though nobody stepped outside with me."
        if _dlg_has_verified_witness(wit):
            return f"I remained at {loc} {tw_phrase}, away from the incident, and {wit_low} can confirm my whereabouts."
        return f"I remained at {loc} {tw_phrase}, away from the incident, though no witness stood with me every minute."

    if times:
        q_min, q_lbl = times[0]
        alibi_times = _dlg_extract_times(tw)
        wit_clause = (
            f"{wit_low} can verify I was at {loc}"
            if _dlg_has_verified_witness(wit)
            else f"nobody verified every minute while I stayed at {loc}"
        )
        if alibi_times:
            a_start = min(t[0] for t in alibi_times)
            a_end = max(t[0] for t in alibi_times) if len(alibi_times) >= 2 else a_start
            if a_start - 30 <= q_min <= a_end + 30:
                return f"Around {q_lbl}, I was at {loc} ({tw}). {stmt}"
            return f"My window at {loc} was {tw}, not specifically {q_lbl}—{wit_clause}."
        return f"Around {q_lbl} ({tw_phrase}), I was at {loc}; {wit_clause}."

    if st.get("topic_counts", {}).get("alibi", 0) >= 1 or st.get("topic_counts", {}).get("timeline", 0) >= 1:
        wit_clause = (
            f"You can check with {wit_low}."
            if _dlg_has_verified_witness(wit)
            else "I admit there is no formal witness for that window."
        )
        return f"I was over at {loc} {tw_phrase}. {wit_clause}"

    wit_clause = f" ({wit_low})" if _dlg_has_verified_witness(wit) else ""
    return f"{stmt} That covers {tw} at {loc}{wit_clause}."


def _dlg_assemble_motive_victim_answer(suspect_data, analysis, case, st):
    rel = str(suspect_data.get("relationship", "work")).strip()
    v_op = str(suspect_data.get("victim_opinion", "")).strip()
    motive = str(suspect_data.get("motive_summary", "")).strip()
    best_ki = analysis.get("best_ki")
    if best_ki and best_ki.get("topic") == "motive" and analysis.get("best_ki_sim", 0.0) >= 0.22:
        motive = best_ki["text"]

    victim_name = str(case.get("victim", "the victim")).split(",")[0].strip() or "the victim"
    low = analysis["low"]
    asks_conflict = any(w in low for w in ("problem", "problems", "issue", "issues", "trouble", "argued", "argument", "conflict", "tension"))

    parts = []
    if asks_conflict:
        if v_op:
            parts.append(v_op)
        if motive and motive.lower() not in v_op.lower():
            parts.append(motive)
        if not parts:
            parts.append(f"My connection to {victim_name} was strictly through {rel.lower()}, not personal malice.")
    else:
        if motive:
            parts.append(motive)
        if v_op and v_op.lower() not in (motive or "").lower():
            parts.append(v_op)
        elif rel and rel.lower() not in (motive or "").lower():
            parts.append(f"My only link to {victim_name} was {rel.lower()}.")

    if not any("harm" in p.lower() or "crime" in p.lower() or "reason" in p.lower() for p in parts):
        parts.append("Still, having ordinary business or stress gives me no reason to commit a crime.")
    return " ".join(parts[:2])


def _dlg_followup_reply(case, suspect_id, suspect_data, discovered_set, st, message=""):
    last_topic = st.get("last_topic") or "alibi"
    last_entity = st.get("last_entity")
    alibi = suspect_data.get("alibi", {})
    loc = _dlg_format_loc(alibi.get("claimed_location", "my post"))
    tw = alibi.get("time_window", "that evening")
    tw_phrase = _dlg_format_time_phrase(tw)
    wit = alibi.get("witnesses", "Unverified")
    wit_low = _dlg_lower_lead(wit)
    q_low = str(message or "").lower()
    asks_certainty = any(w in q_low for w in ("sure", "prove", "really"))
    asks_reason = "why" in q_low

    if last_topic.startswith("clue:") and isinstance(last_entity, tuple) and last_entity[0] == "clue":
        cname = last_entity[1]
        if cname in discovered_set:
            gated = [
                ki for ki in suspect_data.get("knowledge_items", [])
                if ki.get("visibility") == "clue_gated" and ki.get("required_clue") == cname
            ]
            if gated and asks_reason is False:
                return gated[0]["text"], f"clue:{cname}", (0 if st.get("pressure_level", 0) < 2 else -1), "Follow-up on discovered evidence."
            react = (suspect_data.get("clue_reactions") or {}).get(cname, {})
            if react.get("reaction"):
                variants = [
                    f"{react['reaction']} I stayed at {loc} {tw_phrase}, nothing more.",
                    f"That item is not proof against me, detective—I remained at {loc} {tw_phrase}.",
                ]
                return (
                    _dlg_pick_variant(variants, st, offset=1),
                    f"clue:{cname}",
                    0,
                    "Suspect reiterated position on clue.",
                )

    if last_topic.startswith("suspect:") and isinstance(last_entity, tuple) and last_entity[0] == "suspect":
        target_sid = last_entity[1]
        others = case.get("suspects", [])
        oname = others[target_sid].get("name", "them") if 0 <= target_sid < len(others) else "them"
        return (
            _dlg_pick_variant([
                f"I can only speak from what I observed myself—I remained near {loc} and did not watch {oname} all evening.",
                f"That is simply my impression of {oname} from working nearby; you will need to press them directly for details.",
            ], st),
            last_topic,
            0,
            "Follow-up on another suspect.",
        )

    if last_topic in ("alibi", "timeline", "witness"):
        if _dlg_has_verified_witness(wit):
            if asks_certainty:
                ans = f"Yes, I am certain—{wit_low} saw me at {loc} {tw_phrase}."
            elif asks_reason:
                ans = f"My duties kept me at {loc} {tw_phrase}, which is why {wit_low} can vouch for me."
            else:
                ans = _dlg_pick_variant([
                    f"Specifically, I was at {loc} {tw_phrase}, and {wit_low} can confirm seeing me there.",
                    f"{alibi.get('statement') or f'I remained at {loc} {tw_phrase}.'} Checking with {wit_low} will back that up.",
                ], st)
        else:
            if asks_certainty:
                ans = f"I am certain about where I stood—at {loc} {tw_phrase}, even though nobody was beside me every minute."
            else:
                ans = _dlg_pick_variant([
                    f"I stayed at {loc} {tw_phrase}. Nobody was beside me every minute, yet I never crossed near the incident.",
                    f"That is the honest timeline: I was at {loc} {tw_phrase}, and I never stepped near the scene.",
                ], st)
        return ans, "alibi", 0, "Follow-up on suspect alibi."

    if last_topic in ("motive", "motive_victim"):
        guarded = [
            ki for ki in suspect_data.get("knowledge_items", [])
            if ki.get("topic") == "motive" or ki.get("visibility") == "guarded"
        ]
        if guarded:
            return (
                _dlg_pick_variant([
                    f"{guarded[0]['text']} None of that turns into a reason to break the law, detective.",
                    f"Even with that tension, detective, my role as {suspect_data.get('role', 'associate').lower()} had boundaries I never crossed.",
                ], st),
                last_topic,
                0,
                "Follow-up on suspect motive.",
            )
        return (
            f"{suspect_data.get('motive_summary', '')} I have already been candid about my circumstances.",
            last_topic,
            0,
            "Follow-up on suspect motive.",
        )

    if last_topic == "victim":
        return (
            f"Our connection came through {suspect_data.get('relationship', 'my work').lower()}, and {suspect_data.get('victim_opinion', 'I meant them no harm.')}",
            "victim",
            0,
            "Follow-up on victim relationship.",
        )

    if last_topic == "accusation":
        return (
            f"Pressing me harder will not rewrite the evening, detective—I stayed at {loc} {tw_phrase}.",
            "accusation",
            -1,
            "Suspect pushed back on repeated accusation.",
        )

    allowed = [
        ki for ki in suspect_data.get("knowledge_items", [])
        if ki.get("visibility") != "clue_gated" or ki.get("required_clue") in discovered_set
    ]
    for ki in allowed:
        if ki.get("topic") == last_topic:
            return ki["text"], last_topic, 0, "Follow-up answered from stored knowledge."
    return alibi.get("statement") or f"I stayed at {loc} {tw_phrase}, detective.", "alibi", 0, "Follow-up answered."


def _generate_local_suspect_reply(case, suspect_id, message, evidence_names, st=None):
    st = st or _new_suspect_interrogation_state()
    suspect_data = case["suspects"][suspect_id]
    all_suspects = case.get("suspects", [])
    discovered_set = set(evidence_names or [])

    trust_change, trust_reason = _offline_trust_change(message)
    alibi = suspect_data.get("alibi", {})
    claimed_loc = _dlg_format_loc(alibi.get("claimed_location", "my post"))
    time_window = alibi.get("time_window", "that evening")
    tw_phrase = _dlg_format_time_phrase(time_window)
    witnesses = alibi.get("witnesses", "Unverified")

    analysis = _dlg_analyze_question(case, suspect_id, message, suspect_data, discovered_set, st)

    if analysis["is_followup"]:
        raw_ans, topic_tag, f_trust, f_reason = _dlg_followup_reply(case, suspect_id, suspect_data, discovered_set, st, message=message)
        if trust_change < 0:
            f_trust = min(f_trust, trust_change)
        elif trust_change > 0 and f_trust == 0:
            f_trust = trust_change
            f_reason = trust_reason
        ans = _dlg_format_with_tone(raw_ans, suspect_data, "follow_up", pressure=st.get("pressure_level", 0), st=st)
        return {
            "answer": ans,
            "trust_change": max(-5, min(5, f_trust)),
            "trust_reason": f_reason,
            "topic": topic_tag,
            "entity": st.get("last_entity"),
            "is_relevant": True,
            "is_repeat": False,
            "is_contradiction": False,
            "clue_confronted": None,
            "confidence": analysis["confidence"],
            "confidence_tier": analysis["confidence_tier"],
        }

    matched_clues = analysis["matched_clues"]
    if matched_clues:
        discovered_hits = analysis["discovered_hits"]
        if not discovered_hits:
            cname = matched_clues[0].get("clue_name") or matched_clues[0].get("name") or "that item"
            topic_tag = f"undiscovered:{cname}"
            is_rep = _dlg_is_semantic_repeat(message, topic_tag, st)
            raw_ans = (
                f"I do not know what item you are referring to, detective. I stayed at {claimed_loc} {tw_phrase} "
                f"and cannot comment on objects I never saw."
            )
            ans = _dlg_format_with_tone(raw_ans, suspect_data, "undiscovered_clue", is_repeat=is_rep, st=st)
            return {
                "answer": ans,
                "trust_change": trust_change,
                "trust_reason": trust_reason,
                "topic": topic_tag,
                "entity": None,
                "is_relevant": True,
                "is_repeat": is_rep,
                "is_contradiction": False,
                "clue_confronted": None,
                "confidence": analysis["confidence"],
                "confidence_tier": analysis["confidence_tier"],
            }

        clue_obj = discovered_hits[0]
        cname = clue_obj.get("clue_name") or clue_obj.get("name")
        topic_tag = f"clue:{cname}"
        is_rep = _dlg_is_semantic_repeat(message, topic_tag, st)
        is_contra = analysis["is_contradiction"]
        react = (suspect_data.get("clue_reactions") or {}).get(cname, {})
        stance = react.get("stance", "neutral")
        base_react = react.get("reaction") or f"I do not know how {cname} got there, detective."

        gated_extras = [
            ki["text"] for ki in suspect_data.get("knowledge_items", [])
            if ki.get("visibility") == "clue_gated" and ki.get("required_clue") == cname
        ]
        if (is_contra or is_rep) and gated_extras and gated_extras[0] not in base_react:
            raw_ans = f"{base_react} {gated_extras[0]}"
        elif stance == "defensive" and st.get("pressure_level", 0) >= 1 and gated_extras and gated_extras[0] not in base_react:
            raw_ans = f"{base_react} {gated_extras[0]}"
        else:
            raw_ans = base_react

        if is_contra:
            trust_change = min(trust_change, -2)
            trust_reason = f"Suspect grew defensive when confronted with {cname}."
        elif stance == "defensive":
            trust_change = min(trust_change, -1)
            trust_reason = f"Questioning touched on {cname}."

        ans = _dlg_format_with_tone(
            raw_ans,
            suspect_data,
            "discovered_clue",
            is_repeat=is_rep,
            is_contradiction=is_contra,
            pressure=st.get("pressure_level", 0) + (1 if is_contra else 0),
            st=st,
        )
        return {
            "answer": ans,
            "trust_change": max(-5, min(5, trust_change)),
            "trust_reason": trust_reason,
            "topic": topic_tag,
            "entity": ("clue", cname),
            "is_relevant": True,
            "is_repeat": is_rep,
            "is_contradiction": is_contra,
            "clue_confronted": cname,
            "confidence": analysis["confidence"],
            "confidence_tier": analysis["confidence_tier"],
        }

    other_sid = analysis["other_sid"]
    other_suspect = analysis["other_suspect"]
    if other_sid is not None and other_suspect is not None:
        topic_tag = f"suspect:{other_sid}"
        is_rep = _dlg_is_semantic_repeat(message, topic_tag, st)
        notes = suspect_data.get("other_suspect_notes", {})
        opinion = notes.get(str(other_sid)) or (
            f"I barely crossed paths with {other_suspect.get('name', 'them')} and cannot vouch for their movements."
        )
        ans = _dlg_format_with_tone(opinion, suspect_data, "other_suspect", is_repeat=is_rep, st=st)
        return {
            "answer": ans,
            "trust_change": max(-5, min(5, trust_change)),
            "trust_reason": trust_reason,
            "topic": topic_tag,
            "entity": ("suspect", other_sid),
            "is_relevant": True,
            "is_repeat": is_rep,
            "is_contradiction": False,
            "clue_confronted": None,
            "confidence": analysis["confidence"],
            "confidence_tier": analysis["confidence_tier"],
        }

    if analysis["other_suspects_plural"]:
        topic_tag = "other_suspects"
        is_rep = _dlg_is_semantic_repeat(message, topic_tag, st)
        notes = suspect_data.get("other_suspect_notes", {})
        parts = [
            notes.get(str(oidx)) or f"{osus.get('name', 'They')} kept mostly to themselves."
            for oidx, osus in enumerate(all_suspects) if oidx != suspect_id
        ]
        raw_ans = " ".join(parts[:2]) if parts else "I stayed at my own post and barely spoke with the others."
        ans = _dlg_format_with_tone(raw_ans, suspect_data, "other_suspect", is_repeat=is_rep, st=st)
        return {
            "answer": ans,
            "trust_change": max(-5, min(5, trust_change)),
            "trust_reason": trust_reason,
            "topic": topic_tag,
            "entity": None,
            "is_relevant": True,
            "is_repeat": is_rep,
            "is_contradiction": False,
            "clue_confronted": None,
            "confidence": analysis["confidence"],
            "confidence_tier": analysis["confidence_tier"],
        }

    if analysis["is_contradiction"]:
        topic_tag = "alibi"
        is_rep = _dlg_is_semantic_repeat(message, topic_tag, st)
        wit_note = f" ({witnesses})" if _dlg_has_verified_witness(witnesses) else ""
        raw_ans = (
            f"My account has not changed—I remained at {claimed_loc} {tw_phrase}{wit_note}, "
            f"and I never crossed into the scene."
        )
        ans = _dlg_format_with_tone(
            raw_ans,
            suspect_data,
            "alibi",
            is_repeat=is_rep,
            is_contradiction=True,
            pressure=st.get("pressure_level", 0) + 1,
            st=st,
        )
        return {
            "answer": ans,
            "trust_change": min(trust_change, -2),
            "trust_reason": "Alibi location or time was challenged.",
            "topic": topic_tag,
            "entity": None,
            "is_relevant": True,
            "is_repeat": is_rep,
            "is_contradiction": True,
            "clue_confronted": None,
            "confidence": analysis["confidence"],
            "confidence_tier": analysis["confidence_tier"],
        }

    if analysis["has_accusation"]:
        topic_tag = "accusation"
        is_rep = _dlg_is_semantic_repeat(message, topic_tag, st)
        raw_ans = (
            f"I did not commit this crime, detective. {alibi.get('statement', '')} "
            f"Accusing me without proof will only let the real culprit slip away."
        )
        ans = _dlg_format_with_tone(
            raw_ans,
            suspect_data,
            "accusation",
            is_repeat=is_rep,
            pressure=st.get("pressure_level", 0) + 1,
            st=st,
        )
        return {
            "answer": ans,
            "trust_change": min(trust_change, -3),
            "trust_reason": "Detective accused suspect directly.",
            "topic": topic_tag,
            "entity": None,
            "is_relevant": True,
            "is_repeat": is_rep,
            "is_contradiction": False,
            "clue_confronted": None,
            "confidence": analysis["confidence"],
            "confidence_tier": analysis["confidence_tier"],
        }

    top_intent = analysis["top_intent"]
    best_ki = analysis["best_ki"]
    best_sim = analysis["best_ki_sim"]

    if top_intent == "witness":
        topic_tag = "witness"
        is_rep = _dlg_is_semantic_repeat(message, topic_tag, st)
        if _dlg_has_verified_witness(witnesses):
            raw_ans = f"{witnesses} saw me around {claimed_loc} {tw_phrase}, so my account is not just my word alone."
        else:
            raw_ans = f"I was at {claimed_loc} {tw_phrase}, though I admit nobody stayed beside me as a witness ({witnesses})."
        ans = _dlg_format_with_tone(raw_ans, suspect_data, "witness", is_repeat=is_rep, st=st)
        return {
            "answer": ans,
            "trust_change": max(-5, min(5, trust_change)),
            "trust_reason": trust_reason,
            "topic": topic_tag,
            "entity": None,
            "is_relevant": True,
            "is_repeat": is_rep,
            "is_contradiction": False,
            "clue_confronted": None,
            "confidence": analysis["confidence"],
            "confidence_tier": analysis["confidence_tier"],
        }

    if top_intent in ("alibi", "timeline"):
        topic_tag = "timeline" if top_intent == "timeline" else "alibi"
        is_rep = _dlg_is_semantic_repeat(message, topic_tag, st)
        raw_ans = _dlg_assemble_alibi_answer(suspect_data, analysis, st, case)
        ans = _dlg_format_with_tone(raw_ans, suspect_data, topic_tag, is_repeat=is_rep, st=st)
        return {
            "answer": ans,
            "trust_change": max(-5, min(5, trust_change)),
            "trust_reason": trust_reason,
            "topic": topic_tag,
            "entity": None,
            "is_relevant": True,
            "is_repeat": is_rep,
            "is_contradiction": False,
            "clue_confronted": None,
            "confidence": analysis["confidence"],
            "confidence_tier": analysis["confidence_tier"],
        }

    if top_intent == "motive_victim":
        topic_tag = "motive_victim"
        is_rep = _dlg_is_semantic_repeat(message, topic_tag, st)
        raw_ans = _dlg_assemble_motive_victim_answer(suspect_data, analysis, case, st)
        ans = _dlg_format_with_tone(raw_ans, suspect_data, "motive_victim", is_repeat=is_rep, st=st)
        return {
            "answer": ans,
            "trust_change": max(-5, min(5, trust_change)),
            "trust_reason": trust_reason,
            "topic": topic_tag,
            "entity": None,
            "is_relevant": True,
            "is_repeat": is_rep,
            "is_contradiction": False,
            "clue_confronted": None,
            "confidence": analysis["confidence"],
            "confidence_tier": analysis["confidence_tier"],
        }

    if top_intent == "motive":
        topic_tag = "motive"
        is_rep = _dlg_is_semantic_repeat(message, topic_tag, st)
        if best_ki and best_ki.get("topic") == "motive" and best_sim >= 0.22:
            raw_ans = best_ki["text"]
        else:
            raw_ans = suspect_data.get("motive_summary") or "Personal worries do not turn me into a culprit, detective."
        ans = _dlg_format_with_tone(raw_ans, suspect_data, "motive", is_repeat=is_rep, st=st)
        return {
            "answer": ans,
            "trust_change": max(-5, min(5, trust_change)),
            "trust_reason": trust_reason,
            "topic": topic_tag,
            "entity": None,
            "is_relevant": True,
            "is_repeat": is_rep,
            "is_contradiction": False,
            "clue_confronted": None,
            "confidence": analysis["confidence"],
            "confidence_tier": analysis["confidence_tier"],
        }

    if top_intent == "victim":
        topic_tag = "victim"
        is_rep = _dlg_is_semantic_repeat(message, topic_tag, st)
        v_op = suspect_data.get("victim_opinion") or f"I knew them through my role ({suspect_data.get('relationship', 'associate')})."
        rel = suspect_data.get("relationship", "")
        raw_ans = v_op if not rel or rel.lower() in v_op.lower() else f"{v_op} My relationship was simple: {rel.lower()}."
        ans = _dlg_format_with_tone(raw_ans, suspect_data, "victim", is_repeat=is_rep, st=st)
        return {
            "answer": ans,
            "trust_change": max(-5, min(5, trust_change)),
            "trust_reason": trust_reason,
            "topic": topic_tag,
            "entity": None,
            "is_relevant": True,
            "is_repeat": is_rep,
            "is_contradiction": False,
            "clue_confronted": None,
            "confidence": analysis["confidence"],
            "confidence_tier": analysis["confidence_tier"],
        }

    if top_intent == "background":
        topic_tag = "role"
        is_rep = _dlg_is_semantic_repeat(message, topic_tag, st)
        bg = suspect_data.get("background") or ""
        occ = suspect_data.get("occupation") or suspect_data.get("role", "Associate")
        raw_ans = bg if bg else f"I work as the {occ}. {suspect_data.get('description', [''])[0]}"
        ans = _dlg_format_with_tone(raw_ans, suspect_data, "background", is_repeat=is_rep, st=st)
        return {
            "answer": ans,
            "trust_change": max(-5, min(5, trust_change)),
            "trust_reason": trust_reason,
            "topic": topic_tag,
            "entity": None,
            "is_relevant": True,
            "is_repeat": is_rep,
            "is_contradiction": False,
            "clue_confronted": None,
            "confidence": analysis["confidence"],
            "confidence_tier": analysis["confidence_tier"],
        }

    if top_intent == "knowledge" and best_ki is not None and best_sim >= 0.20:
        topic_tag = best_ki.get("topic", "general")
        is_rep = _dlg_is_semantic_repeat(message, topic_tag, st)
        ans = _dlg_format_with_tone(best_ki["text"], suspect_data, topic_tag, is_repeat=is_rep, st=st)
        return {
            "answer": ans,
            "trust_change": max(-5, min(5, trust_change)),
            "trust_reason": trust_reason,
            "topic": topic_tag,
            "entity": None,
            "is_relevant": True,
            "is_repeat": is_rep,
            "is_contradiction": False,
            "clue_confronted": None,
            "confidence": analysis["confidence"],
            "confidence_tier": analysis["confidence_tier"],
        }

    if top_intent == "unrelated":
        unrelated_variants = [
            f"Please stay on the case, detective. Ask me about my role as {suspect_data.get('role', 'an associate')} or where I was {tw_phrase}.",
            f"I do not see how that relates to tonight's case, detective. If you want useful answers, ask about my alibi at {claimed_loc} or the people here.",
            f"That has nothing to do with this investigation, detective—focus on the evidence or my movements {tw_phrase}.",
        ]
        raw_ans = _dlg_pick_variant(unrelated_variants, st, offset=suspect_id)
        ans = _dlg_format_with_tone(raw_ans, suspect_data, "unrelated", st=st)
        return {
            "answer": ans,
            "trust_change": 0,
            "trust_reason": "Question unrelated to investigation.",
            "topic": "unrelated",
            "entity": None,
            "is_relevant": False,
            "is_repeat": False,
            "is_contradiction": False,
            "clue_confronted": None,
            "confidence": analysis["confidence"],
            "confidence_tier": "none",
        }

    topic_tag = "unknown"
    is_rep = _dlg_is_semantic_repeat(message, topic_tag, st)
    best_unknown = analysis.get("best_unknown")
    best_unknown_sim = analysis.get("best_unknown_sim", 0.0)
    if best_unknown is not None and best_unknown_sim >= 0.16:
        raw_ans = (
            f"I honestly know nothing about {best_unknown['text']}, detective. "
            f"I stayed at {claimed_loc} {tw_phrase} and can only speak about what I directly observed."
        )
    else:
        low_conf_variants = [
            f"I cannot confirm that detail, detective—I only know what happened at {claimed_loc} {tw_phrase}. Try asking about my alibi, my role as {suspect_data.get('role', 'associate')}, or evidence you have found.",
            f"I have no solid information on that, detective, and I will not guess. Ask me where I stayed, why I knew the victim, or what I think of the others.",
            f"You are asking outside what I saw tonight near {claimed_loc}, detective. Narrow down what evidence or timeline point you want me to clarify.",
        ]
        raw_ans = _dlg_pick_variant(low_conf_variants, st, offset=suspect_id)

    ans = _dlg_format_with_tone(raw_ans, suspect_data, "unknown", is_repeat=is_rep, st=st)
    return {
        "answer": ans,
        "trust_change": max(-5, min(5, trust_change)),
        "trust_reason": trust_reason,
        "topic": topic_tag,
        "entity": None,
        "is_relevant": True,
        "is_repeat": is_rep,
        "is_contradiction": False,
        "clue_confronted": None,
        "confidence": analysis["confidence"],
        "confidence_tier": analysis["confidence_tier"],
    }


def _offline_trust_change(message):
    lowered = str(message or "").lower()
    if any(w in lowered for w in _ACCUSATION_TERMS):
        return -3, "Detective sounded accusatory."
    if any(w in lowered for w in ("please", "thank", "help", "understand", "sorry")):
        return 1, "Detective spoke politely."
    return 0, "Normal questioning."


def _offline_suspect_reply(case, suspect_id, message, evidence_names):
    return _generate_local_suspect_reply(case, suspect_id, message, evidence_names, st=None)


def _handle_suspect_simple_intent(intent, suspect_id):
    if intent == "greeting":
        return {"answer": "Hello, detective. Please ask your questions about tonight.", "trust_change": 0, "trust_reason": "Polite greeting."}
    if intent == "goodbye":
        return {"answer": "Goodbye, detective. I will be here if you need more answers.", "trust_change": 0, "trust_reason": "Polite farewell."}
    if intent == "thanks":
        return {"answer": "You are welcome, detective. Let me know what else you need.", "trust_change": 1, "trust_reason": "Polite tone."}
    return {"answer": "Could you ask a clearer question about the case, detective?", "trust_change": 0, "trust_reason": "Unclear input."}


def ask_suspect_with_assessment(suspect_id, message, evidence_names=None):
    """Ask suspect in character using local Python Dynamic Question Understanding (no Gemini calls)."""
    case = ACTIVE_CASE or DEFAULT_CASE
    if not isinstance(suspect_id, int) or not (0 <= suspect_id < len(case["suspects"])):
        raise ValueError(f"Unknown suspect id: {suspect_id}")

    suspect_data = case["suspects"][suspect_id]
    _normalize_case_dialogue_profiles(case)
    evidence_names = list(evidence_names or [])

    with _lock:
        request_epoch = _chat_epoch
        st_snapshot = {
            "meaningful_turns": _interrogation_state[suspect_id]["meaningful_turns"],
            "asked_normalized": list(_interrogation_state[suspect_id]["asked_normalized"]),
            "statements": list(_interrogation_state[suspect_id]["statements"]),
            "contradictions": list(_interrogation_state[suspect_id]["contradictions"]),
            "asked_topics": list(_interrogation_state[suspect_id].get("asked_topics", [])),
            "topic_counts": dict(_interrogation_state[suspect_id].get("topic_counts", {})),
            "last_topic": _interrogation_state[suspect_id].get("last_topic"),
            "last_entity": _interrogation_state[suspect_id].get("last_entity"),
            "confronted_clues": list(_interrogation_state[suspect_id].get("confronted_clues", [])),
            "pressure_level": _interrogation_state[suspect_id].get("pressure_level", 0),
            "recent_replies": list(_interrogation_state[suspect_id].get("recent_replies", [])),
        }

    _, cleaned_msg = _dlg_preprocess_text(message)
    has_prior_topic = bool(st_snapshot.get("last_topic"))
    is_short_followup = has_prior_topic and cleaned_msg in _FOLLOWUP_PHRASES

    intent = None if is_short_followup else _classify_simple_intent(message)
    if intent is not None:
        result = _handle_suspect_simple_intent(intent, suspect_id)
        with _lock:
            if request_epoch == _chat_epoch:
                _chat_history[suspect_id].append({"role": "user", "text": message})
                _chat_history[suspect_id].append({"role": "assistant", "text": result["answer"]})
            turns = _interrogation_state[suspect_id]["meaningful_turns"]
        result["meaningful_turn_counted"] = False
        result["meaningful_turns"] = turns
        return result

    norm_q = re.sub(r"[^\w\s]", "", (message or "").lower()).strip()
    try:
        parsed = _generate_local_suspect_reply(case, suspect_id, message, evidence_names, st=st_snapshot)
    except Exception:
        alibi_stmt = suspect_data.get("alibi", {}).get("statement") or "I have nothing further to add right now, detective."
        parsed = {
            "answer": alibi_stmt,
            "trust_change": 0,
            "trust_reason": "Standard reply.",
            "topic": "alibi",
            "entity": None,
            "is_relevant": True,
            "is_repeat": norm_q in st_snapshot["asked_normalized"],
            "is_contradiction": False,
            "clue_confronted": None,
        }

    answer = str(parsed.get("answer", "")).strip()
    trust_change = max(-5, min(5, int(parsed.get("trust_change", 0))))
    trust_reason = str(parsed.get("trust_reason", "Assessment completed.")).strip()
    is_relevant = bool(parsed.get("is_relevant", True))
    is_repeat = bool(parsed.get("is_repeat", False))
    is_contradiction = bool(parsed.get("is_contradiction", False))
    topic_tag = parsed.get("topic") or "general"
    entity_tag = parsed.get("entity")
    clue_confronted = parsed.get("clue_confronted")

    counted = False
    turns = 0
    with _lock:
        if request_epoch == _chat_epoch:
            history = _chat_history[suspect_id]
            history.append({"role": "user", "text": message})
            history.append({"role": "assistant", "text": answer})

            st = _interrogation_state[suspect_id]
            if is_relevant and topic_tag != "unrelated":
                st["last_topic"] = topic_tag
                if entity_tag is not None:
                    st["last_entity"] = entity_tag
                if topic_tag not in st["asked_topics"]:
                    st["asked_topics"].append(topic_tag)
                st["topic_counts"][topic_tag] = st["topic_counts"].get(topic_tag, 0) + 1
                if clue_confronted and clue_confronted not in st["confronted_clues"]:
                    st["confronted_clues"].append(clue_confronted)
                if is_contradiction or trust_change <= -2 or is_repeat:
                    st["pressure_level"] = min(5, st.get("pressure_level", 0) + 1)
                st["recent_replies"] = (st.get("recent_replies", []) + [(topic_tag, answer)])[-6:]

                if len(answer) >= 18 and norm_q and norm_q not in st["asked_normalized"] and not is_repeat:
                    st["asked_normalized"].append(norm_q)
                    st["meaningful_turns"] += 1
                    counted = True
                    snippet = f"Q: {message.strip()} -> A: {answer}"
                    st["statements"].append(snippet[:220])
                if is_contradiction or (trust_change < 0 and any(k in answer.lower() for k in ("never", "did not", "alibi", "cannot prove"))):
                    contra_entry = f"[{clue_confronted}] {answer}"[:180] if clue_confronted else answer[:180]
                    if contra_entry not in st["contradictions"]:
                        st["contradictions"].append(contra_entry)
            else:
                st["recent_replies"] = (st.get("recent_replies", []) + [(topic_tag, answer)])[-6:]
            turns = st["meaningful_turns"]

    return {
        "answer": answer,
        "trust_change": trust_change,
        "trust_reason": trust_reason,
        "meaningful_turn_counted": counted,
        "meaningful_turns": turns,
    }


def ask_suspect(suspect_id, message, evidence_names=None):
    return ask_suspect_with_assessment(suspect_id, message, evidence_names=evidence_names)["answer"]




def _build_assistant_context_block(
    *,
    case_title,
    case_category,
    case_description,
    victim_info,
    suspects_info,
    discovered_clues,
    all_clues,
    questioned_suspects,
    interrogation_summaries,
    current_chapter,
):
    discovered_set = set(discovered_clues or [])
    clue_lines = []
    for c in (all_clues or []):
        cname = c.get("name", "")
        if cname in discovered_set:
            desc = " ".join(c.get("description", [])) if isinstance(c.get("description"), list) else str(c.get("description", ""))
            clue_lines.append(f"- [FOUND] {cname}: {desc}")
        else:
            clue_lines.append("- [NOT YET FOUND BY DETECTIVE] (keep exact clue unspoiled)")

    suspect_lines = []
    for idx, s in enumerate(suspects_info or []):
        sname = s.get("name", f"Suspect {idx + 1}")
        srole = s.get("role", "")
        srel = s.get("relationship", "")
        sdesc = " ".join(s.get("description", [])) if isinstance(s.get("description"), list) else str(s.get("description", ""))
        summary_data = (interrogation_summaries or {}).get(idx, {})
        stmt_list = summary_data.get("statements") or []
        stmt_txt = " | ".join(stmt_list[-2:]) if stmt_list else "Not interrogated in depth yet."
        suspect_lines.append(
            f"- {sname} ({srole}; {srel}): {sdesc} | Interrogation notes: {stmt_txt}"
        )

    return (
        f"CURRENT CASE TITLE: {case_title}\n"
        f"CASE CATEGORY: {case_category or 'Mystery'}\n"
        f"VICTIM: {victim_info or 'See story summary'}\n"
        f"CURRENT CHAPTER: {current_chapter}\n"
        f"STORY:\n{case_description}\n\n"
        f"SUSPECTS:\n" + ("\n".join(suspect_lines) or "None loaded") + "\n\n"
        f"EVIDENCE STATUS ({len(discovered_set)} found):\n" + ("\n".join(clue_lines) or "None found yet") + "\n\n"
        f"SUSPECTS QUESTIONED: {', '.join(questioned_suspects) if questioned_suspects else 'None yet'}"
    )


def ask_assistant(
    message,
    case_title="",
    case_description="",
    suspects_info=None,
    discovered_clues=None,
    questioned_suspects=None,
    chat_history=None,
    *,
    case_category="",
    victim_info="",
    all_clues=None,
    interrogation_summaries=None,
    current_chapter="Investigation",
):
    """Answer detective's question strictly using active case data via Gemini.
    Never invents answers when offline: returns 'CONNECTION INTERRUPTED' if Gemini fails.
    """
    question = (message or "").strip()
    if not question:
        return "Please type a question about the current case, detective."

    context_block = _build_assistant_context_block(
        case_title=case_title,
        case_category=case_category,
        case_description=case_description,
        victim_info=victim_info,
        suspects_info=suspects_info,
        discovered_clues=discovered_clues,
        all_clues=all_clues,
        questioned_suspects=questioned_suspects,
        interrogation_summaries=interrogation_summaries,
        current_chapter=current_chapter,
    )

    system_prompt = (
        "You are the detective's AI Assistant inside the game AI Detective.\n"
        "RULES:\n"
        "1. Answer ONLY using the active case information below.\n"
        "2. Use simple, clear, natural English (2 to 4 short sentences).\n"
        "3. Never invent clues, forensic lab results, or suspect statements that are not in the context.\n"
        "4. Never mix up details from any other case.\n"
        "5. Never reveal or spoil the culprit directly—help the detective think through connections, contradictions, and what to check next.\n"
        "6. If a clue has not been found yet or info is missing, say clearly what is still unknown.\n"
        "7. Distinguish possibilities from confirmed facts.\n"
    )

    history_lines = []
    for item in (chat_history or [])[-6:]:
        speaker = "Detective" if item.get("role") == "user" else "AI Assistant"
        history_lines.append(f"{speaker}: {item.get('text', '')}")
    history_block = "\n".join(history_lines) if history_lines else "None"

    full_prompt = (
        f"{system_prompt}\n"
        f"ACTIVE INVESTIGATION CONTEXT:\n{context_block}\n\n"
        f"RECENT ASSISTANT CHAT:\n{history_block}\n\n"
        f"DETECTIVE QUESTION: {question}"
    )

    timed_out = False
    quota_hit = False
    if _client is not None:
        config = {"temperature": 0.3, "max_output_tokens": 300}
        if "2.5" in (MODEL_NAME or ""):
            config["thinking_config"] = {"thinking_budget": 0}
        try:
            try:
                resp = _client.models.generate_content(
                    model=MODEL_NAME,
                    contents=full_prompt,
                    config=config,
                )
            except Exception as cfg_exc:
                if "thinking_config" in config and ("thinking" in str(cfg_exc).lower() or isinstance(cfg_exc, TypeError)):
                    config.pop("thinking_config", None)
                    resp = _client.models.generate_content(
                        model=MODEL_NAME,
                        contents=full_prompt,
                        config=config,
                    )
                else:
                    raise
            reply = str(_extract_gemini_response_text(resp) or "").strip()
            if reply:
                return reply
        except Exception as exc:
            print(f"Gemini assistant error: {exc}")
            if _is_quota_exceeded_error(exc):
                quota_hit = True
            elif _is_deadline_or_timeout_error(exc):
                timed_out = True

    if timed_out:
        timeout_sec = max(10, GEMINI_TIMEOUT_MS // 1000)
        return (
            f"RESPONSE TIMED OUT — Gemini took longer than {timeout_sec}s to respond. "
            "Your chat history is saved; click RETRY below to send your question again."
        )
    if quota_hit:
        return (
            "CONNECTION INTERRUPTED — Gemini quota exhausted (429). "
            "Please try again after the quota resets or check your API billing/limits."
        )
    return "CONNECTION INTERRUPTED — Unable to reach Gemini AI Assistant service. Please check your internet connection and GEMINI_API_KEY, then click RETRY."



def _offline_evaluate_reasoning(theory, suspect_name, evidence_names):
    cleaned = (theory or "").strip()
    lowered = cleaned.lower()
    mentioned = [n for n in (evidence_names or []) if n.lower() in lowered]
    strengths, weaknesses = [], []
    score = 20 if len(cleaned) >= 25 else 5
    if suspect_name and suspect_name.lower() in lowered:
        strengths.append(f"You named {suspect_name}.")
        score += 15
    if mentioned:
        strengths.append(f"You cited clues: {', '.join(mentioned)}.")
        score += min(45, len(mentioned) * 15)
    else:
        weaknesses.append("Mention specific clues you discovered.")
    if any(w in lowered for w in ("because", "since", "so", "shows", "alibi", "time")):
        strengths.append("You connected clues to an alibi.")
        score += 20
    else:
        weaknesses.append("Explain how clues contradict the suspect's alibi.")
    return {
        "score": max(0, min(100, score)),
        "feedback": "Reviewed using discovered clues and reasoning links.",
        "strengths": strengths,
        "weaknesses": weaknesses,
    }


def evaluate_detective_reasoning(theory, suspect_name, evidence_names):
    if _client is None:
        return _offline_evaluate_reasoning(theory, suspect_name, evidence_names)
    prompt = (
        f"Review this detective theory in simple English without revealing the culprit.\n"
        f"Suspect: {suspect_name}\nClues found: {json.dumps(evidence_names)}\nTheory: {theory}\n"
        "Return JSON with keys: score (0-100), feedback, strengths (list), weaknesses (list)."
    )
    try:
        res = _gemini_generate_json(prompt, temperature=0.2, max_output_tokens=400, contents=prompt)
        return {
            "score": max(0, min(100, int(res.get("score", 0)))),
            "feedback": str(res.get("feedback", "")),
            "strengths": res.get("strengths", []),
            "weaknesses": res.get("weaknesses", []),
        }
    except Exception:
        return _offline_evaluate_reasoning(theory, suspect_name, evidence_names)
