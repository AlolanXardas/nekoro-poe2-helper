"""Discord status ("Playing Path of Exile 2") from the game's own log file (logs\\Client.txt).

Only reads that log and talks to the local Discord app through its named pipe; nothing touches the game.
Discord shows class or ascendancy, level and location; the character and account names only when the user turns
them on. Uses the Discord application "Path of Exile 2" made for this program (it holds the class pictures).
With "Use Steam for exact info" on (off by default), what Steam shows friends (steam.py) names the character
really played; the log is used whenever Steam gives nothing.
"""
import ctypes
import json
import logging
import os
import re
import struct
import threading
import time
import uuid

from .net import request_json
from .steam import SteamStatus

log = logging.getLogger("nekoro")
user32 = ctypes.windll.user32

GAME_LOG = os.path.join("logs", "Client.txt")  # inside the game folder
STANDALONE_FOLDERS = [  # the game's own launcher (not Steam)
    r"C:\Program Files (x86)\Grinding Gear Games\Path of Exile 2",
    r"C:\Program Files\Grinding Gear Games\Path of Exile 2",
]


def steam_libraries():
    """Steam library folders: Steam's own folder (from the registry) and every library in libraryfolders.vdf."""
    folders = []
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            folders.append(os.path.normpath(winreg.QueryValueEx(key, "SteamPath")[0]))
    except OSError:
        pass
    folders.append(r"C:\Program Files (x86)\Steam")
    for steam in list(folders):
        try:
            with open(os.path.join(steam, "steamapps", "libraryfolders.vdf"), encoding="utf-8") as f:
                for path in re.findall(r'"path"\s+"([^"]+)"', f.read()):
                    folders.append(os.path.normpath(path.replace("\\\\", "\\")))
        except OSError:
            pass
    unique = {}
    for folder in folders:  # the registry gives the path in lower case: drop such repeats
        unique.setdefault(os.path.normcase(folder), folder)
    return list(unique.values())


def find_game_log():
    """The game's logs\\Client.txt: Steam libraries first, then the standalone install."""
    candidates = [os.path.join(lib, "steamapps", "common", "Path of Exile 2") for lib in steam_libraries()]
    for folder in candidates + STANDALONE_FOLDERS:
        path = os.path.join(folder, GAME_LOG)
        if os.path.exists(path):
            return path
    return None


# Only system lines: "[INFO Client 123] : Name (Class) is now level 93". Chat lines have no "] : ".
LEVEL_RE = re.compile(r"\] : (\S+) \(([^)]+)\) is now level (\d+)")
SLAIN_RE = re.compile(r"\] : (\S+) has been slain\.")
# Written only about other players entering or leaving your instance, never about yourself.
OTHER_RE = re.compile(r"\] : (\S+) has (?:joined|left) the area\.")
SCENE_RE = re.compile(r"\[SCENE\] Set Source \[([^\]]+)\]")
GENERATE_RE = re.compile(r'Generating level (\d+) area "([^"]+)"')
ACT_RE = re.compile(r"^G(\d+)_")
TAIL_BYTES = 30_000_000  # read at start; older level-ups come from cache\characters.json
ASSETS_URL = "https://discord.com/api/v10/oauth2/applications/{}/assets"  # public list of the app's pictures
ASSETS_S = 600
# Link buttons under the status: Discord shows them to others, not to yourself; at most 2, text up to 32 characters.
DEFAULT_BUTTONS = [
    ("Nekoro PoE2 Helper", "https://github.com/AlolanXardas/nekoro-poe2-helper"),
    ("Discord", "https://discord.gg/QxRtHCJ57R"),
]


def buttons(config):
    """The link buttons from the settings; a button without text or with a non-web link is left out."""
    if not config.get("discord_buttons", True):
        return []
    out = []
    for i in (1, 2):
        label = str(config.get(f"discord_button{i}_text") or "").strip()[:32]
        url = str(config.get(f"discord_button{i}_link") or "").strip()[:512]
        if label and url.startswith(("https://", "http://")):
            out.append({"label": label, "url": url})
    return out


def picture_name(cls):
    """Discord picture name for a class or ascendancy: "Disciple of Varashta" -> "disciple_of_varashta"."""
    return re.sub(r"[^a-z0-9]+", "_", cls.lower()).strip("_")


