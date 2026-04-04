"""
macOS-native DeviceManager replacement for AutoMonster.
Uses mss for screenshots and pyautogui for input, replacing ADB/scrcpy.
"""
import json
import os
import sys
import time
import threading
from typing import Optional, Tuple

import numpy as np
import cv2

import AutoMonsterErrors
from utils.logger import setup_logger

logger = setup_logger()

# Constants matching scrcpy's interface for compatibility with features/ code
ACTION_DOWN = 0
ACTION_UP = 1
ACTION_MOVE = 2
EVENT_FRAME = "frame"

CONFIG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config")
CONFIG_PATH = os.path.join(CONFIG_DIR, "mac_config.json")


def install_scrcpy_shim():
    """Install a mock scrcpy module so features/ code that imports scrcpy still works."""
    import types
    mock = types.ModuleType("scrcpy")
    mock.ACTION_DOWN = ACTION_DOWN
    mock.ACTION_UP = ACTION_UP
    mock.ACTION_MOVE = ACTION_MOVE
    mock.EVENT_FRAME = EVENT_FRAME
    mock.Client = type("Client", (), {})
    sys.modules["scrcpy"] = mock


def _load_config() -> dict:
    if os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH) as f:
            return json.load(f)
    return {
        "game_region": {"x": 0, "y": 0, "width": 1280, "height": 720},
        "auto_detect_window": True,
    }


def _save_config(config: dict):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(CONFIG_PATH, "w") as f:
        json.dump(config, f, indent=2)


def auto_detect_game_window() -> Optional[dict]:
    """Auto-detect the Monster Legends window on macOS using Quartz."""
    try:
        from Quartz import (
            CGWindowListCopyWindowInfo,
            kCGWindowListOptionOnScreenOnly,
            kCGWindowListExcludeDesktopElements,
            kCGNullWindowID,
        )

        window_list = CGWindowListCopyWindowInfo(
            kCGWindowListOptionOnScreenOnly | kCGWindowListExcludeDesktopElements,
            kCGNullWindowID,
        )

        for window in window_list:
            name = window.get("kCGWindowName", "") or ""
            owner = window.get("kCGWindowOwnerName", "") or ""
            combined = f"{name} {owner}".lower()
            if "monster legends" in combined or "monsterlegends" in combined:
                bounds = window.get("kCGWindowBounds", {})
                region = {
                    "x": int(bounds.get("X", 0)),
                    "y": int(bounds.get("Y", 0)),
                    "width": int(bounds.get("Width", 1280)),
                    "height": int(bounds.get("Height", 720)),
                }
                logger.info(f"Auto-detected Monster Legends window: {region}")
                return region

        logger.warning("Could not find Monster Legends window — is it open?")
        return None
    except ImportError:
        logger.warning("pyobjc not installed; cannot auto-detect game window")
        return None
    except Exception as e:
        logger.warning(f"Window auto-detection failed: {e}")
        return None


class MacControl:
    """Translates scrcpy-style touch/swipe calls to pyautogui."""

    def __init__(self, get_offset):
        self._get_offset = get_offset
        self._touch_state = {}
        import pyautogui
        self._pyautogui = pyautogui
        self._pyautogui.PAUSE = 0
        self._pyautogui.FAILSAFE = True

    def touch(self, x, y, action, touch_id=0):
        ox, oy = self._get_offset()
        abs_x, abs_y = ox + x, oy + y

        if action == ACTION_DOWN:
            self._touch_state[touch_id] = (abs_x, abs_y)
            if touch_id == 0:
                self._pyautogui.mouseDown(abs_x, abs_y)
        elif action == ACTION_MOVE:
            self._touch_state[touch_id] = (abs_x, abs_y)
            if touch_id == 0:
                self._pyautogui.moveTo(abs_x, abs_y)
        elif action == ACTION_UP:
            self._touch_state.pop(touch_id, None)
            if touch_id == 0:
                self._pyautogui.mouseUp(abs_x, abs_y)

    def swipe(self, x1, y1, x2, y2, *args, **kwargs):
        ox, oy = self._get_offset()
        self._pyautogui.moveTo(ox + x1, oy + y1)
        self._pyautogui.mouseDown()
        self._pyautogui.moveTo(ox + x2, oy + y2, duration=0.3)
        self._pyautogui.mouseUp()


class MacDevice:
    """Mock ADB device — translates Android shell commands to macOS equivalents."""

    def shell(self, cmd):
        if "force-stop" in cmd:
            os.system("pkill -f 'Monster Legends' 2>/dev/null")
            return ""
        if "monkey -p" in cmd or "am start" in cmd:
            os.system("open -a 'Monster Legends' 2>/dev/null")
            return ""
        logger.debug(f"Ignoring Android shell command on macOS: {cmd}")
        return ""

    def keyevent(self, key):
        import pyautogui
        if key == "KEYCODE_BACK":
            pyautogui.press("escape")
        else:
            logger.debug(f"Ignoring keyevent on macOS: {key}")


