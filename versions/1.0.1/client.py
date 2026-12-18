# -*- coding: utf-8 -*-
"""高达G世纪 自动刷关助手（图形界面版）"""

import base64
from pathlib import Path
import ctypes
import glob
import json
import os
import queue
import random
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk, messagebox

import cv2
import numpy as np

APP_NAME = "G世纪刷关助手"
IS_WIN = sys.platform == "win32"

# ---------------- 路径 ----------------
if getattr(sys, "frozen", False):
    BUNDLE_DIR = sys._MEIPASS                      # 打包进 exe 的资源
    APP_DIR = os.path.dirname(sys.executable)      # exe 所在文件夹
else:
    BUNDLE_DIR = APP_DIR = os.path.dirname(os.path.abspath(__file__))
    # 用启动器 exe 打开时，设置/截图/模板放在 exe 旁边
    if os.environ.get("GGBOT_HOME"):
        APP_DIR = os.environ["GGBOT_HOME"]

TEMPLATE_DIR = os.path.join(APP_DIR, "templates")
SHOT_DIR = os.path.join(APP_DIR, "截图")
CONFIG_PATH = os.path.join(APP_DIR, "config.json")
BUNDLED_ADB = os.path.join(BUNDLE_DIR, "adb", "adb.exe") if IS_WIN else "adb"
ADB_PATH = BUNDLED_ADB      # 扫描时如果找到模拟器自带的 adb，会换成它（版本一致，不会互相抢）

# 战斗界面右上角：以「☰」菜单键为参照，AUTO / 加速按钮的位置（1920 宽画面下）
MENU_ANCHOR = (1860, 52)
TOGGLES = {"AUTO": (1510, 52), "加速": (1710, 52)}
HUD_CHECK_EVERY = 6      # 战斗中每隔几秒看一眼 AUTO / 加速有没有被关掉
TOGGLE_BOX = (140, 50)
TOGGLE_ON_RATIO = 0.3   # 按钮区域里亮色(蓝色)像素占比超过这个就算已开启

# 选关界面（以「出击准备」按钮中心为参照，1920 宽画面下）
PREP_ANCHOR = (1675, 892)
# NEXT 标记下面依次是：（HARD / SPECIAL 字样）→ 关卡数字 → 一排三颗星 → 台座。
# HARD 字样会把 NEXT 顶高，所以不用固定距离，而是先在 NEXT 下方找那排星星，再从星星往上找数字、往下找台座
NEXT_TO_STARS_DY = 169           # 普通关：NEXT → 星星（找不到星星时才用）
NEXT_TO_STARS_DY_HARD = 237      # HARD 关：NEXT → 星星（找不到星星、但 NEXT 下面有红色 HARD 字样时用）
STARS_TO_NODE_DY = 95            # 星星 → 台座
STARS_TO_DIGIT_DY = 48           # 星星 → 关卡数字（往上）
STARS_SCORE = 0.55
STAGE_LIST_CENTER = (500, 520)   # 左侧关卡列表中间（用来左右滑动）

BASE_W = 1920          # 模板截取时的游戏画面宽度
WORK_W = 1280          # 识图时把画面缩到这个宽度，加快速度

# 名字, 文件, 动作。顺序无所谓：同时匹配到多个时 stop 优先，其次取最像的
# 注意：选关界面的「次数上限」只是跳过次数用完，有体力照样能出击，所以不作为停止条件
BUTTONS = [
    ("再次出击", "sortie_again.png", "click"),      # 只在「反复刷」模式用
    ("选择关卡", "to_stage_select.png", "click"),   # 只在「推关」模式用
    ("故事", "to_story.png", "click"),              # 有的关打完奖励页只有「故事」按钮
    ("继续", "continue.png", "click"),
    ("出击", "sortie.png", "click"),
    ("出击准备", "sortie_prep.png", "click"),
    ("出击准备", "sortie_prep_limit.png", "click"),   # 活动 HARD 关：按钮里多一行「剩余 3/3」
    ("TAP TO NEXT", "tap_next.png", "click"),        # 关卡开场
    ("获得·TAP TO NEXT", "get_tap_next.png", "click"),  # 胜利后获得人物 / 机体
    ("空位确认·出击", "dialog_sortie.png", "click"),  # 弹窗「编制内有空位，确定要直接出击吗？」
    ("下载确认", "dialog_download.png", "click"),     # 弹窗「即将下载开始关卡所需的数据」
    ("剧情SKIP", "story_skip.png", "click"),        # 剧情：菜单展开后的 SKIP
    ("剧情MENU", "story_menu.png", "click"),        # 剧情：右上角 MENU▼，点开才有 SKIP
]

# 「Boss 略过」模式用的按钮
BOSS_BUTTONS = [
    ("Boss略过", "boss_skip.png", "click"),           # Boss 列表每张卡片上的「略过」
    ("略过·最大", "skip_max.png", "click"),           # 略过弹窗里的「>>」（次数拉满）
    ("略过·最大", "skip_max_on.png", "click"),        # 同一个「>>」：次数没满时是亮蓝色的
    ("略过·执行", "skip_exec.png", "click"),
    ("略过·取消", "skip_cancel.png", "click"),
    ("略过结果OK", "skip_ok.png", "click"),           # SKIP RESULT 页的「OK」
    ("稀有Boss", "boss_rare.png", "mark"),            # 「稀有Boss出现中」标签（只用来定位，不点）
    ("WARNING·TAP TO NEXT", "warning_tap_next.png", "click"),
    ("TAP TO NEXT", "tap_next.png", "click"),
    ("获得·TAP TO NEXT", "get_tap_next.png", "click"),
    ("剧情SKIP", "story_skip.png", "click"),
    ("剧情MENU", "story_menu.png", "click"),
]

# 「奖章补给」模式用的按钮
MEDAL_BUTTONS = [
    ("重置完成", "medal_reset_done.png", "mark"),
    ("重置确认", "medal_reset_ok.png", "mark"),
    ("交换1次", "medal_x1.png", "click"),
    ("交换100次", "medal_x100.png", "click"),
    ("再次交换", "medal_again.png", "click"),
    ("交换结果·关闭", "medal_close.png", "click"),
    ("获得状况窗口", "medal_status.png", "mark"),      # 「目前获得状况」窗口标题（奖池抽空时出现）
    ("TAP TO NEXT", "tap_next.png", "click"),
    ("获得·TAP TO NEXT", "get_tap_next.png", "click"),
]
# 「目前获得状况」窗口里各控件相对标题中心的位置（1920 宽画面下）
STATUS_TITLE = (960, 94)
STATUS_CHECKBOX = (522, 822)
STATUS_RESET = (1240, 822)
STATUS_RESET_BOX = (370, 55)
STATUS_CLOSE = (958, 996)
MEDAL_HOLD_REL = (-1165, -595, 5, 55)   # 结果页「持有 4380 > 3880」数字区，相对「再次交换」按钮中心
MEDAL_GRID_REL = (-1585, 185, -786, -156)  # 结果页道具格子区，相对「再次交换」按钮中心
MEDAL_WAIT = {100: 15, 1: 8}            # 点了交换后最多等几秒（100 抽要播放 100 个道具，比较久）
RESET_ENABLED_V = 90      # 「重置报酬」按钮不能点时平均亮度约 46，亮起来后超过这个值

# 同时认出多个按钮时，数字大的优先（再比相似度）。
# 剧情菜单展开时 MENU 和 SKIP 都在，要点 SKIP，不能再点 MENU（会把菜单收起来）
PRIORITY = {"剧情SKIP": 2, "空位确认·出击": 2, "下载确认": 2}   # 弹窗盖在最上面，优先点

# 剧情的 MENU / SKIP 和战斗界面的加速键挨得很近：点之前再确认一次按钮还在，且只点按钮正中间
CAREFUL = {"剧情MENU", "剧情SKIP"}

# play_mode：repeat 反复刷 / push 按顺序推关 / boss Boss 略过 / medal 奖章补给
# medal_mode：all 抽完奖章 / count 自选次数（medal_count）
DEFAULTS = {
    "mode": "adb", "device": "", "window": "", "max_runs": 0,
    "play_mode": "repeat", "threshold": 0.88, "medal_mode": "all", "medal_count": 100, "idle_minutes": 15, "auto_on": True, "speed_on": True,
}

ADB_PORTS = [16384, 16416, 16448, 7555, 5555, 5557, 5559, 62001, 21503]

if IS_WIN:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

NO_WINDOW = 0x08000000 if IS_WIN else 0


def run_cmd(args, timeout=15, binary=False):
    r = subprocess.run(args, capture_output=True, timeout=timeout,
                       creationflags=NO_WINDOW)
    return r.stdout if binary else r.stdout.decode("utf-8", "ignore") + r.stderr.decode("utf-8", "ignore")


def _powershell(cmd, timeout=20):
    return run_cmd(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", cmd],
                   timeout=timeout)


def _ps_quote(text):
    return "'" + text.replace("'", "''") + "'"


# 模拟器的主程序名（小写）。找到正在运行的，就去它的安装目录里找自带的 adb
EMULATOR_EXES = {
    "dnplayer.exe", "ldplayer.exe", "ld9boxheadless.exe", "ldvboxheadless.exe",          # 雷电
    "mumuplayer.exe", "mumunxdevice.exe", "mumuvmmheadless.exe", "mumunxmain.exe",       # MuMu
    "nemuplayer.exe", "nemuheadless.exe",
    "nox.exe", "noxvmhandle.exe", "memu.exe", "hd-player.exe",
}
EMULATOR_ADB_NAMES = ("adb.exe", "nox_adb.exe", "hd-adb.exe")


def find_emulator_adb():
    """找正在运行的模拟器自带的 adb.exe。返回路径，找不到返回 None"""
    if not IS_WIN:
        return None
    out = _powershell("Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath } | "
                      "ForEach-Object { $_.ExecutablePath }")
    own = os.path.normcase(os.path.dirname(BUNDLED_ADB))
    for exe in sorted({l.strip() for l in out.splitlines() if l.strip()}):
        if os.path.basename(exe).lower() not in EMULATOR_EXES:
            continue
        # 从模拟器程序所在目录开始，最多往上 3 层找（MuMu NX 的 adb 在上三层的 nx_main 里）；
        # 碰到 Program Files 或盘符根目录就停，免得翻到别的软件带的 adb
        bases, d = [], os.path.dirname(exe)
        for _ in range(4):
            if not d or os.path.dirname(d) == d or os.path.basename(d).lower() in (
                    "program files", "program files (x86)", "programdata", "users"):
                break
            bases.append(d)
            d = os.path.dirname(d)
        for base in bases:
            for root, dirs, files in os.walk(base):
                if root[len(base):].count(os.sep) >= 3:       # 只往下找 3 层
                    dirs[:] = []
                for f in files:
                    if f.lower() in EMULATOR_ADB_NAMES:
                        path = os.path.join(root, f)
                        if os.path.normcase(os.path.dirname(path)) != own:
                            return path
    return None


_ADB_CHOSEN = False


def choose_adb(log=lambda m: None):
    """决定用哪个 adb：优先正在运行的模拟器自带的那个，找不到用程序自带的。只做一次"""
    global ADB_PATH, _ADB_CHOSEN
    if _ADB_CHOSEN:
        return ADB_PATH
    try:
        emu = find_emulator_adb()
    except Exception:
        emu = None
    ADB_PATH = emu or BUNDLED_ADB
    _ADB_CHOSEN = True
    try:
        ver = run_cmd([ADB_PATH, "version"], timeout=10).splitlines()
    except Exception:
        ver = []
    log(("使用模拟器自带的 adb：" if emu else "没找到模拟器自带的 adb，使用程序自带的：") + ADB_PATH
        + (f"（{ver[0].strip()}）" if ver else ""))
    return ADB_PATH


def shutdown_adb():
    """关闭程序时：如果用的是程序自带的 adb，把它的后台服务关掉；
    再强制结束本程序文件夹里残留的 adb.exe，否则文件夹会被占着删不掉。
    （模拟器自带的 adb 不去动它）"""
    if not IS_WIN:
        return
    if os.path.normcase(ADB_PATH) == os.path.normcase(BUNDLED_ADB) and os.path.exists(BUNDLED_ADB):
        try:
            run_cmd([BUNDLED_ADB, "kill-server"], timeout=5)
        except Exception:
            pass
    try:   # 以前用 wmic，新版 Windows 11 已经删了这个命令，改用 PowerShell
        own = os.path.dirname(BUNDLED_ADB)
        _powershell("Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'adb.exe' -and $_.ExecutablePath -and "
                    f"$_.ExecutablePath.StartsWith({_ps_quote(own)}, [StringComparison]::OrdinalIgnoreCase) }} | "
                    "ForEach-Object { Stop-Process -Id $_.ProcessId -Force }", timeout=20)
    except Exception:
        pass


