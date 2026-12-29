import asyncio
import os
import random
import re
import string
import threading
import time
import xml.etree.ElementTree as ET
import zipfile
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from typing import Dict, List, Optional, Set

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
WORDS_XLSX_PATH = os.environ.get(
    "IMPOSTER_WORDS_PATH",
    os.path.join(BASE_DIR, "impostor_game_words.xlsx"),
)
MAX_PLAYERS_PER_ROOM = int(os.environ.get("MAX_PLAYERS_PER_ROOM", "20"))
ROOM_TTL_SECONDS = int(os.environ.get("ROOM_TTL_SECONDS", str(2 * 3600)))
RECONNECT_TIMEOUT_SECONDS = int(os.environ.get("RECONNECT_TIMEOUT_SECONDS", str(30 * 60)))
WS_DISCONNECT_GRACE_SEC = float(os.environ.get("WS_DISCONNECT_GRACE_SEC", "4.0"))
STARTED_AT = time.time()

# Capacitor native WebView origins must always be allowed so Android/iOS APKs can reach the API
CAPACITOR_ORIGINS = [
    "https://localhost",
    "http://localhost",
    "capacitor://localhost",
    "ionic://localhost",
]

_raw_allowed = [
    o.strip().rstrip("/")
    for o in os.environ.get("ALLOWED_ORIGINS", "").split(",")
    if o.strip()
]
if _raw_allowed and _raw_allowed != ["*"]:
    ALLOWED_ORIGINS = list(dict.fromkeys(_raw_allowed + CAPACITOR_ORIGINS))
    ALLOW_ORIGIN_REGEX = None
else:
    # Allow Capacitor origins, Render deployments, and local dev servers when ALLOWED_ORIGINS is unset
    ALLOWED_ORIGINS = list(CAPACITOR_ORIGINS)
    ALLOW_ORIGIN_REGEX = r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$|^https://[a-z0-9-]+\.onrender\.com$"

ROOM_CODE_RE = re.compile(r"^[a-z0-9]{6}$")

# Temporary in-memory room store (RAM only — no database / no persistent disk)
ROOM_LOCK = threading.RLock()
ROOMS: Dict[str, dict] = {}
DISCONNECT_TASKS: Dict[tuple, asyncio.Task] = {}

# Ordered for maximum hue contrast between adjacent players on dark backgrounds
PLAYER_COLORS = [
    "#f43f5e",  # Rose
    "#38bdf8",  # Sky
    "#facc15",  # Yellow
    "#34d399",  # Emerald
    "#c084fc",  # Purple
    "#fb923c",  # Orange
    "#60a5fa",  # Blue
    "#a3e635",  # Lime
    "#f472b6",  # Pink
    "#2dd4bf",  # Teal
    "#e879f9",  # Fuchsia
    "#4ade80",  # Green
    "#f87171",  # Red
    "#22d3ee",  # Cyan
    "#fbbf24",  # Amber
    "#818cf8",  # Indigo
    "#fb7185",  # Light Rose
    "#38a169",  # Forest Green
    "#a78bfa",  # Violet
    "#fdba74",  # Peach
]
ROOM_COLORS = PLAYER_COLORS


def assign_unique_color(room: dict) -> str:
    """Assign a unique high-contrast color not currently used by any player in this room."""
    used = {str(p.get("color", "")).lower() for p in room.get("players", []) if p.get("color")}
    for color in PLAYER_COLORS:
        if color.lower() not in used:
            return color
    # Fallback for rooms larger than the palette: golden-angle HSL spacing
    idx = len(room.get("players", []))
    for offset in range(60):
        hue = int(((idx + offset) * 137.508) % 360)
        candidate = f"hsl({hue}, 78%, 62%)"
        if candidate.lower() not in used:
            return candidate
    return PLAYER_COLORS[idx % len(PLAYER_COLORS)]

ROOM_THEMES = [
    {
        "name": "Crimson",
        "bg": "#260b14",
        "grad": "radial-gradient(circle at 20% 20%, rgba(225, 29, 72, 0.35) 0%, transparent 60%)",
        "border": "rgba(244, 63, 94, 0.5)",
        "cover": "linear-gradient(135deg, #4c0519 0%, #881337 50%, #1e1b4b 100%)",
        "hex": "#f43f5e",
    },
    {
        "name": "Ocean",
        "bg": "#08182b",
        "grad": "radial-gradient(circle at 20% 20%, rgba(14, 165, 233, 0.35) 0%, transparent 60%)",
        "border": "rgba(56, 189, 248, 0.5)",
        "cover": "linear-gradient(135deg, #082f49 0%, #0369a1 50%, #0f172a 100%)",
        "hex": "#38bdf8",
    },
    {
        "name": "Emerald",
        "bg": "#07211a",
        "grad": "radial-gradient(circle at 20% 20%, rgba(16, 185, 129, 0.35) 0%, transparent 60%)",
        "border": "rgba(52, 211, 153, 0.5)",
        "cover": "linear-gradient(135deg, #022c22 0%, #047857 50%, #0f172a 100%)",
        "hex": "#34d399",
    },
    {
        "name": "Violet",
        "bg": "#1c0f2b",
        "grad": "radial-gradient(circle at 20% 20%, rgba(139, 92, 246, 0.35) 0%, transparent 60%)",
        "border": "rgba(167, 139, 250, 0.5)",
        "cover": "linear-gradient(135deg, #2e1065 0%, #6d28d9 50%, #0f172a 100%)",
        "hex": "#a78bfa",
    },
    {
        "name": "Amber",
        "bg": "#261705",
        "grad": "radial-gradient(circle at 20% 20%, rgba(245, 158, 11, 0.35) 0%, transparent 60%)",
        "border": "rgba(251, 191, 36, 0.5)",
        "cover": "linear-gradient(135deg, #451a03 0%, #b45309 50%, #0f172a 100%)",
        "hex": "#fbbf24",
    },
    {
        "name": "Teal",
        "bg": "#062124",
        "grad": "radial-gradient(circle at 20% 20%, rgba(20, 184, 166, 0.35) 0%, transparent 60%)",
        "border": "rgba(45, 212, 191, 0.5)",
        "cover": "linear-gradient(135deg, #042f2e 0%, #0f766e 50%, #0f172a 100%)",
        "hex": "#2dd4bf",
    },
]