class GameLog:
    """Follows Client.txt: known characters (class, level), the last active one, the current area."""

    def __init__(self, path, cache_path):
        self.path, self.cache_path = path, cache_path
        self.pos = 0
        self.characters = {}  # name -> {"class": str, "level": int, "seen": time}, own characters only
        self.others = set()  # names that joined or left the area: other players (party members)
        self.last = None  # own character that last levelled up or died
        self.area = None
        self.area_level = None
        self.area_code = ""
        self._next = (None, "")
        try:
            with open(cache_path, encoding="utf-8") as f:
                saved = json.load(f)
            self.characters, self.last = saved.get("characters", {}), saved.get("last")
            self.others = set(saved.get("others", []))
        except (OSError, ValueError):
            pass
        self._forget_others()

    def _forget_others(self):
        for name in self.others:
            self.characters.pop(name, None)
        if self.last in self.others:
            self.last = None

    def read_initial(self):
        self.pos = max(0, os.path.getsize(self.path) - TAIL_BYTES)
        self.read_new()

    def read_new(self):
        size = os.path.getsize(self.path)
        if size < self.pos:  # the log was cleared
            self.pos = 0
        if size == self.pos:
            return False
        with open(self.path, "rb") as f:
            f.seek(self.pos)
            data = f.read(size - self.pos)
        end = data.rfind(b"\n")
        if end < 0:
            return False
        self.pos += end + 1
        known = (json.dumps(self.characters, sort_keys=True), len(self.others), self.last)
        for line in data[: end + 1].decode("utf-8", "replace").splitlines():
            self._line(line)
        self._forget_others()  # a party member's level-up may come before their first "joined the area"
        if (json.dumps(self.characters, sort_keys=True), len(self.others), self.last) != known:
            self._save()
        return True

    def _save(self):
        try:
            with open(self.cache_path, "w", encoding="utf-8") as f:
                json.dump({"characters": self.characters, "last": self.last, "others": sorted(self.others)}, f)
        except OSError:
            pass

    def _line(self, line):
        m = OTHER_RE.search(line)
        if m:
            self.others.add(m.group(1))
            return
        m = LEVEL_RE.search(line)
        if m:
            name, cls, level = m.group(1), m.group(2), int(m.group(3))
            if name in self.others:
                return
            try:  # lines start with "2026/11/26 08:36:51"
                seen = time.mktime(time.strptime(line[:19], "%Y/%m/%d %H:%M:%S"))
            except ValueError:
                seen = time.time()
            self.characters[name] = {"class": cls, "level": level, "seen": seen}
            self.last = name
            return
        m = SLAIN_RE.search(line)
        if m and m.group(1) in self.characters:
            self.last = m.group(1)
            return
        m = GENERATE_RE.search(line)
        if m:
            self._next = (int(m.group(1)), m.group(2))
            return
        m = SCENE_RE.search(line)
        if m and m.group(1) not in ("(null)", "(unknown)"):
            self.area = m.group(1)
            self.area_level, self.area_code = self._next

    def in_town(self):
        code = self.area_code.lower()
        return not code or code.startswith("hideout") or "town" in code

    def own(self):
        """Own characters only (other players left out)."""
        return {n: i for n, i in self.characters.items() if n not in self.others}

    def current(self):
        """The character that last levelled up or died: the log never says which one is logged in."""
        chars = self.own()
        if self.last in chars:
            return self.last
        return max(chars, key=lambda n: chars[n].get("seen", 0)) if chars else None

    def activity(self, show_area):
        """(details, state, class, character name) for Discord: "Level 42 Blood Mage" (what matters most first:
        Discord's small card shows only about 30 characters of a line)."""
        chars = self.own()
        name = self.current()
        details, cls = "In game", None
        if name:
            info = chars[name]
            cls = info["class"]
            details = f"Level {info['level']} {cls}"
        return details, self._state() if show_area else None, cls, name

    def _state(self):
        if not self.area:
            return None
        code = self.area_code
        act = ACT_RE.match(code)
        if code.lower().startswith("hideout"):
            return "In the hideout"
        if act:
            return f"Act {act.group(1)} · {self.area}"
        if not self.in_town() and self.area_level and self.area_level >= 65:
            return f"{self.area} · area level {self.area_level}"
        return self.area

    def steam_activity(self, info, show_area):
        """(details, state, class, character name) from what Steam shows (steam.parse): "Level 93 Disciple of
        Varashta" (the league goes on the picture's hover text, see steam_hover). The log adds the act or area level when its last area
        is the same one, and the name when exactly one own character has that class and level."""
        cls, level = info["class"], info["level"]
        details = steam_details(info)
        names = [n for n, i in self.own().items() if i.get("class") == cls and i.get("level") == level]
        state = None
        if show_area:
            area = info.get("area")
            state = self._state() if not area or area == self.area else area
        return details, state, cls, names[0] if len(names) == 1 else None