def ensure_templates():
    """第一次运行时把内置模板复制到 exe 旁边，方便用户自己替换/添加"""
    src = os.path.join(BUNDLE_DIR, "templates")
    os.makedirs(TEMPLATE_DIR, exist_ok=True)
    for f in glob.glob(os.path.join(src, "*.png")):
        dst = os.path.join(TEMPLATE_DIR, os.path.basename(f))
        if not os.path.exists(dst):
            shutil.copy(f, dst)
    for sub, tip in (("extra", "放进这里的按钮截图(png)，识别到就会点击。比如升级弹窗的「确定」。"),
                     ("stop", "放进这里的截图(png)，识别到就停止。比如「体力不足」弹窗上的文字。")):
        d = os.path.join(TEMPLATE_DIR, sub)
        os.makedirs(d, exist_ok=True)
        readme = os.path.join(d, "说明.txt")
        try:
            if not os.path.exists(readme):
                with open(readme, "w", encoding="utf-8") as fp:
                    fp.write(tip + "\n截图请用游戏 1920x1080 画面裁剪，存成 png。\n")
        except OSError:
            pass


def imread_any(path, flags=cv2.IMREAD_COLOR):
    data = np.fromfile(path, np.uint8)
    return cv2.imdecode(data, flags) if data.size else None


def imwrite_any(path, img):
    ok, buf = cv2.imencode(".png", img)
    if ok:
        buf.tofile(path)


# ---------------- 设备：ADB ----------------
class AdbDevice:
    def __init__(self, serial):
        self.serial = serial
        choose_adb()
        if ":" in serial:
            run_cmd([ADB_PATH, "connect", serial])
        state = run_cmd([ADB_PATH, "-s", serial, "get-state"])
        if "device" not in state.splitlines():
            raise RuntimeError(f"连不上 {serial}：{state.strip()}")

    @staticmethod
    def scan(log=lambda m: None):
        """找 adb（优先模拟器自带的）→ 启动服务 → 同时连常见端口 → 列出设备"""
        global _ADB_CHOSEN
        _ADB_CHOSEN = False                  # 每次扫描都重新找一遍（模拟器可能是后开的）
        choose_adb(log)
        start = run_cmd([ADB_PATH, "start-server"], timeout=30)

        def connect(p):
            try:
                run_cmd([ADB_PATH, "connect", f"127.0.0.1:{p}"], timeout=4)
            except Exception:
                pass
        ts = [threading.Thread(target=connect, args=(p,), daemon=True) for p in ADB_PORTS]
        for t in ts:
            t.start()
        for t in ts:
            t.join(6)
        out = run_cmd([ADB_PATH, "devices"])
        devs, other = [], []
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[1] == "device":
                devs.append(parts[0])
            elif len(parts) >= 2 and parts[1] in ("offline", "unauthorized"):
                other.append(f"{parts[0]}（{parts[1]}）")
        if not devs:
            log("adb 返回：" + (" | ".join(l.strip() for l in (start + out).splitlines() if l.strip()) or "（空）"))
            if other:
                log("有设备但连不上：" + "、".join(other) + "。offline 可重启模拟器；unauthorized 要在模拟器里允许调试")
        return sorted(set(devs))

    def screenshot(self):
        data = run_cmd([ADB_PATH, "-s", self.serial, "exec-out", "screencap", "-p"],
                       timeout=20, binary=True)
        img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR) if data else None
        if img is None:
            raise RuntimeError("ADB 截图失败（模拟器还开着吗？）")
        return img

    def tap(self, x, y):
        run_cmd([ADB_PATH, "-s", self.serial, "shell", "input", "tap", str(int(x)), str(int(y))])

    def swipe(self, x1, y1, x2, y2, ms=600):
        run_cmd([ADB_PATH, "-s", self.serial, "shell", "input", "swipe",
                 str(int(x1)), str(int(y1)), str(int(x2)), str(int(y2)), str(ms)])


# ---------------- 设备：电脑窗口 ----------------
class WindowDevice:
    def __init__(self, title_part):
        import mss
        self.sct = mss.mss()
        self.title_part = title_part
        self.hwnd = None
        if title_part:
            self.hwnd = self.find_window(title_part)
            if not self.hwnd:
                raise RuntimeError(f"找不到标题包含「{title_part}」的窗口")

    @staticmethod
    def list_windows():
        if not IS_WIN:
            return []
        u = ctypes.windll.user32
        titles = []

        @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        def cb(hwnd, _):
            if u.IsWindowVisible(hwnd) and not u.IsIconic(hwnd):
                n = u.GetWindowTextLengthW(hwnd)
                if n:
                    buf = ctypes.create_unicode_buffer(n + 1)
                    u.GetWindowTextW(hwnd, buf, n + 1)
                    if buf.value.strip() and buf.value != APP_NAME:
                        titles.append(buf.value)
            return True
        u.EnumWindows(cb, 0)
        return sorted(set(titles))

    @staticmethod
    def find_window(title_part):
        u = ctypes.windll.user32
        found = []

        @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        def cb(hwnd, _):
            if u.IsWindowVisible(hwnd):
                n = u.GetWindowTextLengthW(hwnd)
                buf = ctypes.create_unicode_buffer(n + 1)
                u.GetWindowTextW(hwnd, buf, n + 1)
                if title_part in buf.value and buf.value != APP_NAME:
                    found.append(hwnd)
            return True
        u.EnumWindows(cb, 0)
        return found[0] if found else None

    def _region(self):
        if not self.hwnd:
            return self.sct.monitors[1]
        u = ctypes.windll.user32
        if u.IsIconic(self.hwnd):
            raise RuntimeError("游戏窗口被最小化了")

        class RECT(ctypes.Structure):
            _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long), ("r", ctypes.c_long), ("b", ctypes.c_long)]

        class POINT(ctypes.Structure):
            _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
        rc, pt = RECT(), POINT(0, 0)
        u.GetClientRect(self.hwnd, ctypes.byref(rc))
        u.ClientToScreen(self.hwnd, ctypes.byref(pt))
        w, h = rc.r - rc.l, rc.b - rc.t
        if w < 100 or h < 100:
            raise RuntimeError("游戏窗口太小或被最小化")
        return {"left": pt.x, "top": pt.y, "width": w, "height": h}

    def screenshot(self):
        r = self._region()
        self.offset = (r["left"], r["top"])
        img = np.array(self.sct.grab(r))
        return cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)

    def tap(self, x, y):
        u = ctypes.windll.user32
        if self.hwnd:
            u.SetForegroundWindow(self.hwnd)
        sx, sy = int(x + self.offset[0]), int(y + self.offset[1])
        u.SetCursorPos(sx, sy)
        time.sleep(random.uniform(0.05, 0.15))
        u.mouse_event(0x0002, 0, 0, 0, 0)   # 左键按下
        time.sleep(random.uniform(0.04, 0.1))
        u.mouse_event(0x0004, 0, 0, 0, 0)   # 左键抬起

    def swipe(self, x1, y1, x2, y2, ms=600):
        u = ctypes.windll.user32
        if self.hwnd:
            u.SetForegroundWindow(self.hwnd)
        ox, oy = self.offset
        u.SetCursorPos(int(x1 + ox), int(y1 + oy))
        time.sleep(0.1)
        u.mouse_event(0x0002, 0, 0, 0, 0)
        steps = 20
        for i in range(1, steps + 1):
            u.SetCursorPos(int(x1 + (x2 - x1) * i / steps + ox), int(y1 + (y2 - y1) * i / steps + oy))
            time.sleep(ms / 1000 / steps)
        time.sleep(0.15)
        u.mouse_event(0x0004, 0, 0, 0, 0)


# ---------------- 识图 ----------------
# 仅供顺序推关使用的灰度模板。
PUSH_MARKERS = {
    "隐藏战斗": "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",
    "挑战": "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",
    "完成标记": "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",
}