DEFAULT_WORD_BANK = [
    {"word": "Mango", "hint": "Fruit", "similar": "Pineapple"},
    {"word": "Cricket", "hint": "Sport", "similar": "Baseball"},
    {"word": "Ocean", "hint": "Nature", "similar": "Lake"},
    {"word": "Bicycle", "hint": "Vehicle", "similar": "Scooter"},
    {"word": "Pizza", "hint": "Food", "similar": "Burger"},
    {"word": "Inception", "hint": "Movie", "similar": "Tenet"},
    {"word": "Titanic", "hint": "Movie", "similar": "Poseidon"},
    {"word": "Football", "hint": "Sport", "similar": "Futsal"},
    {"word": "Badminton", "hint": "Sport", "similar": "Squash"},
    {"word": "Helicopter", "hint": "Vehicle", "similar": "Drone"},
    {"word": "Violin", "hint": "Instrument", "similar": "Cello"},
    {"word": "Dhaka", "hint": "City", "similar": "Kolkata"},
    {"word": "Japan", "hint": "Country", "similar": "South Korea"},
    {"word": "Sundarbans", "hint": "Forest", "similar": "Mekong Delta"},
]

EXCEL_CACHE = {"mtime": None, "words": [], "by_category": {}, "error": None}


# ---------------------------------------------------------------------------
# Simple Sliding-Window Rate Limiter (protects create/join/reconnect)
# ---------------------------------------------------------------------------
class RateLimiter:
    def __init__(self):
        self._hits: Dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str, limit: int, window_sec: int) -> bool:
        now = time.time()
        with self._lock:
            dq = self._hits[key]
            cutoff = now - window_sec
            while dq and dq[0] < cutoff:
                dq.popleft()
            if len(dq) >= limit:
                return False
            dq.append(now)
            return True


RATE_LIMITER = RateLimiter()


def client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


# ---------------------------------------------------------------------------
# WebSocket Connection Manager (strictly isolated per room)
# ---------------------------------------------------------------------------
class ConnectionManager:
    def __init__(self):
        # room_code_upper -> player_id -> set of WebSocket
        self._rooms: Dict[str, Dict[str, Set[WebSocket]]] = defaultdict(lambda: defaultdict(set))

    def connect(self, code: str, player_id: str, ws: WebSocket):
        self._rooms[code.upper()][player_id].add(ws)

    def disconnect(self, code: str, player_id: str, ws: WebSocket):
        key = code.upper()
        room_map = self._rooms.get(key)
        if not room_map:
            return
        sockets = room_map.get(player_id)
        if sockets:
            sockets.discard(ws)
            if not sockets:
                del room_map[player_id]
        if not room_map:
            del self._rooms[key]

    def has_active_socket(self, code: str, player_id: str) -> bool:
        room_map = self._rooms.get(code.upper())
        return bool(room_map and room_map.get(player_id))

    def total_sockets(self) -> int:
        return sum(
            len(sockets)
            for room_map in self._rooms.values()
            for sockets in room_map.values()
        )

    async def broadcast_room(self, code: str):
        key = code.upper()
        room_map = self._rooms.get(key)
        if not room_map:
            return

        targets = []
        with ROOM_LOCK:
            room = ROOMS.get(key)
            if not room:
                for pid, sockets in list(room_map.items()):
                    for ws in list(sockets):
                        targets.append((pid, ws, {"type": "room_closed", "error": "Room was closed."}))
            else:
                for pid, sockets in list(room_map.items()):
                    if pid in room.get("kickedIds", set()):
                        payload = {
                            "type": "kicked",
                            "error": "You were removed from the room by the host.",
                        }
                    else:
                        payload = {
                            "type": "room_state",
                            "room": sanitize_room(room, viewer_id=pid),
                        }
                    for ws in list(sockets):
                        targets.append((pid, ws, payload))

        for pid, ws, payload in targets:
            try:
                await asyncio.wait_for(ws.send_json(payload), timeout=2.0)
                if payload["type"] in ("kicked", "room_closed"):
                    await asyncio.wait_for(ws.close(code=1000), timeout=1.0)
                    self.disconnect(key, pid, ws)
            except Exception:
                self.disconnect(key, pid, ws)

    async def close_room(self, code: str, reason: str = "Room was disbanded by the host."):
        key = code.upper()
        room_map = self._rooms.get(key)
        if not room_map:
            return
        targets = [
            (pid, ws)
            for pid, sockets in list(room_map.items())
            for ws in list(sockets)
        ]
        for pid, ws in targets:
            try:
                await asyncio.wait_for(
                    ws.send_json({"type": "room_closed", "error": reason}),
                    timeout=2.0,
                )
            except Exception:
                pass
            try:
                await asyncio.wait_for(ws.close(code=1000), timeout=1.0)
            except Exception:
                pass
            self.disconnect(key, pid, ws)
        self._rooms.pop(key, None)

    async def send_kicked(self, code: str, player_id: str):
        key = code.upper()
        room_map = self._rooms.get(key)
        if not room_map:
            return
        for ws in list(room_map.get(player_id, set())):
            try:
                await asyncio.wait_for(
                    ws.send_json({
                        "type": "kicked",
                        "error": "You were removed from the room by the host.",
                    }),
                    timeout=2.0,
                )
            except Exception:
                pass
            try:
                await asyncio.wait_for(ws.close(code=1000), timeout=1.0)
            except Exception:
                pass
            self.disconnect(key, player_id, ws)


WS_MANAGER = ConnectionManager()


# ---------------------------------------------------------------------------
# Excel Word Bank Loader (stdlib only, auto-reloads when file changes)
# ---------------------------------------------------------------------------
def _excel_col_index(cell_ref: str) -> int:
    match = re.match(r"([A-Z]+)", cell_ref or "A1")
    letters = match.group(1) if match else "A"
    idx = 0
    for ch in letters:
        idx = idx * 26 + (ord(ch) - 64)
    return idx - 1