def steam_details(info):
    return f"Level {info['level']} {info['class']}"


def steam_hover(info):
    return f"{info['league']}: Level {info['level']} {info['class']}"  # as Steam writes it


def add_names(state, config, character):
    """The account name (typed in by the user) and the character name go after the area (they matter less than
    level, class and area, so a cut-off line loses them first), each only when turned on, in the order chosen in
    Settings (discord_name_order: "account" first by default, or "character")."""
    account = str(config.get("discord_account") or "").strip()
    if account == "AccountName#Tag" or not config.get("discord_show_account"):
        account = ""  # typed in by the user so friends can add them (the log does not have it)
    character = character if config.get("discord_show_name") else None
    names = [account, character]
    if config.get("discord_name_order") == "character":
        names.reverse()
    return " · ".join(part for part in [state, *names] if part) or None


class DiscordIpc:
    def __init__(self, client_id):
        self.client_id = client_id
        self.pipe = None

    def connect(self):
        """True when connected; otherwise self.error says why."""
        self.error = None
        for i in range(10):
            try:
                self.pipe = open(rf"\\?\pipe\discord-ipc-{i}", "r+b", buffering=0)
                break
            except OSError:
                continue
        if not self.pipe:
            self.error = "Discord is not running"
            return False
        self._send(0, {"v": 1, "client_id": self.client_id})
        reply = self._recv()
        if reply.get("evt") != "READY":
            log.warning("Discord handshake failed: %s", reply)
            self.error = "Discord did not accept the status, trying again"  # the reason is in the log
            self.close()
            return False
        log.info("Discord connected")
        return True

    def _send(self, op, payload):
        body = json.dumps(payload).encode("utf-8")
        self.pipe.write(struct.pack("<II", op, len(body)) + body)

    def _recv(self):
        header = self.pipe.read(8)
        if len(header) < 8:
            raise OSError("Discord closed the connection")
        _, length = struct.unpack("<II", header)
        return json.loads(self.pipe.read(length).decode("utf-8"))

    def set_activity(self, activity):
        self._send(1, {"cmd": "SET_ACTIVITY", "args": {"pid": os.getpid(), "activity": activity},
                       "nonce": str(uuid.uuid4())})
        reply = self._recv()
        if reply.get("evt") == "ERROR":
            log.warning("Discord rejected the activity: %s", reply.get("data"))
            return False
        return True

    def close(self):
        if self.pipe:
            try:
                self.pipe.close()
            except OSError:
                pass
        self.pipe = None


def game_running():
    return bool(user32.FindWindowW("POEWindowClass", None) or user32.FindWindowW(None, "Path of Exile 2"))