class Matcher:
    def __init__(self, threshold, play_mode="repeat"):
        self.threshold = threshold
        self.templates = []   # (名字, 灰度图, 动作)
        skip = {"repeat": {"选择关卡"}, "push": {"再次出击"}}.get(play_mode, set())
        source = {"boss": BOSS_BUTTONS, "medal": MEDAL_BUTTONS}.get(play_mode, BUTTONS)
        for name, fname, action in source:
            if name in skip:
                continue
            self.templates.append((name, self._load(self.tpl_path(fname)), action))
        self.complete_tpl = None
        if play_mode == "push":
            for label, encoded in PUSH_MARKERS.items():
                pixels = np.frombuffer(base64.b64decode(encoded), np.uint8)
                template = cv2.imdecode(pixels, cv2.IMREAD_GRAYSCALE)
                if label == "完成标记":
                    self.complete_tpl = template
                else:
                    self.templates.append((label, template, "mark"))
        self.next_tpl = self._load(self.tpl_path("next_marker.png"))
        self.menu_tpl = self._load(self.tpl_path("battle_menu.png"))
        self.stars_tpl = imread_any(self.tpl_path("next_stars.png"), cv2.IMREAD_COLOR)
        self.tpl_by_name = {n: t for n, t, _ in self.templates}
        for sub, action in (("extra", "click"), ("stop", "stop")):
            for p in sorted(glob.glob(os.path.join(TEMPLATE_DIR, sub, "*.png"))):
                name = f"{sub}:{os.path.splitext(os.path.basename(p))[0]}"
                self.templates.append((name, self._load(p), action))
        self.scale = None        # 找到过一次就记住缩放
        self.shot_size = None
        self.cached_gray = None
        self.cached_scale = None
        self.cached_scores = ()

    @staticmethod
    def tpl_path(fname):
        p = os.path.join(TEMPLATE_DIR, fname)
        key = "templates/" + fname
        if key in updates.info["files"]:
            original = os.path.join(BUNDLE_DIR, key)
            if not os.path.exists(p) or (os.path.exists(original) and Path(p).read_bytes() == Path(original).read_bytes()):
                return str(resource(key))
        return p if os.path.exists(p) else os.path.join(BUNDLE_DIR, "templates", fname)

    def find_tpl(self, img, tpl, near=None):
        """用已认定的缩放找一个模板，返回 (分数, x, y)（原图坐标）。
        near=(x, y, w, h) 时只在这附近找。还不知道缩放时返回 0 分"""
        if not self.scale:
            return 0.0, 0, 0
        gray, k = self._prep(img)
        if not self.scale:
            return 0.0, 0, 0
        ox = oy = 0
        if near:
            x, y, w, h = near
            x1, y1 = int(max((x - w) * k, 0)), int(max((y - h) * k, 0))
            x2, y2 = int(min((x + w) * k, gray.shape[1])), int(min((y + h) * k, gray.shape[0]))
            gray, ox, oy = gray[y1:y2, x1:x2], x1, y1
        val, x, y, w, h, s = self._match(gray, tpl, [self.scale * f for f in (0.98, 1.0, 1.02)])
        return val, (x + ox) / k, (y + oy) / k

    def find_all(self, img, name, thr=None, limit=6):
        """用已认定的缩放找一个模板在画面里的所有位置，按从上到下排序：[(分数, x, y, w, h)]"""
        if not self.scale:
            return []
        thr = self.threshold if thr is None else thr
        gray, k = self._prep(img)
        s = self.scale
        if not s:
            return []
        tpl = self.tpl_by_name[name]
        t = cv2.resize(tpl, None, fx=s, fy=s, interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_LINEAR)
        if t.shape[0] >= gray.shape[0] or t.shape[1] >= gray.shape[1]:
            return []
        r = cv2.matchTemplate(gray, t, cv2.TM_CCOEFF_NORMED)
        th, tw = t.shape
        out = []
        for _ in range(limit):
            _, v, _, (x0, y0) = cv2.minMaxLoc(r)
            if v < thr:
                break
            out.append((v, (x0 + tw / 2) / k, (y0 + th / 2) / k, tw / k, th / k))
            r[max(0, y0 - th):y0 + th, max(0, x0 - tw):x0 + tw] = -1
        return sorted(out, key=lambda o: o[2])

    def find_next_marker(self, img):
        """在选关界面找「NEXT」标记"""
        return self.find_tpl(img, self.next_tpl)

    def locate_next_stage(self, img, nx, ny):
        """从 NEXT 标记往下找那排星星，返回 (数字中心, 台座中心, 星星分数)，都是原图坐标"""
        g = self.game_scale()
        H, W = img.shape[:2]
        x1, x2 = int(max(nx - 90 * g, 0)), int(min(nx + 90 * g, W))
        y1, y2 = int(max(ny + 90 * g, 0)), int(min(ny + 380 * g, H))
        score, sx, sy = 0.0, nx, ny + NEXT_TO_STARS_DY * g
        t = cv2.resize(self.stars_tpl, None, fx=g, fy=g, interpolation=cv2.INTER_AREA if g < 1 else cv2.INTER_LINEAR)
        if y2 - y1 > t.shape[0] and x2 - x1 > t.shape[1]:
            r = cv2.matchTemplate(_edges(img[y1:y2, x1:x2]), _edges(t), cv2.TM_CCOEFF_NORMED)
            _, v, _, l = cv2.minMaxLoc(r)
            if v >= STARS_SCORE:
                score, sx, sy = v, x1 + l[0] + t.shape[1] / 2, y1 + l[1] + t.shape[0] / 2
        if score == 0.0:
            # 没找到星星：看 NEXT 正下方有没有红色 HARD 字样，有就按 HARD 关的距离算
            hy1, hy2 = int(max(ny + 60 * g, 0)), int(min(ny + 170 * g, H))
            hx1, hx2 = int(max(nx - 70 * g, 0)), int(min(nx + 70 * g, W))
            if hy2 > hy1 and hx2 > hx1:
                hsv = cv2.cvtColor(img[hy1:hy2, hx1:hx2], cv2.COLOR_BGR2HSV)
                red = ((hsv[..., 0] < 8) | (hsv[..., 0] > 170)) & (hsv[..., 1] > 120) & (hsv[..., 2] > 120)
                if red.mean() > 0.04:
                    sy = ny + NEXT_TO_STARS_DY_HARD * g
        return (sx, sy - STARS_TO_DIGIT_DY * g), (sx, sy + STARS_TO_NODE_DY * g), score

    def find_battle_menu(self, img):
        """找战斗界面右上角的「☰」菜单键（有它说明是战斗/开场画面）"""
        return self.find_tpl(img, self.menu_tpl)

    @staticmethod
    def _load(p):
        img = imread_any(p, cv2.IMREAD_GRAYSCALE)
        if img is None:
            raise FileNotFoundError("模板读不到：" + p)
        return img

    def _scale_stages(self, factor):
        """分阶段的缩放候选：先试最可能的，找不到再扩大范围"""
        if self.scale:   # 已经认定的缩放：固定使用，不再漂移
            return [[self.scale, self.scale * 0.99, self.scale * 1.01]]
        near = [factor * f for f in (1.0, 0.97, 1.03, 0.94, 1.06)]  # 游戏占满画面
        broad = [s for s in np.geomspace(0.25, 1.0, 24)              # 游戏只占屏幕一部分
                 if all(abs(s - n) > 0.015 for n in near)]
        return [near, broad]

    def _prep(self, img):
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        h, w = gray.shape
        k = WORK_W / w if w > WORK_W else 1.0
        if k != 1.0:
            gray = cv2.resize(gray, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
        if self.shot_size != (w, h):
            self.shot_size, self.scale = (w, h), None
            self.cached_gray = None
        self.k = k
        return gray, k

    def _match(self, gray, tpl, scales):
        best = (0.0, 0, 0, 0, 0, 1.0)
        for s in scales:
            t = cv2.resize(tpl, None, fx=s, fy=s, interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_LINEAR)
            th, tw = t.shape
            if th < 8 or tw < 8 or th >= gray.shape[0] or tw >= gray.shape[1]:
                continue
            _, val, _, loc = cv2.minMaxLoc(cv2.matchTemplate(gray, t, cv2.TM_CCOEFF_NORMED))
            if val > best[0]:
                best = (val, loc[0] + tw / 2, loc[1] + th / 2, tw, th, s)
        return best

    def _match_refined(self, gray, tpl, scales):
        """先按候选缩放粗搜，再在最好的缩放附近细调（细文字对缩放误差很敏感）"""
        best = self._match(gray, tpl, scales)
        if best[0] > 0.5 and len(scales) > 3:
            s0 = best[5]
            fine = self._match(gray, tpl, [s0 * f for f in (0.975, 0.99, 1.01, 1.025)])
            if fine[0] > best[0]:
                best = fine
        return best

    def scores(self, img, full=False):
        """返回每个模板的 (名字, 动作, 分数, x, y, w, h, 缩放)，坐标为原图坐标。
        full=False 时某一阶段已有命中就不再扩大搜索范围"""
        gray, k = self._prep(img)
        # 仅复用灰度像素与搜索尺度都相同的上一张图。诊断模式始终完整搜索。
        if (not full and self.cached_gray is not None and self.cached_scale == self.scale
                and np.array_equal(gray, self.cached_gray)):
            return list(self.cached_scores)

        best = {}
        for scales in self._scale_stages(gray.shape[1] / BASE_W):
            for name, tpl, action in self.templates:
                val, x, y, w, h, s = self._match(gray, tpl, scales)
                if name not in best or val > best[name][2]:
                    best[name] = (name, action, val, x / k, y / k, w / k, h / k, s)
            if not full and any(r[2] >= self.threshold for r in best.values()):
                break
        rows = list(best.values())
        if not full:
            self.cached_gray = gray
            self.cached_scale = self.scale
            self.cached_scores = tuple(rows)
        return rows

    def stage_complete(self, img, px, py):
        """只检查目标台座下方的 COMPLETE，避免把相邻已通关节点算进来。"""
        g = self.game_scale()
        score, x, y = self.find_tpl(img, self.complete_tpl,
                                    near=(px + 20*g, py + 50*g, 120*g, 82*g))
        return score >= 0.80 and abs(x - px - 20*g) < 47*g and abs(y - py - 50*g) < 65*g

    def detect(self, img):
        rows = self.scores(img)
        hits = [r for r in rows if r[1] != "mark" and r[2] >= self.threshold]
        if "隐藏战斗" in self.tpl_by_name and not any(r[1] == "stop" for r in hits):
            marks = {r[0]: r for r in rows if r[1] == "mark"}
            prompt, button = marks["隐藏战斗"], marks["挑战"]
            if prompt[2] >= self.threshold:
                g = prompt[7] / self.k
                if (button[2] >= self.threshold and abs(button[3] - prompt[3] - 75*g) < 40*g
                        and abs(button[4] - prompt[4] - 210*g) < 35*g):
                    return ("挑战", "click", *button[2:7])
                return None
        if not hits:
            return None
        hits.sort(key=lambda r: (r[1] == "stop", PRIORITY.get(r[0], 0), r[2]), reverse=True)
        name, action, val, x, y, w, h, s = hits[0]
        if self.scale is None:
            self.scale = s
        return name, action, val, x, y, w, h

    def game_scale(self):
        """游戏画面相对 1920 宽的缩放（原图坐标）"""
        return self.scale / self.k if self.scale else None


def toggle_pos(anchor_xy, gscale, name):
    """anchor_xy 是「☰」菜单键的中心"""
    tx, ty = TOGGLES[name]
    return (anchor_xy[0] + (tx - MENU_ANCHOR[0]) * gscale,
            anchor_xy[1] + (ty - MENU_ANCHOR[1]) * gscale)


def toggle_is_on(img, cx, cy, gscale):
    """按钮区域里高饱和度亮色像素的占比。返回 (是否开启, 占比)，超出画面返回 (None, 0)"""
    bw, bh = TOGGLE_BOX[0] * gscale, TOGGLE_BOX[1] * gscale
    x1, y1, x2, y2 = int(cx - bw / 2), int(cy - bh / 2), int(cx + bw / 2), int(cy + bh / 2)
    if x1 < 0 or y1 < 0 or x2 > img.shape[1] or y2 > img.shape[0]:
        return None, 0.0
    hsv = cv2.cvtColor(img[y1:y2, x1:x2], cv2.COLOR_BGR2HSV)
    ratio = float(((hsv[..., 1] > 100) & (hsv[..., 2] > 100)).mean())
    return ratio >= TOGGLE_ON_RATIO, ratio


# ---------------- 推关：认 NEXT 下面的关卡数字 ----------------
DIGIT_HALF = (22, 30)            # 数字半宽、半高（1920 宽画面下）
DIGIT_PAD = (10, 18)             # 比对时允许的错位（NEXT 标记会上下跳）
SAME_DIGIT_SCORE = 0.87          # 同一数字实测 ≥0.93，不同数字 ≤0.78


def _edges(bgr):
    g = cv2.GaussianBlur(cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY).astype(np.float32), (3, 3), 0)
    return cv2.magnitude(cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1))


def stage_signature(img, cx, cy, g):
    """取关卡数字（cx, cy 是数字中心；边缘图，换算到 1920 宽的大小）和数字上方有没有红色 HARD 字样。
    取不到返回 None"""
    H, W = img.shape[:2]
    hw, hh = DIGIT_HALF[0] + DIGIT_PAD[0], DIGIT_HALF[1] + DIGIT_PAD[1]
    x1, x2, y1, y2 = int(cx - hw * g), int(cx + hw * g), int(cy - hh * g), int(cy + hh * g)
    if x1 < 0 or y1 < 0 or x2 > W or y2 > H or x2 - x1 < 10:
        return None
    crop = cv2.resize(img[y1:y2, x1:x2], (2 * hw, 2 * hh))
    rx1, rx2 = int(max(cx - 70 * g, 0)), int(min(cx + 70 * g, W))
    ry1, ry2 = int(max(cy - 95 * g, 0)), int(min(cy - 25 * g, H))
    hsv = cv2.cvtColor(img[ry1:ry2, rx1:rx2], cv2.COLOR_BGR2HSV)
    red = ((hsv[..., 0] < 8) | (hsv[..., 0] > 170)) & (hsv[..., 1] > 120) & (hsv[..., 2] > 120)
    return _edges(crop), bool(red.mean() > 0.02)


def same_stage(a, b):
    """两次 NEXT 下面是不是同一个关卡数字"""
    if a is None or b is None:
        return False
    (ea, ra), (eb, rb) = a, b
    if ra != rb:                 # 一个是 HARD 一个不是
        return False
    px, py = DIGIT_PAD
    tpl = ea[py:-py, px:-px]     # a 的数字本身，在 b 的稍大范围里找
    score = cv2.minMaxLoc(cv2.matchTemplate(eb, tpl, cv2.TM_CCOEFF_NORMED))[1]
    return score >= SAME_DIGIT_SCORE