def load_words_from_excel(path: str = WORDS_XLSX_PATH):
    if not os.path.exists(path):
        EXCEL_CACHE["error"] = f"Word bank file not found: {os.path.basename(path)}"
        return DEFAULT_WORD_BANK, {}

    mtime = os.path.getmtime(path)
    if EXCEL_CACHE["mtime"] == mtime and EXCEL_CACHE["words"]:
        return EXCEL_CACHE["words"], EXCEL_CACHE["by_category"]

    ns = {"main": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    entries = []
    by_category: Dict[str, list] = {}

    try:
        with zipfile.ZipFile(path, "r") as zf:
            shared_strings = []
            if "xl/sharedStrings.xml" in zf.namelist():
                ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
                for si in ss_root.findall("main:si", ns):
                    text = "".join(
                        t.text or ""
                        for t in si.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t")
                    )
                    shared_strings.append(text)

            sheet_name = "xl/worksheets/sheet1.xml"
            if sheet_name not in zf.namelist():
                EXCEL_CACHE["error"] = "Excel file missing sheet1.xml; using default word bank."
                return DEFAULT_WORD_BANK, {}

            sh_root = ET.fromstring(zf.read(sheet_name))
            raw_rows = []
            for row in sh_root.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}row"):
                cells = {}
                for c in row.findall("main:c", ns):
                    ref = c.attrib.get("r", "A1")
                    ctype = c.attrib.get("t")
                    v_el = c.find("main:v", ns)
                    is_el = c.find("main:is", ns)
                    if ctype == "s" and v_el is not None and v_el.text is not None:
                        cells[_excel_col_index(ref)] = shared_strings[int(v_el.text)]
                    elif ctype == "inlineStr" and is_el is not None:
                        cells[_excel_col_index(ref)] = "".join(
                            t.text or ""
                            for t in is_el.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t")
                        )
                    elif v_el is not None and v_el.text is not None:
                        cells[_excel_col_index(ref)] = v_el.text
                if cells:
                    raw_rows.append((str(cells.get(0, "")).strip(), str(cells.get(1, "")).strip()))

        cat_col, word_col = 0, 1
        data_rows = raw_rows
        if raw_rows:
            h0, h1 = raw_rows[0][0].lower(), raw_rows[0][1].lower()
            if "category" in (h0, h1) or "word" in (h0, h1):
                if "word" in h0 and "category" in h1:
                    cat_col, word_col = 1, 0
                data_rows = raw_rows[1:]

        seen_pairs = set()
        for r in data_rows:
            category = r[cat_col].strip()
            word = r[word_col].strip()
            if not category or not word:
                continue
            key = (category.lower(), word.lower())
            if key in seen_pairs:
                continue
            seen_pairs.add(key)
            by_category.setdefault(category, []).append(word)
            entries.append({"category": category, "word": word})

        if not entries:
            EXCEL_CACHE["error"] = "Excel file contains no valid (Category, Word) rows; using default word bank."
            return DEFAULT_WORD_BANK, {}

        EXCEL_CACHE["mtime"] = mtime
        EXCEL_CACHE["words"] = entries
        EXCEL_CACHE["by_category"] = by_category
        EXCEL_CACHE["error"] = None
        print(f"Loaded {len(entries)} words across {len(by_category)} categories from {os.path.basename(path)}")
        return entries, by_category
    except Exception as exc:
        EXCEL_CACHE["error"] = f"Failed to load Excel word bank: {exc}"
        print(f"Warning: {EXCEL_CACHE['error']}")
        return DEFAULT_WORD_BANK, {}


def pick_random_round_word(room: dict) -> dict:
    entries, by_category = load_words_from_excel()
    if not by_category:
        return random.choice(DEFAULT_WORD_BANK)

    used_keys = room.setdefault("usedWordKeys", set())
    last_cat = room.get("lastCategory")

    available = [
        e for e in entries
        if (e["category"].lower(), e["word"].lower()) not in used_keys
    ]
    if not available:
        used_keys.clear()
        available = list(entries)

    diff_cat = [e for e in available if e["category"] != last_cat]
    pool = diff_cat if diff_cat else available

    categories_in_pool = list({e["category"] for e in pool})
    chosen_cat = random.choice(categories_in_pool)
    words_in_cat = [e for e in pool if e["category"] == chosen_cat]
    chosen = random.choice(words_in_cat)

    used_keys.add((chosen["category"].lower(), chosen["word"].lower()))
    room["lastCategory"] = chosen["category"]

    same_cat_others = [
        w for w in by_category.get(chosen["category"], [])
        if w.lower() != chosen["word"].lower()
    ]
    similar = random.choice(same_cat_others) if same_cat_others else chosen["category"]

    return {
        "word": chosen["word"],
        "hint": chosen["category"],
        "category": chosen["category"],
        "similar": similar,
    }


# ---------------------------------------------------------------------------
# Room Helpers & Game State Machine
# ---------------------------------------------------------------------------
def normalize_room_code(raw: str) -> str:
    return str(raw or "").strip().lower()


def generate_room_code() -> str:
    chars = string.ascii_lowercase + string.digits
    for _ in range(200):
        code = "".join(random.choice(chars) for _ in range(6))
        if code.upper() not in ROOMS:
            return code
    return "".join(random.choice(chars) for _ in range(6))


def generate_player_id() -> str:
    return "".join(random.choice(string.ascii_lowercase + string.digits) for _ in range(12))


def generate_reconnect_code(room: dict) -> str:
    existing = {p.get("reconnectCode") for p in room.get("players", []) if p.get("reconnectCode")}
    for _ in range(200):
        code = "".join(random.choice(string.digits) for _ in range(8))
        if code not in existing:
            return code
    return "".join(random.choice(string.digits) for _ in range(8))


def find_player(room: dict, player_id: str = "", player_name: str = "") -> Optional[dict]:
    pid = (player_id or "").strip()
    if pid:
        found = next((p for p in room["players"] if p.get("id") == pid), None)
        if found:
            return found
    pname = (player_name or "").strip().lower()
    if pname:
        return next((p for p in room["players"] if p["name"].lower() == pname), None)
    return None


def cancel_room_disconnect_tasks(room_key: str):
    stale_keys = [k for k in DISCONNECT_TASKS if k[0] == room_key]
    for k in stale_keys:
        task = DISCONNECT_TASKS.pop(k, None)
        if task:
            task.cancel()


def delete_room_from_ram(code: str) -> bool:
    key = code.upper()
    cancel_room_disconnect_tasks(key)
    with ROOM_LOCK:
        existed = key in ROOMS
        ROOMS.pop(key, None)
        return existed