class Presence:
    """Background thread: while enabled and the game runs, keeps the Discord status up to date.
    Reads its settings from the shared config dict on every round, so the settings view applies at once."""

    def __init__(self, config, cache_dir):
        self.config = config
        self.cache_path = os.path.join(cache_dir, "characters.json")
        self.status = "off"
        self.game_log = None
        self.log_lock = threading.Lock()  # the settings view and the status thread both read the game log
        self.pictures = None  # names of the pictures in the Discord application (None = not loaded)
        self._pictures_for = (None, 0.0)  # (application id, time loaded)
        self.steam = SteamStatus()  # used only when the user turned on discord_use_steam
        self.wake = threading.Event()
        self.stopped = False
        threading.Thread(target=self._run, daemon=True, name="presence").start()

    def _game_log(self):
        """The game log, read in full once and then only its new lines (call with log_lock held)."""
        if self.game_log is None:
            path = self._log_path()
            if not path:
                return None
            game_log = GameLog(path, self.cache_path)
            game_log.read_initial()
            self.game_log = game_log
        else:
            self.game_log.read_new()
        return self.game_log

    def characters(self):
        """Own characters from the game log, {name: {"class", "level", "seen"}}, and the current one."""
        with self.log_lock:
            try:
                game_log = self._game_log()
            except OSError:
                return {}, None
            if game_log is None:
                return {}, None
            return game_log.own(), game_log.current()

    def load_pictures(self, client_id, force=False):
        """The application's picture names from Discord (public list, no login); kept for 10 minutes."""
        app_id, loaded = self._pictures_for
        if not force and app_id == client_id and time.time() - loaded < ASSETS_S:
            return self.pictures
        try:
            data = request_json(ASSETS_URL.format(client_id))
            self.pictures = {a["name"] for a in data if a.get("name")}
            log.info("Discord pictures: %s", sorted(self.pictures) or "none")
        except Exception as err:
            log.info("Discord pictures not loaded: %s", err)
            if app_id != client_id:
                self.pictures = None
        self._pictures_for = (client_id, time.time())
        return self.pictures

    def poke(self):
        """Settings changed: apply them now instead of within 3 s."""
        self.wake.set()

    def stop(self):
        self.stopped = True
        self.wake.set()

    def _assets(self, client_id, details, cls):
        """Big picture: the class or ascendancy if the app has one by that name, else the logo; small: the logo.
        Only names the app really has are used, so a missing picture never shows as a broken image."""
        pictures = self.load_pictures(client_id) or set()
        logo = (self.config.get("discord_large_image") or "").strip()
        logo = logo if logo in pictures else None
        own = picture_name(cls) if cls else None
        out = []
        if own in pictures:
            out += [("large_image", own), ("large_text", details[:128])]
            if logo:
                out += [("small_image", logo), ("small_text", "Path of Exile 2")]
        elif logo:
            out += [("large_image", logo), ("large_text", "Path of Exile 2")]
        return tuple(out)

    def _log_path(self):
        setting = self.config.get("client_log") or "auto"
        if setting != "auto":
            return setting if os.path.exists(setting) else None
        return find_game_log()

    def _run(self):
        ipc, shown, started = None, None, None
        while not self.stopped:
            self.wake.wait(3)
            self.wake.clear()
            if self.stopped:
                break
            try:
                client_id = str(self.config.get("discord_client_id") or "").strip()
                enabled = self.config.get("discord_enabled") and client_id
                running = game_running()
                if not enabled or not running:
                    if ipc and shown is not None:
                        ipc.set_activity(None)
                        log.info("Discord status cleared")
                    if ipc and (not enabled or ipc.client_id != client_id):
                        ipc.close()
                        ipc = None
                    shown = None
                    if not running:
                        started = None
                        self.steam.reset()  # the next game start reads Steam at once
                    self.status = ("off" if not enabled else "waiting for the game")
                    continue
                show_area = self.config.get("discord_show_area", True)
                info = None
                if self.config.get("discord_use_steam"):
                    info = self.steam.info()
                else:
                    self.steam.reset()
                with self.log_lock:
                    game_log = self._game_log()
                    if game_log is None and info is None:
                        self.status = "Path of Exile 2 was not found on this computer"
                        continue
                    if info and game_log is None:
                        details, cls, name = steam_details(info), info["class"], None
                        state = info["area"] if show_area else None
                    elif info:
                        details, state, cls, name = game_log.steam_activity(info, show_area)
                    else:
                        details, state, cls, name = game_log.activity(show_area)
                started = started or int(time.time())
                if ipc and ipc.client_id != client_id:
                    ipc.close()
                    ipc = None
                if ipc is None or ipc.pipe is None:
                    ipc = DiscordIpc(client_id)
                    if not ipc.connect():
                        self.status = ipc.error
                        ipc = None
                        continue
                    shown = None
                state = add_names(state, self.config, name)
                assets = self._assets(client_id, steam_hover(info) if info else details, cls)
                links = buttons(self.config)
                if (details, state, assets, str(links)) != shown:
                    activity = {"details": details[:128], "timestamps": {"start": started}}
                    if links:
                        activity["buttons"] = links
                    if state:
                        activity["state"] = state[:128]
                    if assets:
                        activity["assets"] = dict(assets)
                    ipc.set_activity(activity)
                    shown = (details, state, assets, str(links))
                    log.info("Discord status: %s | %s | pictures %s", details, state, dict(assets))
                self.status = f"showing: {details}" + (f" | {state}" if state else "")
                if info:
                    self.status += " (from Steam)"
                elif self.config.get("discord_use_steam") and self.steam.note:
                    self.status += f"\n{self.steam.note}; shown from the game's log instead."
            except Exception:
                log.exception("Discord status failed")
                self.status = "something went wrong, trying again"
                if ipc:
                    ipc.close()
                ipc = None
        if ipc:
            try:
                ipc.set_activity(None)
            except Exception:
                pass
            ipc.close()