class MacClient:
    """Drop-in replacement for scrcpy.Client with macOS screen capture."""

    def __init__(self, device_manager):
        self._dm = device_manager
        self.control = MacControl(lambda: (self._dm._region["x"], self._dm._region["y"]))
        self.device = MacDevice()
        self._listeners = {}
        self._frame_thread = None
        self._running = False

    @property
    def resolution(self):
        return (self._dm._region["width"], self._dm._region["height"])

    @property
    def last_frame(self):
        return self._dm._capture_frame()

    def start(self, *args, **kwargs):
        self._running = True
        self._frame_thread = threading.Thread(target=self._frame_loop, daemon=True)
        self._frame_thread.start()

    def _frame_loop(self):
        while self._running:
            frame = self._dm._capture_frame()
            if frame is not None and EVENT_FRAME in self._listeners:
                for cb in list(self._listeners[EVENT_FRAME]):
                    try:
                        cb(frame)
                    except Exception:
                        pass
            time.sleep(0.1)  # ~10 FPS to match original scrcpy max_fps=10

    def add_listener(self, event, callback):
        self._listeners.setdefault(event, []).append(callback)

    def remove_listener(self, event, callback=None):
        if callback is None:
            self._listeners.pop(event, None)
        elif event in self._listeners:
            self._listeners[event] = [cb for cb in self._listeners[event] if cb != callback]

    def stop(self):
        self._running = False
        if self._frame_thread:
            self._frame_thread.join(timeout=2)


class MacDeviceManager:
    """macOS-native drop-in replacement for DeviceManager."""

    def __init__(self, serial: Optional[str] = None):
        self.client: Optional[MacClient] = None
        self.device = None
        self.ratio: Optional[Tuple[float, float]] = None
        self.new_width: int = 1280
        self.resized: bool = False
        self.__last_screenshot: Optional[np.ndarray] = None
        self._paused: bool = False
        self.cancel_flag: bool = False
        self._region: dict = {"x": 0, "y": 0, "width": 1280, "height": 720}
        self._sct = None

        self.connect(serial)

    def connect(self, serial: Optional[str] = None):
        import mss
        self._sct = mss.mss()

        config = _load_config()

        region = None
        if config.get("auto_detect_window", True):
            region = auto_detect_game_window()

        if region:
            self._region = region
            config["game_region"] = region
            _save_config(config)
        else:
            self._region = config.get("game_region", self._region)
            logger.info(f"Using configured game region: {self._region}")

        self.client = MacClient(self)
        self.device = self.client.device
        self.client.start()
        self.check_resolution()
        logger.info("macOS device manager connected")

    def _capture_frame(self) -> Optional[np.ndarray]:
        """Capture the game window region and return as BGR numpy array."""
        try:
            monitor = {
                "left": self._region["x"],
                "top": self._region["y"],
                "width": self._region["width"],
                "height": self._region["height"],
            }
            screenshot = self._sct.grab(monitor)
            # mss returns BGRA; convert to BGR for OpenCV compatibility
            frame = np.array(screenshot)
            frame = cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)

            # On Retina displays, mss captures at physical pixel resolution.
            # Resize to logical resolution so templates match and coordinates
            # align with pyautogui (which uses logical points).
            expected_w = self._region["width"]
            expected_h = self._region["height"]
            if frame.shape[1] != expected_w or frame.shape[0] != expected_h:
                frame = cv2.resize(frame, (expected_w, expected_h))

            return frame
        except Exception as e:
            logger.error(f"Screenshot capture failed: {e}")
            return None

    def check_resolution(self):
        w = self._region["width"]
        h = self._region["height"]
        self.new_width = w
        self.resized = False

        if w != 1280 or h != 720:
            self.resized = True
            self.new_width = int(720 * w / h)
            self.ratio = (w / self.new_width, h / 720)
            logger.info(
                f"Game window is {w}x{h}, resizing to {self.new_width}x720 — "
                f"recommended resolution is 1280x720"
            )

    # ── Core interface (same as DeviceManager) ──────────────────────────

    def pause(self, seconds: float):
        start = time.time()
        while time.time() - start < seconds:
            if self.cancel_flag:
                self.cancel_flag = False
                logger.info("Cancelled current operation in pause")
                raise AutoMonsterErrors.ExecutionFlag
            time.sleep(min(0.1, seconds - (time.time() - start)))

    def scale_x(self, x: int) -> int:
        return int(x * self.ratio[0]) if self.resized else x

    def scale_y(self, y: int) -> int:
        return int(y * self.ratio[1]) if self.resized else y

    def take_screenshot(self) -> np.ndarray:
        if self.cancel_flag:
            self.cancel_flag = False
            logger.info("Cancelled current operation in take_screenshot")
            raise AutoMonsterErrors.ExecutionFlag

        while self._paused:
            self.pause(5)
            if self.cancel_flag:
                self.cancel_flag = False
                logger.info("Cancelled current operation")
                raise AutoMonsterErrors.ExecutionFlag

        self.__last_screenshot = self._capture_frame()
        if self.resized and self.__last_screenshot is not None:
            image = self.__last_screenshot
            new_size = (self.new_width, 720)
            if image.shape[0] > image.shape[1]:
                new_size = (720, self.new_width)
            self.__last_screenshot = cv2.resize(image, new_size)
        return self.__last_screenshot

    def get_last_screenshot(self) -> Optional[np.ndarray]:
        return self.__last_screenshot

    def freeze(self):
        self._paused = True

    def unfreeze(self):
        self._paused = False

    # ── ADB-specific methods — no-ops on macOS ──────────────────────────

    def get_battery_level(self) -> str:
        return "N/A"

    def lock_device(self):
        logger.debug("lock_device: no-op on macOS")

    def get_orientation(self) -> str:
        return "landscape"

    def lower_brightness(self):
        logger.debug("lower_brightness: no-op on macOS")

    def set_auto_brightness(self):
        logger.debug("set_auto_brightness: no-op on macOS")

    def get_brightness_info(self):
        return "N/A", "N/A"

    def enable_show_taps(self):
        logger.debug("enable_show_taps: no-op on macOS")

    def disable_show_taps(self):
        logger.debug("disable_show_taps: no-op on macOS")

    def ensure_screen_on_and_unlocked(self):
        pass