# ---------------- 刷关主循环 ----------------
class Bot:
    def __init__(self, dev, matcher, max_runs, idle_minutes, log, on_count, stop_event,
                 want_toggles=("AUTO", "加速"), play_mode="repeat"):
        self.dev, self.m = dev, matcher
        self.push = play_mode == "push"
        self.boss = play_mode == "boss"
        self.medal = play_mode == "medal"
        self.last_stage = None   # 上一次选中的关卡数字
        self.want_toggles = list(want_toggles)
        self.max_runs, self.idle = max_runs, idle_minutes * 60
        self.log, self.on_count, self.stop = log, on_count, stop_event
        self.hud_next_check = 0.0
        self.hud_off = {}        # 战斗中连续几次看到某个开关是关着的

    def matched_stop(self, seen):
        hit = max((row for row in seen.values() if row[1] == "stop"),
                  key=lambda row: row[2], default=None)
        if hit:
            self.log(f"识别到「{hit[0]}」，停止。")
        return hit is not None

    def save(self, img, prefix):
        os.makedirs(SHOT_DIR, exist_ok=True)
        p = os.path.join(SHOT_DIR, f"{prefix}_{time.strftime('%m%d_%H%M%S')}.png")
        imwrite_any(p, img)
        return p

    def watch_hud(self, img):
        """战斗进行中（认不出按钮时）每隔几秒看一眼 AUTO / 加速，被关掉了就重新打开。
        连续 2 次看到关着才点，避免战斗特效干扰误判"""
        if not self.want_toggles or time.time() < self.hud_next_check:
            return
        self.hud_next_check = time.time() + HUD_CHECK_EVERY
        g = self.m.game_scale()
        if not g:
            return
        val, mx, my = self.m.find_battle_menu(img)
        if self.stop.is_set():
            return
        if val < 0.85:
            self.hud_off.clear()
            return
        for name in self.want_toggles:
            cx, cy = toggle_pos((mx, my), g, name)
            on, ratio = toggle_is_on(img, cx, cy, g)
            if on is None or on:
                self.hud_off[name] = 0
                continue
            self.hud_off[name] = self.hud_off.get(name, 0) + 1
            if self.hud_off[name] >= 2:
                self.log(f"战斗中发现「{name}」被关掉了，重新打开")
                self.dev.tap(cx + random.uniform(-8, 8) * g, cy + random.uniform(-5, 5) * g)
                self.hud_off[name] = 0
                self.stop.wait(1.0)
                return

    def ensure_toggles(self, ax, ay):
        """在关卡开场画面检查 AUTO / 加速，没开就点开。ax, ay 是「☰」菜单键的中心"""
        g = self.m.game_scale()
        if not g:
            return
        for name in self.want_toggles:
            for attempt in range(3):
                if self.stop.is_set():
                    return
                img = self.dev.screenshot()
                if self.stop.is_set():
                    return
                cx, cy = toggle_pos((ax, ay), g, name)
                on, ratio = toggle_is_on(img, cx, cy, g)
                if on is None:
                    self.log(f"找不到「{name}」按钮的位置，跳过检查")
                    break
                if on:
                    if attempt:
                        self.log(f"「{name}」已开启")
                    break
                self.log(f"「{name}」没开，点一下打开")
                self.dev.tap(cx + random.uniform(-8, 8) * g, cy + random.uniform(-6, 6) * g)
                if self.stop.wait(1.5):
                    return
            else:
                self.log(f"「{name}」点了 3 次还是没检测到开启，继续往下走（请手动看一下）")

    def choose_next_stage(self, ax, ay):
        """推关模式：在选关界面找 NEXT 标记，点它下面的关卡。
        返回 True = 已选好；False = 没有下一关 / 上一关没打过（要停止）"""
        g = self.m.game_scale()
        lx = ax + (STAGE_LIST_CENTER[0] - PREP_ANCHOR[0]) * g
        ly = ay + (STAGE_LIST_CENTER[1] - PREP_ANCHOR[1]) * g
        swipe_dist = 600 * g
        # 先看当前画面；找不到就往左滑（看右边的关卡）直到滑到头，再往右滑直到另一头
        for direction in (None, "left", "right"):
            prev = None
            for _ in range(1 if direction is None else 15):
                if self.stop.is_set():
                    return False
                if direction == "left":
                    self.dev.swipe(lx + swipe_dist / 2, ly, lx - swipe_dist / 2, ly)
                elif direction == "right":
                    self.dev.swipe(lx - swipe_dist / 2, ly, lx + swipe_dist / 2, ly)
                if direction and self.stop.wait(1.2):
                    return False
                img = self.dev.screenshot()
                val, nx, ny = self.m.find_next_marker(img)
                if self.stop.is_set():
                    return False
                if not self.m.scale:
                    self.log("选关时截图尺寸发生变化，停止推关。")
                    return False
                if val >= 0.8:
                    (dx, dy), (px, py), _ = self.m.locate_next_stage(img, nx, ny)
                    if self.m.stage_complete(img, px, py):
                        self.log("NEXT 指向已完成的关卡，跳过该节点。")
                        continue
                    sig = stage_signature(img, dx, dy, g)
                    if same_stage(sig, self.last_stage):
                        self.log("NEXT 还在上一次打的那关（关卡数字没变），看起来没打过（战力不够？），停止推关。")
                        return False
                    self.dev.tap(px + random.uniform(-15, 15) * g, py + random.uniform(-10, 10) * g)
                    self.stop.wait(1.5)
                    self.last_stage = sig
                    self.log("找到下一关（NEXT），已选中")
                    return True
                gray = cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (160, 90)).astype(np.int16)
                if prev is not None and np.abs(gray - prev).mean() < 2.0:
                    break                # 滑不动了，到头了
                prev = gray
        self.log("这个系列找不到 NEXT 标记，应该已经全部通关了，停止。")
        return False

    def run_boss(self):
        """活动 Boss 战斗：用「略过」把挑战券花完。
        稀有 Boss 出现时先把它略过一次（用弹窗默认次数），再回去略过原来的 Boss（次数拉满）"""
        m, thr = self.m, self.m.threshold
        skips, rare_done, target_rare = 0, False, False
        maxed, exec_tries = False, 0
        last_target, last_frame, no_react = None, None, 0
        last_seen = time.time()
        limit = f"{self.max_runs} 次" if self.max_runs else "不限（挑战券用完为止）"
        self.log(f"开始 Boss 略过：{limit}")

        def tap(r, jitter=0.12):
            _, _, val, x, y, w, h, _ = r
            self.dev.tap(x + random.uniform(-jitter, jitter) * w, y + random.uniform(-jitter, jitter) * h)

        while not self.stop.is_set():
            img = self.dev.screenshot()
            seen = {r[0]: r for r in m.scores(img) if r[2] >= thr}
            if self.stop.is_set():
                break
            if self.matched_stop(seen):
                return
            if seen and m.scale is None:
                m.scale = max(seen.values(), key=lambda r: r[2])[7]
            if seen:
                last_seen = time.time()

            # 1) 略过结果：点 OK，算一次
            if "略过结果OK" in seen:
                tap(seen["略过结果OK"])
                skips += 1
                self.on_count(skips)
                self.log(f"第 {skips} 次略过完成" + ("（稀有Boss）" if target_rare else ""))
                if target_rare:
                    rare_done = True
                maxed, exec_tries, target_rare = False, 0, False
                if self.max_runs and skips >= self.max_runs:
                    self.log(f"已完成 {self.max_runs} 次，停止。")
                    return
                self.stop.wait(2.5)
                continue

            # 2) 稀有 Boss 出现的 WARNING、获得画面、剧情：点过去
            for n in ("WARNING·TAP TO NEXT", "获得·TAP TO NEXT", "TAP TO NEXT", "剧情SKIP", "剧情MENU"):
                if n in seen:
                    if n == "WARNING·TAP TO NEXT":
                        self.log("稀有Boss出现了")
                    tap(seen[n], 0.08)
                    self.log(f"点击「{n}」")
                    self.stop.wait(2.0)
                    break
            else:
                n = None
            if n:
                continue

            # 3) 略过弹窗：先「>>」拉满（稀有 Boss 用默认次数），再「执行」
            if "略过·执行" in seen:
                if exec_tries >= 2:
                    self.log("点「执行」没反应，挑战券应该不够了，停止。"
                             f"本次共略过 {skips} 次。画面：{self.save(img, '券不够')}")
                    if "略过·取消" in seen:
                        tap(seen["略过·取消"])
                    return
                if not maxed and not target_rare and "略过·最大" in seen:
                    tap(seen["略过·最大"], 0.1)
                    maxed = True
                    self.log("次数拉满（>>）")
                    self.stop.wait(1.0)
                    continue
                tap(seen["略过·执行"])
                exec_tries += 1
                self.log("点击「执行」")
                self.stop.wait(2.5)
                continue

            # 4) Boss 列表：选要略过的卡片
            if "Boss略过" in seen:
                maxed, exec_tries = False, 0
                buttons = m.find_all(img, "Boss略过")
                rare_btn = None
                if "稀有Boss" in seen:
                    ry = seen["稀有Boss"][4]
                    below = [b for b in buttons if b[2] > ry]
                    rare_btn = below[0] if below else None
                else:
                    rare_done = False          # 稀有 Boss 走了，下次再出现时重新处理
                if rare_btn and not rare_done:
                    target, target_rare = rare_btn, True
                else:
                    others = [b for b in buttons if b is not rare_btn]
                    if not others:
                        self.log(f"列表里只剩已经略过的稀有Boss，停止。本次共略过 {skips} 次。")
                        return
                    target, target_rare = others[0], False
                # 同一张卡片点了画面却不变（弹窗没出来）→ 挑战券不够 / 不能略过
                frame = cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (320, 180)).astype(np.int16)
                if last_target is not None and abs(target[2] - last_target) < 20 and last_frame is not None \
                        and np.abs(frame - last_frame).mean() < 4.0:
                    no_react += 1
                    if no_react >= 3:
                        self.log(f"点「略过」连续 3 次没反应（挑战券不够？），停止。本次共略过 {skips} 次。"
                                 f"画面：{self.save(img, '没反应')}")
                        return
                else:
                    no_react = 0
                _, x, y, w, h = target
                self.dev.tap(x + random.uniform(-0.12, 0.12) * w, y + random.uniform(-0.12, 0.12) * h)
                last_target, last_frame = y, frame
                self.log("点击「略过」" + ("（稀有Boss）" if target_rare else ""))
                self.stop.wait(2.0)
                continue

            if time.time() - last_seen > self.idle:
                self.log(f"已经 {self.idle // 60} 分钟认不出任何按钮，停止。画面：{self.save(img, '卡住')}")
                return
            self.stop.wait(1.5)
        self.log(f"已手动停止。本次共略过 {skips} 次。")

    def run_medal(self):
        """奖章补给：max_runs = 要交换的次数（0 = 抽完奖章为止）。
        够 100 次就用「交换100次」，不够就「交换1次」；结果页数量不变就点「再次交换」。
        奖池抽空弹出「目前获得状况」时：点方框 → 等「重置报酬」亮起 → 点它 → 关闭 → 继续"""
        m, thr = self.m, self.m.threshold
        target = self.max_runs
        done, fail100 = 0, False
        batch, pending, pend_frame, tries = None, False, None, 0
        reset_stage, reset_tries = 0, 0
        confirm_attempts = 0
        last_seen = time.time()
        self.log("开始奖章补给：" + (f"交换 {target} 次" if target else "抽完奖章为止"))

        pend_time, pend_hold, pend_grid = 0.0, None, None

        def grid_crop(img, r):
            """结果页的道具格子（交换成功后马上会换成新道具，比「持有」数字更新得早）"""
            _, _, _, ax, ay, _, _, _ = r
            x1, x2 = int(ax + MEDAL_GRID_REL[0] * g), int(ax + MEDAL_GRID_REL[1] * g)
            y1, y2 = int(ay + MEDAL_GRID_REL[2] * g), int(ay + MEDAL_GRID_REL[3] * g)
            c = img[max(y1, 0):y2, max(x1, 0):x2]
            return cv2.resize(cv2.cvtColor(c, cv2.COLOR_BGR2GRAY), (177, 63)).astype(np.int16) if c.size else None

        def settle(before_hold=None, max_wait=20):
            """等结果页完全停下来再继续：动画播完、「持有」数字更新完。
            before_hold 给了的话，先等数字从点之前的样子变掉；然后要连续 3 次看到画面和数字都不变"""
            prev_f, prev_h, still, t0 = None, None, 0, time.time()
            while time.time() - t0 < max_wait and not self.stop.is_set():
                shot = self.dev.screenshot()
                f = cv2.resize(cv2.cvtColor(shot, cv2.COLOR_BGR2GRAY), (160, 90)).astype(np.int16)
                r = m.find_tpl(shot, m.tpl_by_name["再次交换"])
                h = None
                if r[0] >= thr:
                    h = hold_crop(shot, ("", "", r[0], r[1], r[2], 0, 0, 0))
                if before_hold is not None and h is not None and not hold_changed(h, before_hold):
                    still, prev_f, prev_h = 0, f, h        # 数字还没更新，继续等
                    self.stop.wait(1.0)
                    continue
                before_hold = None
                stable = (prev_f is not None and np.abs(f - prev_f).mean() < 2.5
                          and (h is None or prev_h is None or not hold_changed(h, prev_h)))
                still = still + 1 if stable else 0
                if still >= 2:                       # 连续 3 张都一样
                    return
                prev_f, prev_h = f, h
                self.stop.wait(1.0)

        def hold_crop(img, r):
            """结果页底部「持有」数字那一块（每交换一次一定会变）"""
            _, _, _, ax, ay, _, _, _ = r
            x1, x2 = int(ax + MEDAL_HOLD_REL[0] * g), int(ax + MEDAL_HOLD_REL[1] * g)
            y1, y2 = int(ay + MEDAL_HOLD_REL[2] * g), int(ay + MEDAL_HOLD_REL[3] * g)
            c = img[max(y1, 0):y2, max(x1, 0):x2]
            return cv2.resize(cv2.cvtColor(c, cv2.COLOR_BGR2GRAY), (570, 50)).astype(np.int16) if c.size else None

        def hold_changed(a, b):
            """数字变了会出现一整块连在一起的变化；飘过的光点只是零星小点"""
            mask = (np.abs(a - b) > 40).astype(np.uint8)
            n, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
            return n > 1 and stats[1:, cv2.CC_STAT_AREA].max() >= 120   # 数字变化实测 ≥161，光点 ≤84

        def want():
            # 「交换100次」不足 500 枚也能点，游戏会按剩下的奖章自动算次数，所以抽完模式一直用它；
            # 只有自选次数凑最后不足 100 的零头时才用「交换1次」
            rest = (target - done) if target else 10 ** 9
            return 100 if rest >= 100 else 1

        def tap_row(r, jitter=0.12):
            _, _, _, x, y, w, h, _ = r
            self.dev.tap(x + random.uniform(-jitter, jitter) * w, y + random.uniform(-jitter, jitter) * h)

        def tap_rel(ax, ay, pos, g, jx=10, jy=6):
            self.dev.tap(ax + (pos[0] - STATUS_TITLE[0]) * g + random.uniform(-jx, jx) * g,
                         ay + (pos[1] - STATUS_TITLE[1]) * g + random.uniform(-jy, jy) * g)

        def no_reaction(where):
            """点了交换等够时间都没反应 = 奖章用完了（剩不到 5 枚），停止"""
            nonlocal pending, tries
            pending, tries = False, 0
            note = ("（最后一次如果奖章不到 500，游戏会自动少抽几次，所以实际次数可能比这个少一点）"
                    if not target and done >= 100 else "")
            self.log(f"奖章用完了（{where}点了没反应），停止。本次共交换约 {done} 次{note}。")
            return False

        while not self.stop.is_set():
            img = self.dev.screenshot()
            seen = {r[0]: r for r in m.scores(img) if r[2] >= thr}
            if self.stop.is_set():
                break
            if self.matched_stop(seen):
                return
            if seen and m.scale is None:
                m.scale = max(seen.values(), key=lambda r: r[2])[7]
            if seen:
                last_seen = time.time()
            g = m.game_scale() or 1.0

            # 只有重置标题与下方的 OK 同时匹配时才确认。
            if "重置完成" in seen:
                title = seen["重置完成"]
                button = seen.get("重置确认")
                if (not button or abs(button[3] - title[3]) > 45 * g
                        or abs(button[4] - title[4] - 612 * g) > 50 * g):
                    if reset_stage != 3:
                        reset_stage = 2
                    reset_tries += 1
                    if reset_tries >= 10:
                        self.log("重置完成，但无法定位 OK，停止。")
                        return
                    self.stop.wait(0.6)
                    continue
                if confirm_attempts >= 3:
                    self.log("重置完成弹窗未关闭，停止。")
                    return
                tap_row(button, 0)
                confirm_attempts += 1
                reset_stage = 3
                pending = False
                self.log("奖池重置完成，点击 OK")
                self.stop.wait(1.5)
                continue

            # 1) 奖池抽空：「目前获得状况」窗口 → 方框 → 重置报酬 → 关闭
            if "获得状况窗口" in seen:
                _, _, _, ax, ay, _, _, _ = seen["获得状况窗口"]
                if reset_stage == 0:
                    self.log("奖池抽空了，准备重置：点方框")
                    tap_rel(ax, ay, STATUS_CHECKBOX, g, 12, 12)
                    reset_stage, reset_tries = 1, 0
                    self.stop.wait(1.2)
                    continue
                if reset_stage == 1:
                    bx = ax + (STATUS_RESET[0] - STATUS_TITLE[0]) * g
                    by = ay + (STATUS_RESET[1] - STATUS_TITLE[1]) * g
                    bw, bh = STATUS_RESET_BOX[0] * g / 2, STATUS_RESET_BOX[1] * g / 2
                    crop = img[int(by - bh):int(by + bh), int(bx - bw):int(bx + bw)]
                    v = float(cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)[..., 2].mean()) if crop.size else 0.0
                    if v >= RESET_ENABLED_V:
                        self.log("点击「重置报酬」")
                        tap_rel(ax, ay, STATUS_RESET, g, 60, 8)
                        reset_stage, reset_tries = 2, 0
                        confirm_attempts = 0
                        self.stop.wait(2.0)
                        continue
                    reset_tries += 1
                    if reset_tries >= 3:
                        self.log("「重置报酬」按钮一直没亮（重置关键报酬还没拿全？），关闭窗口后停止。"
                                 f"画面：{self.save(img, '重置不了')}")
                        tap_rel(ax, ay, STATUS_CLOSE, g, 30, 8)
                        return
                    self.log("「重置报酬」还没亮，再点一次方框")
                    tap_rel(ax, ay, STATUS_CHECKBOX, g, 12, 12)
                    self.stop.wait(1.2)
                    continue
                if reset_stage == 2:
                    reset_tries += 1
                    if reset_tries <= 6:
                        self.stop.wait(0.6)
                        continue
                self.log("关闭获得状况窗口，继续交换")
                tap_rel(ax, ay, STATUS_CLOSE, g, 30, 8)
                reset_stage, fail100 = 0, False
                pending, tries = False, 0
                self.stop.wait(1.5)
                continue
            if reset_stage in (2, 3) and seen.keys() & {"交换1次", "交换100次", "再次交换"}:
                reset_stage, confirm_attempts = 0, 0
                pending = False
                self.log("已返回奖章补给，继续交换")

            # 2) 交换结果页
            if "再次交换" in seen:
                hold = hold_crop(img, seen["再次交换"])
                if pending:
                    came_from_main = pend_hold is None
                    grid = grid_crop(img, seen["再次交换"])
                    # 道具格子换了，或者「持有」有一位数字变了，都算交换成功
                    # （单抽时「持有」只变最后一两位；100 抽时格子先换、数字要等动画播完才变）
                    changed = (came_from_main or hold is None or hold_changed(hold, pend_hold)
                               or (grid is not None and pend_grid is not None
                                   and np.abs(grid - pend_grid).mean() > 8))
                    if changed:
                        done += batch
                        pending, tries = False, 0
                        self.on_count(done)
                        self.log(f"交换 {batch} 次完成（累计 {done} 次）")
                        settle(None if came_from_main else pend_hold)   # 等动画播完、数字更新完再点下一次
                        continue
                    elif time.time() - pend_time < MEDAL_WAIT.get(batch, 8):
                        self.stop.wait(1.0)          # 还没变化：继续等（100 抽最多 15 秒，单抽 8 秒）
                        continue
                    else:                            # 等够了还没变化 = 点了没反应
                        if not no_reaction("「再次交换」"):
                            if "交换结果·关闭" in seen:
                                tap_row(seen["交换结果·关闭"])
                            return
                        if "交换结果·关闭" in seen:   # 100 次不够了：回主界面改用「交换1次」
                            tap_row(seen["交换结果·关闭"])
                        self.stop.wait(1.5)
                        continue
                if target and done >= target:
                    self.log(f"已交换 {done} 次，达到设定，停止。")
                    if "交换结果·关闭" in seen:
                        tap_row(seen["交换结果·关闭"])
                    return
                if want() == batch:
                    tap_row(seen["再次交换"])
                    pending, pend_hold, pend_time = True, hold, time.time()
                    pend_grid = grid_crop(img, seen["再次交换"])
                    self.log(f"点击「再次交换」（{batch} 次）")
                    self.stop.wait(2.5)
                elif "交换结果·关闭" in seen:
                    tap_row(seen["交换结果·关闭"])     # 数量要变：回主界面换另一个按钮
                    self.stop.wait(1.5)
                continue

            # 3) 奖章补给主界面
            if "交换1次" in seen or "交换100次" in seen:
                if pending:
                    if time.time() - pend_time < MEDAL_WAIT.get(batch, 8):   # 刚点完，等结果页出来
                        self.stop.wait(1.0)
                        continue
                    if not no_reaction("「交换」"):       # 等够了还停在主界面 = 没反应
                        return
                if target and done >= target:
                    self.log(f"已交换 {done} 次，达到设定，停止。")
                    return
                b = want()
                name = "交换100次" if b == 100 else "交换1次"
                if name not in seen:
                    self.stop.wait(1.0)
                    continue
                tap_row(seen[name])
                batch, pending, pend_hold, pend_time, tries = b, True, None, time.time(), 0
                self.log(f"点击「{name}」")
                self.stop.wait(2.5)
                continue

            # 4) 交换中可能出现获得画面
            for n in ("获得·TAP TO NEXT", "TAP TO NEXT"):
                if n in seen:
                    tap_row(seen[n], 0.08)
                    self.stop.wait(1.5)
                    break
            else:
                if time.time() - last_seen > self.idle:
                    self.log(f"已经 {self.idle // 60} 分钟认不出任何按钮，停止。画面：{self.save(img, '卡住')}")
                    return
                self.stop.wait(1.0)
        self.log(f"已手动停止。本次共交换 {done} 次。")

    def run(self):
        if self.medal:
            return self.run_medal()
        if self.boss:
            return self.run_boss()
        runs, last_click, last_frame, no_react = 0, None, None, 0
        stage_chosen = False
        last_seen = time.time()
        unit = "关" if self.push else "局"
        limit = f"{self.max_runs} {unit}" if self.max_runs else "不限（体力用完为止）"
        self.log(f"开始{'按顺序推关' if self.push else '反复刷当前关'}：{limit}")
        while not self.stop.is_set():
            img = self.dev.screenshot()
            hit = self.m.detect(img)
            if self.stop.is_set():
                break

            if hit is None:
                self.watch_hud(img)
                if time.time() - last_seen > self.idle:
                    self.log(f"已经 {self.idle // 60} 分钟认不出任何按钮，停止。画面：{self.save(img, '卡住')}")
                    return
                self.stop.wait(1.5)
                continue

            name, action, val, x, y, w, h = hit
            last_seen = time.time()

            if action == "stop":
                self.log(f"识别到「{name}」，停止。本次共完成 {runs} 局。")
                return

            frame = cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (320, 180)).astype(np.int16)
            if name == last_click and last_frame is not None \
                    and np.abs(frame - last_frame).mean() < 4.0:
                no_react += 1
                if no_react >= 3:
                    self.log(f"点「{name}」连续 3 次画面都没变化（体力不足？次数用完？），停止。"
                             f"本次共完成 {runs} 局。画面：{self.save(img, '没反应')}")
                    return
            else:
                no_react = 0

            if name in ("再次出击", "选择关卡", "故事") and no_react == 0:
                runs += 1
                self.on_count(runs)
                self.log(f"第 {runs} {unit}完成")
                if self.max_runs and runs >= self.max_runs:
                    self.log(f"已完成 {self.max_runs} {unit}，停止。")
                    return
            if name == "出击准备" and self.max_runs and runs >= self.max_runs:
                self.log(f"已完成 {self.max_runs} {unit}，停止。")
                return

            if name == "出击准备" and self.push and not stage_chosen:
                if not self.choose_next_stage(x, y):
                    self.log(f"本次共完成 {runs} {unit}。")
                    return
                stage_chosen = True
                continue                 # 重新截图，再去点「出击准备」
            if self.push and name == "出击准备" and stage_chosen:
                score, nx, ny = self.m.find_next_marker(img)
                if score < 0.8:
                    self.log("选关后 NEXT 已消失，停止推关，避免重复出击。")
                    return
                _, (px, py), _ = self.m.locate_next_stage(img, nx, ny)
                if self.m.stage_complete(img, px, py):
                    self.log("目标关卡已完成，停止推关。")
                    return
            if self.push and name != "出击准备":
                stage_chosen = False
            if name == "挑战":
                self.dev.tap(x, y)
                self.log("发现隐藏战斗，点击「挑战」")
                last_click, last_frame = name, frame
                self.stop.wait(2.5)
                continue

            if name == "TAP TO NEXT" and self.want_toggles:
                mval, mx, my = self.m.find_battle_menu(img)
                if mval >= 0.85:         # 右上角有「☰」才是关卡开场（获得人物/机体的画面没有）
                    self.ensure_toggles(mx, my)
                if self.stop.is_set():
                    break

            if name in CAREFUL:
                # 剧情可能刚好结束切回战斗画面：再确认一次按钮还在原处，免得点到加速键
                if self.stop.wait(0.3):
                    break
                again = self.dev.screenshot()
                v2, x, y = self.m.find_tpl(again, self.m.tpl_by_name[name], near=(x, y, w, h))
                if v2 < self.m.threshold:
                    continue
                jitter = 0.08
            else:
                jitter = 0.15
            if self.stop.is_set():
                break
            self.dev.tap(x + random.uniform(-jitter, jitter) * w, y + random.uniform(-jitter, jitter) * h)
            if self.push and name == "出击准备":
                stage_chosen = False
            last_click, last_frame = name, frame
            self.log(f"点击「{name}」（相似度 {val:.2f}）")
            self.stop.wait(2.5 + random.uniform(0, 1.0))
        self.log(f"已手动停止。本次共完成 {runs} {unit}。")