def cleanup_old_rooms() -> List[str]:
    now = time.time()
    cutoff = now - ROOM_TTL_SECONDS
    disc_cutoff = now - RECONNECT_TIMEOUT_SECONDS
    expired_rooms: List[str] = []
    with ROOM_LOCK:
        stale = [k for k, v in ROOMS.items() if v.get("updatedAt", 0) < cutoff]
        for k in stale:
            cancel_room_disconnect_tasks(k)
            ROOMS.pop(k, None)
            expired_rooms.append(k)

        # Clean up disconnected players whose reconnection timeout has expired
        for k, room in list(ROOMS.items()):
            remaining = []
            removed_any = False
            for p in room["players"]:
                disc_at = p.get("disconnectedAt")
                if p.get("isDisconnected") and disc_at and disc_at < disc_cutoff:
                    removed_any = True
                    continue
                remaining.append(p)
            if removed_any:
                if not remaining:
                    cancel_room_disconnect_tasks(k)
                    ROOMS.pop(k, None)
                    expired_rooms.append(k)
                else:
                    room["players"] = remaining
                    if not any(p["isHost"] for p in remaining):
                        connected = [p for p in remaining if not p.get("isDisconnected")]
                        new_host = connected[0] if connected else remaining[0]
                        new_host["isHost"] = True
                        room["host"] = new_host["name"]
                    room["version"] += 1
                    room["updatedAt"] = now
    return expired_rooms


def resolve_start_countdown_if_due(room: dict) -> bool:
    if room["phase"] != "starting":
        return False
    ends_at = room.get("startCountdownEndsAt")
    if ends_at is None or time.time() < ends_at:
        return False
    room["phase"] = "game"
    room["startCountdownEndsAt"] = None
    room["version"] += 1
    room["updatedAt"] = time.time()
    return True


def finalize_votes_if_complete(room: dict) -> bool:
    if room["phase"] not in ("game", "voting"):
        return False
    active_players = [p for p in room["players"] if not p["isEliminated"]]
    if not active_players:
        return False

    votes = room.get("votes", {})
    confirmed_names = {k.lower() for k in votes.keys()}
    if not all(p["name"].lower() in confirmed_names for p in active_players):
        return False

    tally: Dict[str, int] = {}
    for target_name in votes.values():
        tally[target_name] = tally.get(target_name, 0) + 1

    max_votes = max(tally.values())
    top_targets = [name for name, cnt in tally.items() if cnt == max_votes]
    was_tie = len(top_targets) > 1
    chosen = random.choice(top_targets)

    room["selectedVotePlayer"] = chosen
    room["voteTally"] = tally
    room["wasTie"] = was_tie
    room["phase"] = "countdown"
    room["countdownEndsAt"] = time.time() + 3.0
    room["version"] += 1
    room["updatedAt"] = time.time()
    return True


def resolve_countdown_if_due(room: dict) -> bool:
    if room["phase"] != "countdown":
        return False
    ends_at = room.get("countdownEndsAt")
    if ends_at is None or time.time() < ends_at:
        return False

    target_name = room.get("selectedVotePlayer")
    target = next((p for p in room["players"] if p["name"] == target_name), None)
    was_imposter = False

    if target:
        target["isEliminated"] = True
        if target["isImposter"]:
            was_imposter = True
            room["remainingImposters"] = max(0, room["remainingImposters"] - 1)
            for p in room["players"]:
                if not p["isImposter"] and not p["isEliminated"]:
                    p["score"] += 10
        else:
            for p in room["players"]:
                if p["isImposter"]:
                    p["score"] += 10

    active_left = sum(1 for p in room["players"] if not p["isEliminated"])
    is_final = (
        room["remainingImposters"] <= 0
        or room["settings"]["matchMode"] == "single_vote"
        or active_left <= 2
    )

    tally = room.get("voteTally") or {}
    revealed_imposters = [p["name"] for p in room["players"] if p["isImposter"]] if is_final else []
    revealed_word = room["roundWord"]["word"] if (is_final and room.get("roundWord")) else None
    revealed_category = (
        (room["roundWord"].get("category") or room["roundWord"].get("hint"))
        if (is_final and room.get("roundWord"))
        else None
    )
    room["lastVoteResult"] = {
        "targetName": target["name"] if target else (target_name or ""),
        "wasImposter": was_imposter,
        "isFinal": is_final,
        "votesReceived": tally.get(target["name"], 0) if target else 0,
        "wasTie": bool(room.get("wasTie", False)),
        "voteTally": dict(tally),
        "revealedImposters": revealed_imposters,
        "revealedWord": revealed_word,
        "revealedCategory": revealed_category,
    }
    room["phase"] = "result"
    room["countdownEndsAt"] = None
    room["version"] += 1
    room["updatedAt"] = time.time()
    return True