# ---------------- 作战终端界面 ----------------
C = dict(
    bg="#11182a", bg2="#18233a", side="#131e32", panel="#1e2b43",
    panel2="#304463", field="#121c2e", line="#4c6385", glow="#80deff",
    text="#f0f5ff", sub="#bdcce2", dim="#99acc8",
    gold="#f2b773", red="#ff9a83", green="#92d7ba",
)
UI_S = 1.0
BTN = {
    "primary": ("#1761ce", "#a9e3ff", "#ffffff"),
    "blue": ("#244a75", "#7ebee8", C["text"]),
    "dark": ("#273650", "#5b7294", C["text"]),
    "steel": ("#3a354d", "#977d9d", "#ffe9ee"),
}


def pick_font():
    families = set(tkfont.families())
    for name in ("Microsoft YaHei UI", "Microsoft YaHei", "Noto Sans CJK SC",
                 "Source Han Sans SC", "PingFang SC", "SimHei"):
        if name in families:
            return name
    return tkfont.nametofont("TkDefaultFont").actual("family")


def chamfer(cv, x1, y1, x2, y2, cut, fill, border):
    cv.create_polygon(x1, y1, x2 - cut, y1, x2, y1 + cut, x2, y2,
                      x1 + cut, y2, x1, y2 - cut, fill=fill, outline=border)