def sanitize_room(room: dict, viewer_name: str = "", viewer_id: str = "") -> dict:
    resolve_start_countdown_if_due(room)
    resolve_countdown_if_due(room)
    me = find_player(room, viewer_id, viewer_name)
    is_host = bool(me and me["isHost"] and not me.get("isDisconnected"))

    round_word = room.get("roundWord")
    my_secret = None
    if me and round_word and room["phase"] in ("game", "voting", "countdown", "result", "leaderboard"):
        if me["isImposter"]:
            clue_mode = room["settings"]["clueMode"]
            my_secret = {
                "isImposter": True,
                "clueMode": clue_mode,
                "clue": round_word["hint"] if clue_mode == "hint" else round_word["similar"],
            }
        else:
            my_secret = {
                "isImposter": False,
                "word": round_word["word"],
            }

    ready_set = set(n.lower() for n in room.get("readyPlayers", []))
    votes = room.get("votes") or {}
    voted_set = set(n.lower() for n in votes.keys())
    my_confirmed_vote = None
    if me:
        for voter_name, target_name in votes.items():
            if voter_name.lower() == me["name"].lower():
                my_confirmed_vote = target_name
                break

    players_out = []
    for p in room["players"]:
        if not p.get("reconnectCode"):
            p["reconnectCode"] = generate_reconnect_code(room)
        is_disc = bool(p.get("isDisconnected", False))
        p_out = {
            "id": p.get("id", ""),
            "name": p["name"],
            "isHost": bool(p["isHost"]),
            "score": int(p.get("score", 0)),
            "isEliminated": bool(p.get("isEliminated", False)),
            "color": p.get("color", "#94a3b8"),
            "isReady": p["name"].lower() in ready_set,
            "hasVoted": p["name"].lower() in voted_set,
            "isDisconnected": is_disc,
        }
        # Only the room host can view players' 8-digit reconnect passwords
        if is_host and p.get("reconnectCode"):
            p_out["reconnectCode"] = p["reconnectCode"]
        players_out.append(p_out)

    active_players_count = sum(1 for p in room["players"] if not p["isEliminated"])
    confirmed_votes_count = sum(
        1 for p in room["players"] if not p["isEliminated"] and p["name"].lower() in voted_set
    )

    countdown_remaining = None
    if room["phase"] == "countdown" and room.get("countdownEndsAt"):
        countdown_remaining = max(0.0, room["countdownEndsAt"] - time.time())
    start_countdown_remaining = None
    if room["phase"] == "starting" and room.get("startCountdownEndsAt"):
        start_countdown_remaining = max(0.0, room["startCountdownEndsAt"] - time.time())

    show_result_meta = room["phase"] in ("countdown", "result")

    return {
        "code": room["code"],
        "theme": room["theme"],
        "host": room["host"],
        "settings": dict(room["settings"]),
        "players": players_out,
        "phase": room["phase"],
        "roundNumber": room["roundNumber"],
        "voteCycle": room.get("voteCycle", 0),
        "remainingImposters": room["remainingImposters"],
        "readyPlayers": list(room.get("readyPlayers", [])),
        "myConfirmedVote": my_confirmed_vote,
        "confirmedVotesCount": confirmed_votes_count,
        "activePlayersCount": active_players_count,
        "selectedVotePlayer": room.get("selectedVotePlayer") if show_result_meta else None,
        "voteTally": dict(room.get("voteTally") or {}) if show_result_meta else {},
        "wasTie": bool(room.get("wasTie", False)) if show_result_meta else False,
        "countdownRemaining": countdown_remaining,
        "startCountdownRemaining": start_countdown_remaining,
        "lastVoteResult": room.get("lastVoteResult"),
        "mySecret": my_secret,
        "myPlayerId": me.get("id") if me else None,
        "myName": me["name"] if me else None,
        "isHost": is_host,
        "amEliminated": bool(me and me["isEliminated"]),
        "version": room["version"],
    }


def mark_player_left(code: str, actor_id: str = "", actor_name: str = "") -> dict:
    key = code.upper()
    with ROOM_LOCK:
        room = ROOMS.get(key)
        if not room:
            return {"ok": True, "deleted": True}
        me = find_player(room, actor_id, actor_name)
        if not me:
            return {"ok": True}

        other_connected = [
            p for p in room["players"]
            if p["id"] != me["id"] and not p.get("isDisconnected")
        ]
        if not other_connected:
            delete_room_from_ram(key)
            return {"ok": True, "deleted": True}

        # Retain player identity (ID, color, position, score, game state) temporarily
        # for intentional leave, internet disconnect, and app/browser exit alike.
        me["isDisconnected"] = True
        me["disconnectedAt"] = time.time()
        if not me.get("reconnectCode"):
            me["reconnectCode"] = generate_reconnect_code(room)
        if me["isHost"]:
            me["isHost"] = False
            other_connected[0]["isHost"] = True
            room["host"] = other_connected[0]["name"]
        room["version"] += 1
        room["updatedAt"] = time.time()
        return {"ok": True, "disconnected": True}


# ---------------------------------------------------------------------------
# Background Timer & Abandoned Room Cleanup Loop
# ---------------------------------------------------------------------------
async def background_tick_loop():
    last_cleanup = time.time()
    while True:
        await asyncio.sleep(0.2)
        changed_codes: List[str] = []
        expired_codes: List[str] = []

        with ROOM_LOCK:
            for code, room in list(ROOMS.items()):
                if resolve_start_countdown_if_due(room) or resolve_countdown_if_due(room):
                    changed_codes.append(code)
            if time.time() - last_cleanup > 60:
                expired_codes = cleanup_old_rooms()
                last_cleanup = time.time()

        for code in changed_codes:
            await WS_MANAGER.broadcast_room(code)
        for code in expired_codes:
            await WS_MANAGER.close_room(code, reason="Room expired due to inactivity.")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    load_words_from_excel()
    task = asyncio.create_task(background_tick_loop())
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


# ---------------------------------------------------------------------------
# FastAPI App
# ---------------------------------------------------------------------------
app = FastAPI(title="Imposter Game Backend", version="2.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_origin_regex=ALLOW_ORIGIN_REGEX,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type"],
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


# ---------------------------------------------------------------------------
# Static Pages & Health Check
# ---------------------------------------------------------------------------
@app.get("/")
@app.get("/imposter_game.html")
async def serve_game():
    return FileResponse(
        os.path.join(BASE_DIR, "imposter_game.html"),
        headers={"Cache-Control": "no-store, max-age=0"},
    )


@app.get("/mobile_preview.html")
async def serve_preview():
    path = os.path.join(BASE_DIR, "mobile_preview.html")
    if not os.path.exists(path):
        raise HTTPException(status_code=404, detail="Preview page not found.")
    return FileResponse(path, headers={"Cache-Control": "no-store, max-age=0"})


@app.get("/favicon.ico")
async def favicon():
    return Response(status_code=204)


@app.get("/health")
@app.get("/api/health")
async def health():
    entries, by_cat = load_words_from_excel()
    with ROOM_LOCK:
        room_count = len(ROOMS)
    return {
        "ok": True,
        "status": "healthy",
        "storage": "in-memory",
        "uptimeSeconds": round(time.time() - STARTED_AT, 1),
        "activeRooms": room_count,
        "connectedSockets": WS_MANAGER.total_sockets(),
        "reconnectTimeoutSeconds": RECONNECT_TIMEOUT_SECONDS,
        "wordsLoaded": len(entries),
        "categoriesLoaded": len(by_cat) if by_cat else len({w["hint"] for w in DEFAULT_WORD_BANK}),
        "wordBankError": EXCEL_CACHE.get("error"),
    }