class GButton(tk.Canvas):
    def __init__(self, master, text, command=None, kind="dark", width=120,
                 height=36, size=11):
        super().__init__(master, width=int(width * UI_S), height=int(height * UI_S),
                         bg=master["bg"], highlightthickness=0, takefocus=True, cursor="hand2")
        self.text, self.command, self.kind, self.size = text, command, kind, size
        self.font_family = pick_font()
        self.enabled, self.hover, self.pressed = True, False, False
        self.bind("<Configure>", lambda e: self.draw())
        self.bind("<FocusIn>", lambda e: self.draw())
        self.bind("<FocusOut>", lambda e: self.draw())
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<Return>", lambda e: self._activate())
        self.bind("<space>", lambda e: self._activate())

    def _set_hover(self, on):
        self.hover = on
        if not on:
            self.pressed = False
        self.draw()

    def _press(self, event):
        if self.enabled:
            self.focus_set()
            self.pressed = True
            self.draw()

    def _release(self, event):
        fire = self.pressed and 0 <= event.x < self.winfo_width() and 0 <= event.y < self.winfo_height()
        self.pressed = False
        self.draw()
        if fire:
            self._activate()

    def _activate(self):
        if self.enabled and self.command:
            self.command()
        return "break"

    def set_enabled(self, on):
        self.enabled = on
        self.pressed = False
        self.configure(cursor="hand2" if on else "arrow", takefocus=on)
        self.draw()

    def set_kind(self, kind):
        if self.kind != kind:
            self.kind = kind
            self.draw()

    def set_text(self, text):
        if text != self.text:
            self.text = text
            self.draw()

    def draw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 4 or h < 4:
            return
        fill, border, fg = BTN[self.kind]
        if not self.enabled:
            fill, border, fg = "#202b40", "#45556d", "#99a8be"
        elif self.pressed:
            fill, border, fg = C["field"], C["glow"], C["text"]
        elif self.hover or self.focus_get() == self:
            border = C["text"]
        cut = min(10 * UI_S, h / 4)
        chamfer(self, 1, 1, w - 2, h - 2, cut, fill, border)
        if self.enabled and self.kind in ("blue", "primary"):
            inset = 3 if self.kind == "primary" else 2
            self.create_line(inset, inset, min(w - cut - 2, 32 * UI_S), inset, fill=border, width=2)
        if self.enabled and self.kind == "primary":
            inset = 4 * UI_S
            chamfer(self, inset, inset, w - inset - 1, h - inset - 1, cut - 2, "", "#53a7fc")
            x, y = w - 31 * UI_S, h / 2
            for offset in (0, 6 * UI_S):
                self.create_line(x + offset, y - 4 * UI_S, x + offset + 5 * UI_S, y,
                                 x + offset, y + 4 * UI_S, fill="#d6efff", width=2)
        label_x = (w - 19 * UI_S) / 2 if self.kind == "primary" else w / 2
        self.create_text(label_x, h / 2, text=self.text, fill=fg,
                         font=(self.font_family, self.size, "bold"))


class GToggle(GButton):
    def __init__(self, master, text, variable, width=110, height=32):
        self.var = variable
        self.label = text
        super().__init__(master, text, self.toggle, width=width, height=height, size=9)
        variable.trace_add("write", self.refresh)
        self.refresh()

    def toggle(self):
        self.var.set(not self.var.get())

    def refresh(self, *_):
        on = self.var.get()
        self.set_text(f"{self.label}   {'开' if on else '关'}")
        self.set_kind("blue" if on else "dark")


class GNav(tk.Frame):
    def __init__(self, master, title, detail, command):
        super().__init__(master, bg=C["side"], highlightthickness=1, highlightbackground=C["side"],
                         takefocus=True, cursor="hand2")
        self.command = command
        self.selected = False
        self.rail = tk.Frame(self, bg=C["side"], width=3)
        self.rail.pack(side="left", fill="y", pady=1)
        self.copy = tk.Frame(self, bg=C["side"])
        self.copy.pack(side="left", fill="both", expand=True, padx=11, pady=9)
        self.title = g_label(self.copy, title, size=12, bold=True)
        self.title.pack(anchor="w")
        self.detail = g_label(self.copy, detail, size=8, color=C["dim"])
        self.detail.pack(anchor="w", pady=(1, 0))
        for widget in (self, self.rail, self.copy, self.title, self.detail):
            widget.bind("<Button-1>", self.activate)
        self.bind("<Return>", self.activate)
        self.bind("<space>", self.activate)
        self.bind("<FocusIn>", lambda e: self.set_selected(self.selected))
        self.bind("<FocusOut>", lambda e: self.set_selected(self.selected))

    def activate(self, event):
        self.focus_set()
        self.command()
        return "break"

    def set_selected(self, on):
        self.selected = on
        fill = "#22456d" if on else C["side"]
        outline = C["glow"] if self.focus_get() == self else C["line"] if on else C["side"]
        self.configure(bg=fill, highlightbackground=outline, highlightcolor=outline)
        self.rail.configure(bg=C["glow"] if on else C["side"])
        self.copy.configure(bg=fill)
        self.title.configure(bg=fill)
        self.detail.configure(bg=fill, fg=C["sub"] if on else C["dim"])


class GSegment(tk.Frame):
    def __init__(self, master, variable, options, command=None, height=38, size=10):
        super().__init__(master, bg=master["bg"])
        self.var, self.command, self.buttons = variable, command, {}
        for i, (value, label) in enumerate(options):
            button = GButton(self, label, lambda v=value: self.pick(v), width=10,
                             height=height, size=size)
            button.grid(row=0, column=i, sticky="we", padx=(0 if i == 0 else 6, 0))
            self.columnconfigure(i, weight=1, uniform="seg")
            self.buttons[value] = button
        variable.trace_add("write", lambda *args: self.refresh())
        self.refresh()

    def pick(self, value):
        self.var.set(value)
        if self.command:
            self.command()

    def refresh(self):
        for value, button in self.buttons.items():
            button.set_kind("blue" if self.var.get() == value else "dark")


class GPanel(tk.Frame):
    def __init__(self, master, title, surface=None):
        surface = surface or C["panel"]
        super().__init__(master, bg=surface, highlightthickness=1, highlightbackground=C["line"])
        head = tk.Frame(self, bg=C["panel2"])
        head.pack(fill="x")
        tk.Frame(head, bg=C["glow"], width=3).pack(side="left", fill="y")
        g_label(head, title, color=C["text"], bold=True).pack(side="left", padx=12, pady=5)
        tk.Frame(self, bg=C["line"], height=1).pack(fill="x")
        self.body = tk.Frame(self, bg=surface)
        self.body.pack(fill="both", expand=True, padx=13, pady=10)


def g_label(master, text, size=10, color=None, bold=False):
    return tk.Label(master, text=text, bg=master["bg"], fg=color or C["text"],
                    font=(pick_font(), size, "bold" if bold else "normal"))


def setup_style(root):
    global UI_S
    try:
        UI_S = max(1.0, min(2.5, root.winfo_fpixels("1i") / 96.0))
    except Exception:
        UI_S = 1.0
    st = ttk.Style(root)
    try:
        st.theme_use("clam")
    except Exception:
        pass
    ff = pick_font()
    root.configure(bg=C["bg"])
    common = dict(fieldbackground=C["field"], background=C["panel2"], foreground=C["text"],
                  bordercolor=C["line"], lightcolor=C["line"], darkcolor=C["line"],
                  arrowcolor=C["glow"], insertcolor=C["text"], selectbackground="#335a71",
                  selectforeground="#ffffff")
    for w in ("TCombobox", "TSpinbox"):
        st.configure(w, padding=4, font=(ff, 10), **common)
        st.map(w, fieldbackground=[("readonly", C["field"]), ("disabled", C["bg2"])],
               foreground=[("disabled", C["dim"])], bordercolor=[("focus", C["glow"])],
               lightcolor=[("focus", C["glow"])], arrowcolor=[("pressed", "#ffffff")])
    st.configure("Vertical.TScrollbar", background=C["panel2"], troughcolor=C["field"],
                 bordercolor=C["field"], arrowcolor=C["glow"], lightcolor=C["panel2"], darkcolor=C["panel2"])
    root.option_add("*TCombobox*Listbox.background", C["field"])
    root.option_add("*TCombobox*Listbox.foreground", C["text"])
    root.option_add("*TCombobox*Listbox.selectBackground", "#315986")
    root.option_add("*TCombobox*Listbox.font", (ff, 10))