# ---------------------------------------------------------------------------
# Word Bank API
# ---------------------------------------------------------------------------
@app.get("/api/words")
async def get_words():
    with ROOM_LOCK:
        entries, by_category = load_words_from_excel()
        if by_category:
            out = []
            for e in entries:
                others = [w for w in by_category[e["category"]] if w.lower() != e["word"].lower()]
                out.append({
                    "word": e["word"],
                    "hint": e["category"],
                    "category": e["category"],
                    "similar": random.choice(others) if others else e["category"],
                })
            return {
                "ok": True,
                "source": os.path.basename(WORDS_XLSX_PATH),
                "total": len(out),
                "categories": sorted(by_category.keys()),
                "words": out,
            }
        return {
            "ok": True,
            "source": "default",
            "total": len(DEFAULT_WORD_BANK),
            "categories": sorted({w["hint"] for w in DEFAULT_WORD_BANK}),
            "words": DEFAULT_WORD_BANK,
            "warning": EXCEL_CACHE.get("error"),
        }


# ---------------------------------------------------------------------------
# Room REST API
# ---------------------------------------------------------------------------
@app.get("/api/rooms/{code}")
async def get_room(code: str, player: str = "", playerId: str = ""):
    norm_code = normalize_room_code(code)
    if not ROOM_CODE_RE.match(norm_code):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid room code format."})

    expired = cleanup_old_rooms()
    for exp_code in expired:
        await WS_MANAGER.close_room(exp_code, reason="Room expired due to inactivity.")

    with ROOM_LOCK:
        room = ROOMS.get(norm_code.upper())
        if not room:
            return JSONResponse(status_code=404, content={"ok": False, "error": "Room not found."})
        if playerId and playerId in room.get("kickedIds", set()):
            return JSONResponse(
                status_code=403,
                content={"ok": False, "kicked": True, "error": "You were removed from the room by the host."},
            )
        return {"ok": True, "room": sanitize_room(room, player, playerId)}


@app.post("/api/rooms/create")
async def create_room(request: Request):
    if not RATE_LIMITER.allow(f"create:{client_ip(request)}", limit=30, window_sec=60):
        return JSONResponse(status_code=429, content={"ok": False, "error": "Too many requests. Please wait a moment."})
    try:
        data = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid JSON body."})

    name = str(data.get("name", "")).strip()
    if not name:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Please enter your name!"})
    if len(name) > 24:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Name must be 24 characters or fewer."})

    try:
        imposters = max(1, min(3, int(data.get("imposters", 1))))
    except (TypeError, ValueError):
        imposters = 1
    clue_mode = "similar" if data.get("clueMode") == "similar" else "hint"
    match_mode = "single_vote" if data.get("matchMode") == "single_vote" else "until_found"

    expired = cleanup_old_rooms()
    for exp_code in expired:
        await WS_MANAGER.close_room(exp_code, reason="Room expired due to inactivity.")

    with ROOM_LOCK:
        code = generate_room_code()
        theme = random.choice(ROOM_THEMES)
        host_id = generate_player_id()
        room = {
            "code": code,
            "theme": theme,
            "host": name,
            "settings": {
                "imposters": imposters,
                "clueMode": clue_mode,
                "matchMode": match_mode,
            },
            "players": [
                {
                    "id": host_id,
                    "name": name,
                    "isHost": True,
                    "score": 0,
                    "isEliminated": False,
                    "isImposter": False,
                    "isDisconnected": False,
                    "disconnectedAt": None,
                    "reconnectCode": None,
                    "color": theme["hex"],
                }
            ],
            "kickedIds": set(),
            "phase": "lobby",
            "roundWord": None,
            "roundNumber": 0,
            "voteCycle": 0,
            "usedWordKeys": set(),
            "lastCategory": None,
            "remainingImposters": 0,
            "readyPlayers": [],
            "votes": {},
            "voteTally": {},
            "wasTie": False,
            "selectedVotePlayer": None,
            "startCountdownEndsAt": None,
            "countdownEndsAt": None,
            "lastVoteResult": None,
            "version": 1,
            "updatedAt": time.time(),
        }
        ROOMS[code.upper()] = room
        return {"ok": True, "room": sanitize_room(room, name, host_id)}


@app.post("/api/rooms/join")
async def join_room(request: Request):
    if not RATE_LIMITER.allow(f"join:{client_ip(request)}", limit=60, window_sec=60):
        return JSONResponse(status_code=429, content={"ok": False, "error": "Too many requests. Please wait a moment."})
    try:
        data = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid JSON body."})

    name = str(data.get("name", "")).strip()
    norm_code = normalize_room_code(data.get("code", ""))
    if not name or not norm_code:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Please enter both your name and room code."})
    if not ROOM_CODE_RE.match(norm_code):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Room code must be 6 lowercase letters/numbers."})
    if len(name) > 24:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Name must be 24 characters or fewer."})

    expired = cleanup_old_rooms()
    for exp_code in expired:
        await WS_MANAGER.close_room(exp_code, reason="Room expired due to inactivity.")

    with ROOM_LOCK:
        room = ROOMS.get(norm_code.upper())
        if not room:
            return JSONResponse(status_code=404, content={"ok": False, "error": f'Room "{norm_code}" not found! Check the code.'})
        if len(room["players"]) >= MAX_PLAYERS_PER_ROOM:
            return JSONResponse(status_code=400, content={"ok": False, "error": f"Room is full (max {MAX_PLAYERS_PER_ROOM} players)."})

        existing = next((p for p in room["players"] if p["name"].lower() == name.lower()), None)
        if existing:
            if existing.get("isDisconnected"):
                return JSONResponse(
                    status_code=409,
                    content={"ok": False, "error": f'"{name}" is disconnected! Use Reconnect with the 8-digit password.'},
                )
            return JSONResponse(status_code=409, content={"ok": False, "error": f'Name "{name}" is already in this room!'})

        color = assign_unique_color(room)
        pid = generate_player_id()
        reconnect_code = generate_reconnect_code(room)
        room["players"].append(
            {
                "id": pid,
                "name": name,
                "isHost": False,
                "score": 0,
                "isEliminated": False,
                "isImposter": False,
                "isDisconnected": False,
                "disconnectedAt": None,
                "reconnectCode": reconnect_code,
                "color": color,
            }
        )
        room["version"] += 1
        room["updatedAt"] = time.time()
        payload = sanitize_room(room, name, pid)

    await WS_MANAGER.broadcast_room(norm_code)
    return {"ok": True, "room": payload}