# ---------------- 界面 ----------------
class App:
    def __init__(self, root):
        self.root = root
        root.title(APP_NAME)
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        w, h = min(int(1000 * UI_S), int(sw * 0.94)), min(int(715 * UI_S), int(sh * 0.90))
        root.geometry(f"{w}x{h}+{max((sw - w) // 2, 0)}+{max((sh - h) // 3, 0)}")
        root.minsize(min(int(800 * UI_S), w), min(int(600 * UI_S), h))
        self.q = queue.Queue()
        self.worker = None
        self.scan_thread = None
        self.stop_event = threading.Event()
        self.cfg = dict(DEFAULTS)
        try:
            with open(CONFIG_PATH, encoding="utf-8") as fp:
                self.cfg.update(json.load(fp))
        except Exception:
            pass
        self.ff = pick_font()
        self.build()
        self.root.after(100, self.pump)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.log("准备好了。先在游戏里打开要刷的关卡，然后：选连接方式 → 测试识别 → 出击。")
        if self.cfg["mode"] == "adb":
            self.root.after(300, self.scan_devices)
        else:
            self.root.after(300, self.refresh_windows)

    # ---- 布局：左侧导航（推图 / 活动 / 设置）+ 右侧内容 ----
    PAGES = {
        "stage": ("推图", "重复出击或按 NEXT 顺序推进"),
        "event": ("活动", "Boss 略过与奖章补给"),
        "settings": ("设置", "管理模拟器连接与画面识别"),
    }

    def build_header(self, parent):
        header = tk.Canvas(parent, height=int(132 * UI_S), bg="#172541", highlightthickness=0)
        header.pack(fill="x")
        art_path = os.path.join(BUNDLE_DIR, "ui_banner.png")
        self.header_art = imread_any(art_path) if os.path.isfile(art_path) else None
        self.header_photo = None
        self.header_art_size = None

        def draw(event=None):
            header.delete("all")
            w, h = header.winfo_width(), header.winfo_height()
            if w < 10 or h < 10:
                return
            scale = UI_S
            if self.header_art is not None:
                source_h, source_w = self.header_art.shape[:2]
                available = max(1, w - int(366 * scale))
                ratio = min(available / source_w, h / source_h)
                size = (max(1, round(source_w * ratio)), max(1, round(source_h * ratio)))
                if self.header_art_size != size:
                    art = cv2.resize(self.header_art, size, interpolation=cv2.INTER_AREA)
                    ok, buffer = cv2.imencode(".png", art)
                    if ok:
                        self.header_photo = tk.PhotoImage(data=base64.b64encode(buffer.tobytes()))
                        self.header_art_size = size
                if self.header_photo:
                    header.create_image(w / 2 + 13 * scale, h / 2, image=self.header_photo)
            header.create_rectangle(0, 0, w - 1, h - 1, outline=C["line"])
            header.create_line(1, 1, 104 * scale, 1, fill=C["glow"], width=2)
            header.create_line(w - 55 * scale, h - 2, w - 2, h - 2, fill="#9483ca", width=2)
            title, description = self.PAGES[self.page]
            header.create_text(21 * scale, 42 * scale, text=title, anchor="w",
                               fill=C["text"], font=(self.ff, 24, "bold"))
            header.create_text(22 * scale, 78 * scale, text=description, anchor="w",
                               fill=C["sub"], font=(self.ff, 9))

            right = w - 15 * scale
            left = right - 148 * scale
            chamfer(header, left, 20 * scale, right, 110 * scale, 8 * scale, "#172744", "#698cb2")
            header.create_text(left + 12 * scale, 38 * scale, text=self.count_label, anchor="w",
                               fill=C["sub"], font=(self.ff, 9))
            header.create_text(right - 12 * scale, 59 * scale, text=str(self.count_value), anchor="e",
                               fill=C["text"], font=(self.ff, 23, "bold"))
            dot = {"idle": C["dim"], "run": C["green"], "stop": C["gold"]}[self.state]
            header.create_rectangle(left + 13 * scale, 81 * scale, left + 19 * scale, 87 * scale,
                                    fill=dot, outline="")
            header.create_text(left + 26 * scale, 84 * scale, text=self.status_text, anchor="w",
                               fill=dot, font=(self.ff, 9, "bold"))

        header.bind("<Configure>", draw)
        self.draw_header = draw

    def build_sidebar(self, parent):
        side = tk.Frame(parent, bg=C["side"], width=int(182 * UI_S))
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        tk.Frame(parent, bg=C["line"], width=1).pack(side="left", fill="y")
        brand = tk.Frame(side, bg=C["side"])
        brand.pack(fill="x", padx=14, pady=(21, 18))
        badge = tk.Canvas(brand, width=int(35 * UI_S), height=int(39 * UI_S),
                          bg=C["side"], highlightthickness=0)
        badge.pack(side="left", padx=(0, 8))
        s = UI_S
        badge.create_polygon(2*s, 7*s, 17*s, 1*s, 32*s, 7*s, 32*s, 28*s,
                             17*s, 37*s, 2*s, 28*s, fill="#243b50", outline=C["glow"])
        badge.create_text(17*s, 18*s, text="G", fill=C["text"], font=(self.ff, 13, "bold"))
        g_label(brand, "G 世纪", 13, bold=True).pack(anchor="w")
        g_label(brand, "作战助手", 9, C["sub"]).pack(anchor="w")
        tk.Frame(side, bg=C["line"], height=1).pack(fill="x", padx=14, pady=(0, 10))

        self.navs = {}
        for key, detail in (("stage", "关卡推进"), ("event", "Boss / 奖章"), ("settings", "连接 / 识别")):
            n = GNav(side, self.PAGES[key][0], detail, lambda k=key: self.show_page(k))
            n.pack(fill="x", padx=10, pady=(0, 5))
            self.navs[key] = n

        bottom = tk.Frame(side, bg=C["side"])
        bottom.pack(side="bottom", fill="x", padx=14, pady=(0, 16))
        self.btn_folder = GButton(bottom, "打开程序文件夹",
                                  lambda: os.startfile(APP_DIR) if IS_WIN else None, width=140, height=33, size=9)
        GButton(bottom, "检查更新  v" + updates.info["version"], updates.check,
                width=140, height=33, size=9).pack(fill="x", pady=(0, 6))
        self.btn_folder.pack(fill="x")
        tk.Frame(bottom, bg=C["line"], height=1).pack(fill="x", pady=(12, 8))
        self.conn_label = tk.Label(bottom, text="", bg=C["side"], fg=C["sub"], font=(self.ff, 8), anchor="w",
                                   justify="left", wraplength=int(146 * UI_S))
        self.conn_label.pack(fill="x")

    def build(self):
        self.count_value, self.status_text, self.state = 0, "待机", "idle"
        self.count_label = "已完成 · 局"
        pm = self.cfg["play_mode"]
        self.page = "event" if pm in ("boss", "medal") else "stage"
        self.play_mode = tk.StringVar(value=pm)
        self.stage_mode = tk.StringVar(value=pm if pm in ("repeat", "push") else "repeat")
        self.event_mode = tk.StringVar(value=pm if pm in ("boss", "medal") else "boss")
        self.mode = tk.StringVar(value=self.cfg["mode"])
        self.max_runs = tk.IntVar(value=self.cfg["max_runs"])
        self.threshold = tk.DoubleVar(value=self.cfg["threshold"])
        self.idle = tk.IntVar(value=self.cfg["idle_minutes"])
        self.auto_on = tk.BooleanVar(value=self.cfg["auto_on"])
        self.speed_on = tk.BooleanVar(value=self.cfg["speed_on"])
        self.medal_mode = tk.StringVar(value=self.cfg["medal_mode"])
        self.medal_count = tk.IntVar(value=self.cfg["medal_count"])

        self.build_sidebar(self.root)
        main = tk.Frame(self.root, bg=C["bg"])
        main.pack(side="left", fill="both", expand=True, padx=17, pady=14)
        self.build_header(main)
        self.page_box = tk.Frame(main, bg=C["bg"])
        self.page_box.pack(fill="x", pady=(12, 0))
        self.pages = {"stage": self.build_stage_page(), "event": self.build_event_page(),
                      "settings": self.build_settings_page()}

        # 底部操作栏优先保留空间，作战记录随窗口伸缩。
        act = tk.Frame(main, bg=C["bg2"], highlightthickness=1, highlightbackground=C["line"])
        act.pack(side="bottom", fill="x", pady=(12, 0))
        self.btn_test = GButton(act, "测试识别", self.test, width=116, height=42)
        self.btn_test.pack(side="left", padx=9, pady=7)
        self.btn_start = GButton(act, "出击", self.start, "primary", width=166, height=42, size=14)
        self.btn_start.pack(side="right", padx=9, pady=7)
        self.btn_stop = GButton(act, "停止", self.stop, "steel", width=84, height=42)
        self.btn_stop.pack(side="right")
        self.btn_stop.set_enabled(False)

        # 作战记录（各区共用）
        p = GPanel(main, "作战记录", surface=C["field"])
        p.pack(fill="both", expand=True, pady=(12, 0))
        b = p.body
        self.text = tk.Text(b, height=3, wrap="word", state="disabled", bg=C["field"], fg=C["text"],
                            relief="flat", bd=0, padx=8, pady=6, font=(self.ff, 9), insertbackground=C["text"],
                            highlightthickness=0, spacing3=4)
        sb = ttk.Scrollbar(b, command=self.text.yview)
        self.text.pack(fill="both", expand=True)

        def show_scrollbar(first, last):
            sb.set(first, last)
            if float(first) <= 0 and float(last) >= 1:
                if sb.winfo_manager():
                    sb.pack_forget()
            elif not sb.winfo_manager():
                sb.pack(side="right", fill="y", padx=(6, 0), before=self.text)

        self.text.configure(yscrollcommand=show_scrollbar)
        self.text.tag_configure("time", foreground=C["dim"])
        self.page_box.bind("<Configure>", self.wrap_hints)
        self.text.tag_configure("done", foreground=C["gold"], font=(self.ff, 9, "bold"))
        self.text.tag_configure("warn", foreground=C["red"])
        self.text.tag_configure("click", foreground=C["glow"])
        self.text.tag_configure("info", foreground=C["text"])

        self.stage_mode.trace_add("write", lambda *a: self.sync_play_mode())
        self.event_mode.trace_add("write", lambda *a: self.sync_play_mode())
        self.play_mode.trace_add("write", lambda *a: self.on_play_mode())
        self.device.bind("<<ComboboxSelected>>", lambda e: self.update_conn_label())
        self.window.bind("<<ComboboxSelected>>", lambda e: self.update_conn_label())
        self.show_page(self.page)
        self.on_play_mode()

    # -- 各区内容 --
    def _hint(self, parent):
        lb = tk.Label(parent, text="", bg=C["panel"], fg=C["sub"], font=(self.ff, 9), anchor="w", justify="left")
        lb.pack(fill="x", pady=(8, 0))
        return lb

    def build_stage_page(self):
        page = tk.Frame(self.page_box, bg=C["bg"])
        p = GPanel(page, "推图模式")
        p.pack(fill="x")
        b = p.body
        GSegment(b, self.stage_mode, [("repeat", "反复刷当前关"), ("push", "按顺序推关")]).pack(fill="x")
        self.stage_hint = self._hint(b)
        grid = tk.Frame(b, bg=C["panel"])
        grid.pack(fill="x", pady=(10, 0))
        g_label(grid, "完成几关就停", bold=True).grid(row=0, column=0, sticky="w", pady=3)
        ttk.Spinbox(grid, from_=0, to=999, width=7, textvariable=self.max_runs).grid(row=0, column=1, sticky="w", padx=12)
        g_label(grid, "0 = 体力用完为止", size=9, color=C["dim"]).grid(row=0, column=2, sticky="w")
        tg = tk.Frame(b, bg=C["panel"])
        tg.pack(fill="x", pady=(10, 0))
        g_label(tg, "战斗中保持开启", bold=True).pack(side="left")
        GToggle(tg, "AUTO", self.auto_on).pack(side="left", padx=(12, 8))
        GToggle(tg, "加速", self.speed_on).pack(side="left")
        return page

    def build_event_page(self):
        page = tk.Frame(self.page_box, bg=C["bg"])
        p = GPanel(page, "活动模式")
        p.pack(fill="x")
        b = p.body
        GSegment(b, self.event_mode, [("boss", "Boss 略过"), ("medal", "奖章补给")]).pack(fill="x")
        self.event_hint = self._hint(b)
        # Boss 略过的选项
        self.boss_row = tk.Frame(b, bg=C["panel"])
        g_label(self.boss_row, "略过几次就停", bold=True).pack(side="left")
        ttk.Spinbox(self.boss_row, from_=0, to=999, width=7, textvariable=self.max_runs).pack(side="left", padx=12)
        g_label(self.boss_row, "0 = 挑战券用完为止", size=9, color=C["dim"]).pack(side="left")
        # 奖章补给的选项
        self.medal_row = tk.Frame(b, bg=C["panel"])
        g_label(self.medal_row, "交换次数", bold=True).pack(side="left")
        GSegment(self.medal_row, self.medal_mode, [("all", "抽完奖章"), ("count", "自选次数")],
                 command=self.on_medal_mode, height=30, size=9).pack(side="left", padx=(12, 10), fill="x", expand=True)
        self.medal_spin = ttk.Spinbox(self.medal_row, from_=1, to=99999, width=7, textvariable=self.medal_count)
        self.medal_spin.pack(side="left")
        g_label(self.medal_row, "次", color=C["sub"]).pack(side="left", padx=(6, 0))
        return page

    def build_settings_page(self):
        page = tk.Frame(self.page_box, bg=C["bg"])
        p = GPanel(page, "连接方式")
        p.pack(fill="x")
        b = p.body
        GSegment(b, self.mode, [("adb", "模拟器 ADB（推荐·可后台）"), ("window", "电脑窗口（占用鼠标）")],
                 command=self.on_mode).pack(fill="x")
        self.row_dev = tk.Frame(b, bg=C["panel"])
        g_label(self.row_dev, "设备", color=C["sub"], bold=True).pack(side="left")
        self.device = ttk.Combobox(self.row_dev, values=[self.cfg["device"]] if self.cfg["device"] else [])
        self.device.set(self.cfg["device"])
        self.device.pack(side="left", fill="x", expand=True, padx=10)
        GButton(self.row_dev, "扫描", self.scan_devices, "dark", width=84, height=32, size=10).pack(side="left")
        self.row_win = tk.Frame(b, bg=C["panel"])
        g_label(self.row_win, "窗口", color=C["sub"], bold=True).pack(side="left")
        self.window = ttk.Combobox(self.row_win, values=[self.cfg["window"]] if self.cfg["window"] else [])
        self.window.set(self.cfg["window"])
        self.window.pack(side="left", fill="x", expand=True, padx=10)
        GButton(self.row_win, "刷新", self.refresh_windows, "dark", width=84, height=32, size=10).pack(side="left")
        self.show_mode_row()

        p = GPanel(page, "识别")
        p.pack(fill="x", pady=(10, 0))
        grid = p.body
        rows = [("识别阈值", "认不出调低，误点调高",
                 ttk.Spinbox(grid, from_=0.6, to=0.99, increment=0.01, width=7, textvariable=self.threshold)),
                ("认不出界面就停", "分钟", ttk.Spinbox(grid, from_=3, to=120, width=7, textvariable=self.idle))]
        for i, (name, hint, w) in enumerate(rows):
            g_label(grid, name, bold=True).grid(row=i, column=0, sticky="w", pady=3)
            w.grid(row=i, column=1, sticky="w", padx=12, pady=3)
            g_label(grid, hint, size=9, color=C["dim"]).grid(row=i, column=2, sticky="w")
        return page

    # -- 切换 --
    def show_page(self, key):
        self.page = key
        for k, f in self.pages.items():
            f.pack_forget()
        self.pages[key].pack(fill="x")
        for k, n in self.navs.items():
            n.set_selected(k == key)
        self.sync_play_mode()
        self.draw_header()

    def sync_play_mode(self):
        """左边选哪个区，就用那个区里选中的模式（设置页不改模式）"""
        if self.page == "stage":
            v = self.stage_mode.get()
        elif self.page == "event":
            v = self.event_mode.get()
        else:
            return
        if self.play_mode.get() != v:
            self.play_mode.set(v)
        else:
            self.on_play_mode()

    def update_conn_label(self):
        if self.mode.get() == "adb":
            t = f"模拟器：{self.device.get() or '未选择'}"
        else:
            t = f"窗口：{self.window.get() or '整个屏幕'}"
        self.conn_label.configure(text=t)

    def show_mode_row(self):
        adb = self.mode.get() == "adb"
        (self.row_win if adb else self.row_dev).pack_forget()
        (self.row_dev if adb else self.row_win).pack(fill="x", pady=(10, 0))
        if hasattr(self, "conn_label"):
            self.update_conn_label()

    def update_count_label(self):
        unit = {"push": "关", "boss": "次", "medal": "抽"}.get(self.play_mode.get(), "局")
        self.count_label = f"已完成 · {unit}"
        self.draw_header()

    def on_play_mode(self):
        pm = self.play_mode.get()
        self.update_count_label()
        if hasattr(self, "btn_start"):
            self.btn_start.set_text({"boss": "开始略过", "medal": "开始交换"}.get(pm, "出击"))
        hints = {
            "repeat": "停在关卡的「出击准备」或奖励页开始，一直刷同一关（奖励页点「再次出击」）。",
            "push": "在选关界面开始。打完回选关，自动找头上有 NEXT 的关卡继续打；没 NEXT 或没打过就停。",
            "boss": "在「Boss战斗」列表开始。略过 → >> 拉满 → 执行；稀有 Boss 出现先略过一次，再回原 Boss。",
            "medal": "在「奖章机体补给」画面开始。奖池抽空弹窗时自动勾选并重置报酬，然后继续抽。",
        }
        if pm in ("repeat", "push"):
            self.stage_hint.configure(text=hints[pm])
        if pm in ("boss", "medal"):
            self.event_hint.configure(text=hints[pm])
            self.boss_row.pack_forget()
            self.medal_row.pack_forget()
            (self.boss_row if pm == "boss" else self.medal_row).pack(fill="x", pady=(10, 0))
        self.on_medal_mode()
        self.wrap_hints()

    def wrap_hints(self, event=None):
        width = max(200, self.page_box.winfo_width() - 32)
        self.stage_hint.configure(wraplength=width)
        self.event_hint.configure(wraplength=width)

    def show_medal_row(self):
        self.on_play_mode()

    def on_medal_mode(self):
        self.medal_spin.configure(state="normal" if self.medal_mode.get() == "count" else "disabled")

    # ---- 线程安全的日志 ----
    def log(self, msg):
        self.q.put(("log", time.strftime("[%H:%M:%S] ") + msg))

    def pump(self):
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == "log":
                    stamp, msg = val[:11], val[11:]
                    if any(k in msg for k in ("停止", "失败", "出错", "没反应", "找不到", "没打过", "认不出", "被关掉")):
                        tag = "warn"
                    elif "完成" in msg:
                        tag = "done"
                    elif msg.startswith("点击") or msg.startswith("  "):
                        tag = "click"
                    else:
                        tag = "info"
                    self.text.configure(state="normal")
                    self.text.insert("end", stamp, "time")
                    self.text.insert("end", msg + "\n", tag)
                    self.text.see("end")
                    self.text.configure(state="disabled")
                elif kind == "count":
                    self.count_value = val
                    self.draw_header()
                elif kind == "done":
                    self.set_running(False)
                elif kind == "devices":
                    self.device["values"] = val
                    if val and self.device.get() not in val:
                        self.device.set(val[0])
                    self.update_conn_label()
                elif kind == "image":
                    self.show_image(*val)
                elif kind == "update":
                    updates.finish(*val)
                    if updates.installing and not updates.busy:
                        return
                elif kind == "error":
                    messagebox.showerror(APP_NAME, val)
        except queue.Empty:
            pass
        self.root.after(100, self.pump)

    def on_mode(self):
        self.show_mode_row()
        if self.mode.get() == "window":
            self.refresh_windows()

    def scan_devices(self):
        if updates.installing:
            return
        if self.scan_thread and self.scan_thread.is_alive():
            return
        if self.worker and self.worker.is_alive():
            self.log("请等当前任务结束后再扫描模拟器。")
            return

        def job():
            try:
                self.log("正在扫描模拟器……")
                devs = AdbDevice.scan(self.log)
                self.q.put(("devices", devs))
                self.log("找到设备：" + "、".join(devs) if devs else
                         "没找到模拟器。请确认模拟器已启动，并在模拟器设置里打开 ADB 调试/Root 后再点「扫描」。")
            except Exception as e:
                self.log(f"扫描失败：{e}")
        self.scan_thread = threading.Thread(target=job, daemon=True)
        self.scan_thread.start()

    def refresh_windows(self):
        wins = WindowDevice.list_windows()
        self.window["values"] = wins
        hint = [w for w in wins if any(k in w for k in ("MuMu", "雷电", "高达", "GUNDAM", "G世纪", "GGENERATION"))]
        if hint and not self.window.get():
            self.window.set(hint[0])

    def save_cfg(self):
        try:
            self.cfg.update(mode=self.mode.get(), device=self.device.get().strip(),
                            window=self.window.get().strip(), max_runs=int(self.max_runs.get()),
                            threshold=float(self.threshold.get()), idle_minutes=int(self.idle.get()),
                            auto_on=bool(self.auto_on.get()), play_mode=self.play_mode.get(),
                            medal_mode=self.medal_mode.get(), medal_count=int(self.medal_count.get()), speed_on=bool(self.speed_on.get()))
            with open(CONFIG_PATH, "w", encoding="utf-8") as fp:
                json.dump(self.cfg, fp, ensure_ascii=False, indent=2)
        except Exception as e:
            self.log(f"设置有误：{e}")
            return False
        return True

    def job_config(self):
        if updates.installing:
            return
        if self.worker and self.worker.is_alive():
            return None
        if self.mode.get() == "adb" and self.scan_thread and self.scan_thread.is_alive():
            self.log("正在扫描模拟器，请等扫描结束后再试。")
            return None
        return self.cfg.copy() if self.save_cfg() else None

    def make_device(self, cfg):
        if cfg["mode"] == "adb":
            if not cfg["device"]:
                raise RuntimeError("还没选设备，先点「扫描」。")
            return AdbDevice(cfg["device"])
        return WindowDevice(cfg["window"])

    def set_running(self, running):
        self.btn_start.set_enabled(not running)
        self.btn_test.set_enabled(not running)
        self.btn_stop.set_enabled(running)
        self.state, self.status_text = ("run", "作战中") if running else ("idle", "待机")
        self.draw_header()

    # ---- 测试识别 ----
    def test(self):
        cfg = self.job_config()
        if cfg is None:
            return
        self.btn_start.set_enabled(False)
        self.btn_test.set_enabled(False)

        def job():
            try:
                dev = self.make_device(cfg)
                img = dev.screenshot()
                m = Matcher(cfg["threshold"], cfg["play_mode"])
                rows = m.scores(img, full=True)
                vis = img.copy()
                self.log(f"截图 {img.shape[1]}x{img.shape[0]}，阈值 {m.threshold}")
                found = False
                for name, action, val, x, y, w, h, s in sorted(rows, key=lambda r: -r[2]):
                    ok = val >= m.threshold
                    found |= ok
                    self.log(f"  {name}：{val:.2f} {'✔ 识别到' if ok else ''}")
                    if ok:
                        p1, p2 = (int(x - w / 2), int(y - h / 2)), (int(x + w / 2), int(y + h / 2))
                        cv2.rectangle(vis, p1, p2, (0, 255, 0), 4)
                prep = [r for r in rows if r[0] == "出击准备" and r[2] >= m.threshold]
                if prep:
                    m.scale = prep[0][7]
                    val, nx, ny = m.find_next_marker(img)
                    if val >= 0.8:
                        g = m.game_scale()
                        self.log(f"  选关界面 NEXT 标记：{val:.2f} ✔（推关模式会点它下面那关）")
                        cv2.rectangle(vis, (int(nx - 50 * g), int(ny - 25 * g)), (int(nx + 50 * g), int(ny + 25 * g)), (0, 255, 0), 4)
                        (_, _), (px, py), _ = m.locate_next_stage(img, nx, ny)
                        cv2.circle(vis, (int(px), int(py)), int(30 * g), (0, 255, 0), 4)
                    else:
                        self.log(f"  选关界面 NEXT 标记：{val:.2f}（当前画面没看到，推关时会左右滑动去找）")
                anchor = [r for r in rows if r[2] >= m.threshold]
                if anchor and m.scale is None:
                    m.scale = max(anchor, key=lambda r: r[2])[7]
                mval, ax, ay = m.find_battle_menu(img) if m.scale else (0, 0, 0)
                if mval >= 0.85:
                    g = m.game_scale()
                    self.log(f"  右上角「☰」菜单键：{mval:.2f} ✔（战斗/开场画面）")
                    for tn in TOGGLES:
                        cx, cy = toggle_pos((ax, ay), g, tn)
                        on, ratio = toggle_is_on(img, cx, cy, g)
                        state = "找不到" if on is None else ("已开启" if on else "没开")
                        self.log(f"  右上角「{tn}」：{state}（亮色占比 {ratio:.0%}）")
                        bw, bh = TOGGLE_BOX[0] * g / 2, TOGGLE_BOX[1] * g / 2
                        cv2.rectangle(vis, (int(cx - bw), int(cy - bh)), (int(cx + bw), int(cy + bh)),
                                      (0, 255, 0) if on else (0, 0, 255), 4)
                if not found:
                    self.log("  当前画面一个按钮都没认出来。如果画面上明明有按钮，把阈值调低一点再试。")
                self.q.put(("image", (vis, "测试识别结果（绿框 = 识别到 / 已开启，红框 = 没开）")))
            except Exception as e:
                self.log(f"测试失败：{e}")
            finally:
                self.q.put(("done", None))
        self.worker = threading.Thread(target=job, daemon=True)
        self.worker.start()

    def show_image(self, img, title):
        top = tk.Toplevel(self.root)
        top.title(title)
        top.configure(bg=C["bg"])
        h, w = img.shape[:2]
        k = min(960 / w, 540 / h, 1.0)
        small = cv2.resize(img, (int(w * k), int(h * k)), interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode(".png", small)
        photo = tk.PhotoImage(data=base64.b64encode(buf.tobytes()))
        lbl = tk.Label(top, image=photo, bg=C["bg"], bd=0)
        lbl.image = photo
        lbl.pack(padx=10, pady=10)

    # ---- 开始 / 停止 ----
    def start(self):
        cfg = self.job_config()
        if cfg is None:
            return
        self.stop_event.clear()
        self.set_running(True)
        self.q.put(("count", 0))

        def job():
            try:
                dev = self.make_device(cfg)
                runs = cfg["max_runs"]
                if cfg["play_mode"] == "medal":
                    runs = cfg["medal_count"] if cfg["medal_mode"] == "count" else 0
                bot = Bot(dev, Matcher(cfg["threshold"], cfg["play_mode"]), runs,
                          cfg["idle_minutes"], self.log,
                          lambda n: self.q.put(("count", n)), self.stop_event,
                          [n for n, on in (("AUTO", cfg["auto_on"]), ("加速", cfg["speed_on"])) if on],
                          cfg["play_mode"])
                bot.run()
            except Exception as e:
                self.log(f"出错停止：{e}")
            finally:
                self.q.put(("done", None))
        self.worker = threading.Thread(target=job, daemon=True)
        self.worker.start()

    def stop(self):
        self.stop_event.set()
        self.state, self.status_text = "stop", "正在停止"
        self.draw_header()

    def on_close(self):
        self.stop_event.set()
        self.save_cfg()
        self.root.withdraw()                 # 先把窗口藏起来，收尾时不会显得卡住
        try:
            for t in (self.worker, self.scan_thread):
                if t and t.is_alive():
                    t.join(timeout=8)        # 等刷关/扫描线程停下，免得收尾后它又把 adb 拉起来
        except Exception:
            pass
        try:
            shutdown_adb()
        finally:
            self.root.destroy()


def main():
    try:
        ensure_templates()
    except Exception:
        pass
    root = tk.Tk()
    setup_style(root)
    ui = App(root)
    updates.attach(ui)
    root.update_idletasks()
    ready()
    root.mainloop()


if __name__ == "__main__":
    main()