@app.post("/api/rooms/reconnect")
async def reconnect_room(request: Request):
    if not RATE_LIMITER.allow(f"reconnect:{client_ip(request)}", limit=20, window_sec=60):
        return JSONResponse(status_code=429, content={"ok": False, "error": "Too many attempts. Please wait a minute."})
    try:
        data = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid JSON body."})

    norm_code = normalize_room_code(data.get("code", ""))
    password = "".join(ch for ch in str(data.get("password", "")) if ch.isdigit())
    if not norm_code or len(password) != 8:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Enter the room code and valid 8-digit password."})
    if not ROOM_CODE_RE.match(norm_code):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Room code must be 6 lowercase letters/numbers."})

    expired = cleanup_old_rooms()
    for exp_code in expired:
        await WS_MANAGER.close_room(exp_code, reason="Room expired due to inactivity.")

    with ROOM_LOCK:
        room = ROOMS.get(norm_code.upper())
        if not room:
            return JSONResponse(status_code=404, content={"ok": False, "error": f'Room "{norm_code}" not found! Check the code.'})

        target = next(
            (p for p in room["players"] if p.get("reconnectCode") == password),
            None,
        )
        if not target:
            return JSONResponse(status_code=401, content={"ok": False, "error": "Invalid 8-digit password! Ask the host for the correct code."})

        target["isDisconnected"] = False
        target["disconnectedAt"] = None
        room["version"] += 1
        room["updatedAt"] = time.time()
        payload = sanitize_room(room, target["name"], target["id"])

    await WS_MANAGER.broadcast_room(norm_code)
    return {"ok": True, "room": payload}


@app.post("/api/rooms/{code}/{action}")
async def room_action(code: str, action: str, request: Request):
    norm_code = normalize_room_code(code)
    if not ROOM_CODE_RE.match(norm_code):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid room code format."})

    try:
        data = await request.json()
    except Exception:
        data = {}

    actor = str(data.get("player", "")).strip()
    actor_id = str(data.get("playerId", "")).strip()
    key = norm_code.upper()

    kick_target_id: Optional[str] = None
    should_broadcast = False
    should_close_room = False

    with ROOM_LOCK:
        room = ROOMS.get(key)
        if not room:
            return JSONResponse(status_code=404, content={"ok": False, "error": "Room not found."})

        actor_obj = find_player(room, actor_id, actor)
        actor_name_resolved = actor_obj["name"] if actor_obj else actor

        if action == "start":
            if not actor_obj or not actor_obj["isHost"]:
                return JSONResponse(status_code=403, content={"ok": False, "error": "Only the host can start the game."})
            connected = [p for p in room["players"] if not p.get("isDisconnected")]
            if len(connected) < 2:
                return JSONResponse(status_code=400, content={"ok": False, "error": "Need at least 2 connected players to start!"})

            for p in room["players"]:
                p["isEliminated"] = False
                p["isImposter"] = False

            target_imposters = min(room["settings"]["imposters"], max(1, len(connected) - 1))
            chosen_pool = list(connected)
            random.shuffle(chosen_pool)
            for imp_p in chosen_pool[:target_imposters]:
                imp_p["isImposter"] = True

            room["roundWord"] = pick_random_round_word(room)
            room["roundNumber"] += 1
            room["voteCycle"] = room.get("voteCycle", 0) + 1
            room["remainingImposters"] = target_imposters
            room["readyPlayers"] = []
            room["votes"] = {}
            room["voteTally"] = {}
            room["wasTie"] = False
            room["selectedVotePlayer"] = None
            room["startCountdownEndsAt"] = time.time() + 3.0
            room["countdownEndsAt"] = None
            room["lastVoteResult"] = None
            room["phase"] = "starting"
            room["version"] += 1
            room["updatedAt"] = time.time()
            result = {"ok": True, "room": sanitize_room(room, actor_name_resolved, actor_id)}
            should_broadcast = True

        elif action == "rename_player":
            return JSONResponse(status_code=403, content={"ok": False, "error": "Renaming players is disabled."})

        elif action == "kick_player":
            if not actor_obj or not actor_obj["isHost"]:
                return JSONResponse(status_code=403, content={"ok": False, "error": "Only the host can remove players."})
            target_id = str(data.get("targetId", "")).strip()
            target_name = str(data.get("targetName", "")).strip()
            target = find_player(room, target_id, target_name)
            if not target:
                return JSONResponse(status_code=404, content={"ok": False, "error": "Player not found."})
            if target["id"] == actor_obj["id"]:
                return JSONResponse(status_code=400, content={"ok": False, "error": "You cannot remove yourself."})

            kick_target_id = target["id"]
            room["players"] = [p for p in room["players"] if p["id"] != target["id"]]
            room["readyPlayers"] = [n for n in room["readyPlayers"] if n.lower() != target["name"].lower()]
            votes = room.get("votes") or {}
            room["votes"] = {
                k: v for k, v in votes.items()
                if k.lower() != target["name"].lower() and v.lower() != target["name"].lower()
            }
            room.setdefault("kickedIds", set()).add(target["id"])
            if room["phase"] in ("game", "voting"):
                finalize_votes_if_complete(room)
            room["version"] += 1
            room["updatedAt"] = time.time()
            result = {"ok": True, "room": sanitize_room(room, actor_obj["name"], actor_obj["id"])}
            should_broadcast = True

        elif action == "ready":
            if not actor_obj:
                return JSONResponse(status_code=404, content={"ok": False, "error": "Player not found in room."})
            if not any(n.lower() == actor_obj["name"].lower() for n in room["readyPlayers"]):
                room["readyPlayers"].append(actor_obj["name"])
            if room["phase"] == "game" and len(room["readyPlayers"]) >= len(room["players"]):
                room["phase"] = "voting"
            room["version"] += 1
            room["updatedAt"] = time.time()
            result = {"ok": True, "room": sanitize_room(room, actor_name_resolved, actor_id)}
            should_broadcast = True

        elif action == "open_voting":
            if not actor_obj or not actor_obj["isHost"]:
                return JSONResponse(status_code=403, content={"ok": False, "error": "Only the host can open voting."})
            if room["phase"] == "game":
                room["phase"] = "voting"
                room["votes"] = {}
                room["voteTally"] = {}
                room["wasTie"] = False
                room["version"] += 1
                room["updatedAt"] = time.time()
                should_broadcast = True
            result = {"ok": True, "room": sanitize_room(room, actor_name_resolved, actor_id)}

        elif action == "confirm_vote":
            if room["phase"] not in ("game", "voting"):
                return JSONResponse(status_code=400, content={"ok": False, "error": "Voting is not open right now."})
            voter = actor_obj
            if not voter:
                return JSONResponse(status_code=404, content={"ok": False, "error": "Player not found in room."})
            if voter["isEliminated"]:
                return JSONResponse(status_code=403, content={"ok": False, "error": "Eliminated players cannot vote."})

            votes = room.setdefault("votes", {})
            if any(k.lower() == voter["name"].lower() for k in votes.keys()):
                return JSONResponse(status_code=409, content={"ok": False, "error": "You already confirmed your vote!"})

            target_name = str(data.get("target", "")).strip()
            target = next((p for p in room["players"] if p["name"] == target_name and not p["isEliminated"]), None)
            if not target:
                return JSONResponse(status_code=400, content={"ok": False, "error": "Please select an active player to vote for."})
            if target["name"].lower() == voter["name"].lower():
                return JSONResponse(status_code=400, content={"ok": False, "error": "You cannot vote for yourself."})

            votes[voter["name"]] = target["name"]
            room["version"] += 1
            room["updatedAt"] = time.time()
            finalize_votes_if_complete(room)
            result = {"ok": True, "room": sanitize_room(room, actor_name_resolved, actor_id)}
            should_broadcast = True

        elif action == "post_vote":
            if not actor_obj or not actor_obj["isHost"]:
                return JSONResponse(status_code=403, content={"ok": False, "error": "Only the host can continue."})
            last_res = room.get("lastVoteResult") or {}
            if last_res.get("isFinal"):
                room["phase"] = "leaderboard"
            else:
                room["phase"] = "voting"
                room["voteCycle"] = room.get("voteCycle", 0) + 1
                room["votes"] = {}
                room["voteTally"] = {}
                room["wasTie"] = False
                room["selectedVotePlayer"] = None
            room["version"] += 1
            room["updatedAt"] = time.time()
            result = {"ok": True, "room": sanitize_room(room, actor_name_resolved, actor_id)}
            should_broadcast = True

        elif action == "disband":
            if not actor_obj or not actor_obj["isHost"]:
                return JSONResponse(status_code=403, content={"ok": False, "error": "Only the host can disband the room."})
            delete_room_from_ram(key)
            result = {"ok": True, "deleted": True}
            should_close_room = True

        elif action == "leave":
            result = mark_player_left(norm_code, actor_id, actor)
            if result.get("deleted"):
                should_close_room = True
            else:
                should_broadcast = True

        else:
            return JSONResponse(status_code=404, content={"ok": False, "error": "Unknown room action."})

    if should_close_room:
        await WS_MANAGER.close_room(norm_code, reason="Room was closed.")
        return result
    if kick_target_id:
        await WS_MANAGER.send_kicked(norm_code, kick_target_id)
    if should_broadcast:
        await WS_MANAGER.broadcast_room(norm_code)
    return result


# ---------------------------------------------------------------------------
# Real-Time WebSocket Endpoint (instant multi-phone sync)
# ---------------------------------------------------------------------------
async def _delayed_ws_disconnect(code: str, player_id: str):
    try:
        await asyncio.sleep(WS_DISCONNECT_GRACE_SEC)
    except asyncio.CancelledError:
        return
    key = (code.upper(), player_id)
    DISCONNECT_TASKS.pop(key, None)
    if WS_MANAGER.has_active_socket(code, player_id):
        return
    with ROOM_LOCK:
        room = ROOMS.get(code.upper())
        if not room:
            # Room was already deleted — do nothing and never recreate it
            return
        p = find_player(room, player_id=player_id)
        if not p or p.get("isDisconnected"):
            return
    res = mark_player_left(code, actor_id=player_id)
    if res.get("deleted"):
        await WS_MANAGER.close_room(code, reason="Room was closed.")
    else:
        await WS_MANAGER.broadcast_room(code)


@app.websocket("/ws/rooms/{code}")
async def room_websocket(websocket: WebSocket, code: str, playerId: str = "", player: str = ""):
    norm_code = normalize_room_code(code)
    key = norm_code.upper()

    with ROOM_LOCK:
        if not ROOM_CODE_RE.match(norm_code):
            await websocket.accept()
            await websocket.send_json({"type": "room_closed", "error": "Invalid room code."})
            await websocket.close(code=1000)
            return
        room = ROOMS.get(key)
        if not room:
            await websocket.accept()
            await websocket.send_json({"type": "room_closed", "error": "Room not found."})
            await websocket.close(code=1000)
            return
        if playerId and playerId in room.get("kickedIds", set()):
            await websocket.accept()
            await websocket.send_json({"type": "kicked", "error": "You were removed from the room by the host."})
            await websocket.close(code=1000)
            return
        me = find_player(room, playerId, player)
        if not me:
            await websocket.accept()
            await websocket.send_json({"type": "room_closed", "error": "Player not found in room."})
            await websocket.close(code=1000)
            return
        pid = me["id"]
        initial_state = sanitize_room(room, viewer_id=pid)

    disc_key = (key, pid)
    pending = DISCONNECT_TASKS.pop(disc_key, None)
    if pending:
        pending.cancel()

    await websocket.accept()
    WS_MANAGER.connect(key, pid, websocket)
    try:
        await websocket.send_json({"type": "room_state", "room": initial_state})
        while True:
            msg = await websocket.receive_text()
            if msg == "ping":
                await websocket.send_text("pong")
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        WS_MANAGER.disconnect(key, pid, websocket)
        if not WS_MANAGER.has_active_socket(key, pid):
            # Avoid scheduling a disconnect task if the room was already deleted
            with ROOM_LOCK:
                if key not in ROOMS:
                    return
            old = DISCONNECT_TASKS.pop(disc_key, None)
            if old:
                old.cancel()
            DISCONNECT_TASKS[disc_key] = asyncio.create_task(_delayed_ws_disconnect(norm_code, pid))
