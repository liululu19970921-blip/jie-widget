# -*- coding: utf-8 -*-
"""
节 —— 节假日倒计时桌面挂件（Windows 原生）
版本：V1.0.0

版式：竖长「符箓」式
    符头  —— 今日日期 / 星期
    主体  —— 节日名竖排大字 + 天数 + 时分秒
    符胆  —— 印章（候 / 休 / 班）
    符脚  —— 假期说明、农历、节气

特性
- 逐像素透明（UpdateLayeredWindow + 预乘 alpha），无杂边
- 只停留在桌面层：始终置于 Z 序最底部，被其他窗口覆盖，不会压在任何窗口之上
- 不出现在任务栏和 Alt+Tab
- 默认「锁定」：鼠标点击与拖动全部穿透，无法被随意移动
- Ctrl + Alt + H 切换锁定 / 解锁；解锁后可拖动位置，Esc 退出
- 多彩渐变 + 流光：文字与线条用循环渐变填充，颜色持续缓慢流动
- 每个节日使用专属艺术字体与专属配色（均为 OFL 开源字体）
- 开机自启：注册表 Run 项

依赖：Pillow、cnlunar（仅开发环境需要，成品 exe 已内置）
"""
import ctypes
import datetime
import json
import math
import os
import random
import sys
import threading
import time
import urllib.request
from ctypes import wintypes
from email.utils import parsedate_to_datetime

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

try:
    from cnlunar import Lunar
except Exception:      # 缺少农历库时降级为仅公历
    Lunar = None

# ---------- 可选天气层（实时天气 + 特效） ----------
# 默认联网按本机位置拉取真实天气并自动切换特效；本地参数可手动覆盖。
# 资源/模块缺失、天气未知或断网超时都退回原样，不影响倒计时等既有功能。
try:
    from weather_layer import WeatherLayer, make_mask
except Exception:
    WeatherLayer = None
    make_mask = None
try:
    import weather_net
except Exception:
    weather_net = None

WEATHER_TEST_FILE = os.path.expanduser("~/.holiday_countdown_weather.json")
WEATHER_OFF = {"", "off", "none", "关闭", "关"}
WEATHER_AUTO = {"auto", "自动"}

# ---------- 节假日数据（国务院办公厅 国办发明电〔2026〕10 号） ----------
# start / end 为放假起止日期；work 为调休上班日
HOLIDAYS = [
    {"name": "元旦", "year": 2027, "start": "2027-01-01", "end": "2027-01-03", "work": []},
    {"name": "春节", "year": 2027, "start": "2027-02-05", "end": "2027-02-13", "work": ["2027-01-31", "2027-02-14"]},
    {"name": "清明节", "year": 2027, "start": "2027-04-03", "end": "2027-04-05", "work": []},
    {"name": "劳动节", "year": 2027, "start": "2027-05-01", "end": "2027-05-05", "work": ["2027-05-08"]},
    {"name": "端午节", "year": 2027, "start": "2027-06-09", "end": "2027-06-09", "work": []},
    {"name": "中秋节", "year": 2027, "start": "2027-09-15", "end": "2027-09-15", "work": []},
    {"name": "国庆节", "year": 2027, "start": "2027-10-01", "end": "2027-10-07", "work": ["2027-09-26", "2027-10-09"]},
    # 2028 年安排尚未公布，按惯例以元旦占位，仅用于兜底
    {"name": "元旦", "year": 2028, "start": "2028-01-01", "end": "2028-01-01", "work": []},
]
WEEKDAY = "一二三四五六日"

# ---------- 节日专属字体与配色 ----------
# 字体全部为 SIL OFL 1.1 开源字体，可免费商用
# stops 为循环渐变色（首尾相接），流光沿水平方向缓慢流动
STYLE = {
    "元旦":   {"font": "ZCOOLKuaiLe.ttf",
               "stops": [(255, 94, 126), (255, 179, 71), (214, 108, 255)]},
    "春节":   {"font": "MaShanZheng.ttf",
               "stops": [(255, 59, 48), (255, 205, 60), (255, 96, 64)]},
    "清明节": {"font": "ZCOOLXiaoWei.ttf",
               "stops": [(46, 204, 150), (176, 232, 130), (72, 198, 226)]},
    "劳动节": {"font": "ZCOOLQingKeHuangYou.ttf",
               "stops": [(255, 132, 54), (255, 208, 64), (255, 96, 96)]},
    "端午节": {"font": "LongCang.ttf",
               "stops": [(0, 196, 170), (126, 218, 142), (72, 168, 232)]},
    "中秋节": {"font": "ZhiMangXing.ttf",
               "stops": [(255, 198, 72), (255, 134, 92), (255, 168, 150)]},
    "国庆节": {"font": "SmileySans-Oblique.ttf",
               "stops": [(255, 45, 85), (255, 198, 58), (255, 92, 60)]},
}
DEFAULT_STYLE = {"font": "ZCOOLXiaoWei.ttf",
                 "stops": [(124, 140, 255), (79, 209, 197), (190, 120, 255)]}

# 农历传统节日白名单（过滤掉生僻的宗教节日）
LUNAR_FESTIVALS = {
    "春节", "除夕", "元宵节", "龙抬头", "上巳节", "端午节", "七夕", "中秋节",
    "重阳节", "寒衣节", "下元节", "腊八节", "小年", "清明节", "寒食节",
}

# ---------- 联网校准：时间 / 放假安排 ----------
# 时间取 HTTP 响应头 Date（UTC），再按本机时区换算为「当前地址的时间」。
TIME_SERVERS = (
    "https://www.baidu.com",
    "https://www.qq.com",
    "https://www.aliyun.com",
)
# 放假安排数据源：GitHub 上的 holiday-cn（逐条日期 + 是否放假），原始出处为国务院办公厅
HOLIDAY_URL = "https://raw.githubusercontent.com/NateScarlet/holiday-cn/master/{year}.json"
SYNC_CACHE = os.path.join(os.path.expanduser("~"), ".holiday_countdown_sync.json")

_TIME_OFFSET = 0.0          # 网络时间 - 系统时间（秒）
_TIME_SOURCE = "system"
_TIME_HOUR_KEY = None
_HOLIDAY_ATTEMPT = None     # 最近一次成功拉取的日期（yyyy-mm-dd）
_SYNC_NOTES = []


def _note(text):
    _SYNC_NOTES.append(datetime.datetime.now().strftime("%H:%M:%S") + " " + text)
    del _SYNC_NOTES[:-40]


def app_now():
    """校准后的当前时间；无网络时等价于系统时间。"""
    return datetime.datetime.fromtimestamp(time.time() + _TIME_OFFSET)


def _http_get(url, timeout=6, limit=2_000_000):
    req = urllib.request.Request(
        url, headers={"User-Agent": "Mozilla/5.0 (HolidayCountdown)"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.headers, r.read(limit)


def sync_clock():
    """从网络时间服务器的 Date 头校准时钟；失败则回退系统时间。"""
    global _TIME_OFFSET, _TIME_SOURCE
    before = time.time()
    for url in TIME_SERVERS:
        try:
            hdr, _ = _http_get(url, timeout=4)
            raw = hdr.get("Date")
            if not raw:
                continue
            dt = parsedate_to_datetime(raw)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=datetime.timezone.utc)
            ts = dt.timestamp()
            if not (1577836800 < ts < 4102444800):     # 2020 ~ 2100，防异常响应
                continue
            after = time.time()
            _TIME_OFFSET = ts - (before + after) / 2.0
            _TIME_SOURCE = url
            _note(f"校时成功 {url} 偏移 {_TIME_OFFSET:+.2f}s")
            return True
        except Exception as exc:
            _note(f"校时失败 {url}: {type(exc).__name__}")
    _TIME_SOURCE = "system"
    _note("无网络，使用系统时间")
    return False


def _parse_holiday_json(data):
    """把 holiday-cn 的逐日数据整理成 {name,year,start,end,work} 列表。"""
    offs, works = [], []
    for item in data.get("days") or []:
        ds, name = item.get("date"), item.get("name")
        if not ds or not name:
            continue
        try:
            day = datetime.date.fromisoformat(ds)
        except Exception:
            continue
        (offs if item.get("isOffDay") else works).append((day, ds, name))

    offs.sort()
    groups = []
    for day, ds, name in offs:
        if (groups and groups[-1]["name"] == name
                and groups[-1]["_end"] + datetime.timedelta(days=1) == day):
            groups[-1]["_end"], groups[-1]["end"] = day, ds
        else:
            groups.append({"name": name, "year": day.year, "start": ds, "end": ds,
                           "work": [], "_start": day, "_end": day})

    for day, ds, name in works:
        cands = [g for g in groups if g["name"] == name]
        if not cands:
            continue
        g = min(cands, key=lambda g: min(abs((g["_start"] - day).days),
                                         abs((g["_end"] - day).days)))
        g["work"].append(ds)

    for g in groups:
        g.pop("_start", None)
        g.pop("_end", None)
    return groups


def _save_holiday_cache(holidays):
    tmp = SYNC_CACHE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"fetched": app_now().isoformat(timespec="seconds"),
                   "holidays": holidays}, f, ensure_ascii=False)
    os.replace(tmp, SYNC_CACHE)


def _load_holiday_cache():
    """启动时先用缓存渲染，不必等网络返回。"""
    global HOLIDAYS, _HOLIDAY_ATTEMPT
    try:
        with open(SYNC_CACHE, encoding="utf-8") as f:
            data = json.load(f)
        hs = data.get("holidays") or []
        if all(isinstance(h, dict) and all(k in h for k in
               ("name", "year", "start", "end", "work")) for h in hs):
            HOLIDAYS = hs
            _HOLIDAY_ATTEMPT = str(data.get("fetched", ""))[:10] or None
            _note(f"读取放假缓存 {_HOLIDAY_ATTEMPT}（{len(hs)} 项）")
    except Exception:
        pass


def fetch_holidays():
    """拉取本年与下一年放假安排；失败时保留已有数据。"""
    global HOLIDAYS
    year = app_now().year
    got, years_ok = [], set()
    for yr in (year, year + 1):
        for attempt in range(2):              # 网络抖动时重试一次
            try:
                _, body = _http_get(HOLIDAY_URL.format(year=yr), timeout=8)
                data = json.loads(body.decode("utf-8"))
                if int(data.get("year", yr)) != yr:
                    raise ValueError("year mismatch")
                got.extend(_parse_holiday_json(data))
                years_ok.add(yr)
                break
            except Exception as exc:
                _note(f"拉取 {yr} 年安排失败(第{attempt + 1}次): {type(exc).__name__}")
    if not years_ok:
        return False
    # 未成功拉取的年份沿用旧数据，避免倒计时出现空档
    got.extend(h for h in HOLIDAYS if h.get("year") not in years_ok)
    seen, merged = set(), []
    for h in sorted(got, key=lambda x: x["start"]):
        key = (h["name"], h["start"], h["end"])
        if key in seen:
            continue
        seen.add(key)
        merged.append({k: h[k] for k in ("name", "year", "start", "end", "work")})
    if not merged:
        return False
    HOLIDAYS = merged
    try:
        _save_holiday_cache(merged)
    except Exception as exc:
        _note(f"缓存写入失败: {type(exc).__name__}")
    _note(f"放假安排已更新：{'/'.join(str(y) for y in sorted(years_ok))}，共 {len(merged)} 项")
    return len(years_ok) == 2   # 只成功一年时保留任务，下个整点/分钟继续补拉


_load_holiday_cache()

# ---------- 字体 ----------
def _res_dir():
    """字体资源目录：打包后位于 sys._MEIPASS。"""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    for d in (os.path.join(base, "fonts_sub"), os.path.join(base, "fonts"),
              os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts_sub")):
        if os.path.isdir(d):
            return d
    return base


FONT_DIR = _res_dir()


def _asset(name):
    """打包内 / 源码旁的素材路径。"""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    for p in (os.path.join(base, name),
              os.path.join(os.path.dirname(os.path.abspath(__file__)), name)):
        if os.path.exists(p):
            return p
    return None
SYS_CN = [r"C:\Windows\Fonts\HarmonyOS_Sans_SC_Medium.ttf",
          r"C:\Windows\Fonts\HarmonyOS_Sans_SC_Regular.ttf",
          r"C:\Windows\Fonts\msyh.ttc"]
SYS_CN_BOLD = [r"C:\Windows\Fonts\HarmonyOS_Sans_SC_Bold.ttf",
               r"C:\Windows\Fonts\msyhbd.ttc"]
SYS_NUM = [r"C:\Windows\Fonts\DINNextLTPro-Bold.ttf",
           r"C:\Windows\Fonts\msyhbd.ttc"]
SYS_NUM_LIGHT = [r"C:\Windows\Fonts\DINNextLTPro-Medium.ttf",
                 r"C:\Windows\Fonts\HarmonyOS_Sans_SC_Medium.ttf",
                 r"C:\Windows\Fonts\msyh.ttc"]

APP_NAME = "节"
APP_VERSION = "V1.0.0"
CONFIG = os.path.join(os.path.expanduser("~"), ".holiday_countdown.json")
ZODIAC = "鼠牛虎兔龙蛇马羊猴鸡狗猪"
ZODIAC_ICONS = "zodiac_icons.png"

# ---------- 版式（设计单位，实际像素 = 单位 × k） ----------
DESIGN_W = 232
DESIGN_H = 592
SIZE_SCALE = 0.8             # 整体缩小三分之一后再放大 20%（= 原尺寸的 4/5）
SUPERSAMPLE = 2          # 超采样倍率：内部按 2× 渲染再缩回物理尺寸，提升文字/线条细腻度
MARGIN_X = 11            # 纸符四周留给外发光 / 角标 / 光点的余量
MARGIN_Y = 11

# ---------- 流光参数 ----------
FLOW_PERIOD = 16.0     # 渐变完整循环一次所需秒数（越大越慢）
FLOW_FPS = 30          # 流光刷新帧率
FLOW_SPAN = 2.4        # 一个循环跨越多少倍挂件宽度（越大同时可见的颜色越少、越含蓄）
GLASS_ALPHA = 0.60     # 毛玻璃底的不透明度（越小越透）
SPARK_N = 10           # 飘散光点数量
BREEZE_AMP = 4.8       # 微风：底部最大摆幅（设计单位 × k）
BREEZE_STRIPS = 20     # 风摆分段数
BREEZE_PERIOD = 2.7    # 主摆周期（秒）
BREEZE_SWAY = 5.0      # 缓慢整体摇曳周期（秒）

# ---------- Win32 ----------
user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WS_POPUP = 0x80000000
WS_EX_LAYERED = 0x00080000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TRANSPARENT = 0x00000020
GWL_EXSTYLE = -20
ULW_ALPHA = 0x02
AC_SRC_OVER = 0x00
AC_SRC_ALPHA = 0x01
DIB_RGB_COLORS = 0
SWP_NOSIZE = 0x0001
SWP_NOACTIVATE = 0x0010
SWP_NOZORDER = 0x0004
WM_DESTROY = 0x0002
WM_TIMER = 0x0113
WM_HOTKEY = 0x0312
WM_KEYDOWN = 0x0100
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_MOUSEMOVE = 0x0200
WM_DISPLAYCHANGE = 0x007E
WM_WINDOWPOSCHANGING = 0x0046
VK_ESCAPE = 0x1B
MOD_ALT, MOD_CONTROL, MOD_NOREPEAT = 0x1, 0x2, 0x4000
HOTKEY_ID = 0xA11
TIMER_ID = 1
FLOW_TIMER_ID = 2

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT,
                             wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT), ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HANDLE), ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HANDLE), ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR), ("hIconSm", wintypes.HANDLE),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
                ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte)]


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class SIZE(ctypes.Structure):
    _fields_ = [("cx", ctypes.c_long), ("cy", ctypes.c_long)]


class WINDOWPOS(ctypes.Structure):
    _fields_ = [("hwnd", wintypes.HWND), ("hwndInsertAfter", wintypes.HWND),
                ("x", ctypes.c_int), ("y", ctypes.c_int), ("cx", ctypes.c_int),
                ("cy", ctypes.c_int), ("flags", wintypes.UINT)]


user32.DefWindowProcW.restype = LRESULT
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT,
                                  wintypes.WPARAM, wintypes.LPARAM]
user32.CreateWindowExW.restype = wintypes.HWND
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
user32.LoadCursorW.restype = wintypes.HANDLE
user32.LoadCursorW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.GetWindowLongW.restype = ctypes.c_long
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetWindowLongW.restype = ctypes.c_long
user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
user32.SetWindowPos.restype = wintypes.BOOL
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                wintypes.UINT]
user32.UpdateLayeredWindow.restype = wintypes.BOOL
user32.UpdateLayeredWindow.argtypes = [
    wintypes.HWND, wintypes.HDC, ctypes.POINTER(POINT), ctypes.POINTER(SIZE),
    wintypes.HDC, ctypes.POINTER(POINT), wintypes.DWORD,
    ctypes.POINTER(BLENDFUNCTION), wintypes.DWORD]
user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int,
                                  wintypes.UINT, wintypes.UINT]
user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetTimer.argtypes = [wintypes.HWND, ctypes.c_uint, wintypes.UINT,
                            ctypes.c_void_p]
user32.KillTimer.argtypes = [wintypes.HWND, ctypes.c_uint]
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetCapture.restype = wintypes.HWND
user32.SetCapture.argtypes = [wintypes.HWND]
user32.ReleaseCapture.argtypes = []
user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
user32.DestroyWindow.argtypes = [wintypes.HWND]
user32.PostQuitMessage.argtypes = [ctypes.c_int]
user32.SystemParametersInfoW.argtypes = [wintypes.UINT, wintypes.UINT,
                                         wintypes.LPVOID, wintypes.UINT]
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetDC.restype = wintypes.HDC
user32.GetDC.argtypes = [wintypes.HWND]
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND,
                               wintypes.UINT, wintypes.UINT]
user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]

gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateDIBSection.restype = wintypes.HBITMAP
gdi32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.POINTER(BITMAPINFO),
                                   ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p),
                                   wintypes.HANDLE, wintypes.DWORD]
gdi32.SelectObject.restype = wintypes.HANDLE
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HANDLE]
gdi32.BitBlt.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                         ctypes.c_int, wintypes.HDC, ctypes.c_int, ctypes.c_int,
                         wintypes.DWORD]
gdi32.GetDeviceCaps.restype = ctypes.c_int
gdi32.GetDeviceCaps.argtypes = [wintypes.HDC, ctypes.c_int]
gdi32.DeleteObject.argtypes = [wintypes.HANDLE]
gdi32.DeleteDC.argtypes = [wintypes.HDC]

kernel32.GetModuleHandleW.restype = wintypes.HMODULE
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]

HWND_BOTTOM = ctypes.c_void_p(1)      # Z 序最底部：只在桌面层可见
HWND_TOPMOST = ctypes.c_void_p(-1)


# ---------- 日期逻辑 ----------
def d(s):
    return datetime.date.fromisoformat(s)


def next_holiday(today):
    """返回 (节日, 状态, 天数)。状态: before / during"""
    for h in HOLIDAYS:
        s, e = d(h["start"]), d(h["end"])
        if today < s:
            return h, "before", (s - today).days
        if s <= today <= e:
            return h, "during", (e - today).days
    return None, "none", 0


def is_workday(today):
    for h in HOLIDAYS:
        if today.isoformat() in h["work"]:
            return h["name"]
    return None


def split_delta(target, now):
    """返回距离 target 的 (天, 时, 分, 秒)。"""
    total = max(0, int((target - now).total_seconds()))
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, seconds = divmod(rem, 60)
    return days, hours, minutes, seconds


def lunar_info(now):
    """返回 (农历日期, 干支生肖年, 节气说明, 传统节日)。无农历库时返回 None。"""
    if Lunar is None:
        return None
    try:
        l = Lunar(now.replace(microsecond=0))
    except Exception:
        return None
    try:
        month = l.lunarMonthCn or ""
        if month and month[-1] in "大小":
            month = month[:-1]
        if l.isLunarLeapMonth:
            month = "闰" + month
        lunar_date = f"农历{month}{l.lunarDayCn}"
        year = f"{l.year8Char}{l.chineseYearZodiac}年"
    except Exception:
        return None

    # 节气：当天是节气则直接显示，否则显示距离下一个节气还有几天
    term = ""
    try:
        today_term = l.todaySolarTerms
        if today_term and today_term != "无":
            term = f"今日{today_term}"
        else:
            nt, (tm, td) = l.nextSolarTerm, l.nextSolarTermDate
            ty = l.nextSolarTermYear or now.year
            delta = (datetime.date(ty, tm, td) - now.date()).days
            term = f"距{nt} {delta} 天" if delta > 0 else f"今日{today_term}"
    except Exception:
        pass

    # 传统节日
    fest = ""
    try:
        for src in (l.get_legalHolidays(), l.get_otherLunarHolidays()):
            for name in (src or "").replace("，", " ").split():
                if name in LUNAR_FESTIVALS:
                    fest = name
                    break
            if fest:
                break
    except Exception:
        pass
    if not fest:
        # 除夕：腊月的最后一天（次日即正月初一）
        try:
            nxt = Lunar((now + datetime.timedelta(days=1)).replace(microsecond=0))
            if l.lunarMonth == 12 and nxt.lunarMonth == 1 and nxt.lunarDay == 1:
                fest = "除夕"
        except Exception:
            pass
    return lunar_date, year, term, fest


# ---------- 挂件 ----------
class Widget:
    def __init__(self):
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass

        hdc = user32.GetDC(None)
        dpi = gdi32.GetDeviceCaps(hdc, 88) / 96.0            # LOGPIXELSX
        user32.ReleaseDC(None, hdc)
        # 整体缩小三分之一：按「窗口总高」折算，保证缩放后正好是原来的 2/3
        pk = max(0.5, dpi * SIZE_SCALE * DESIGN_H / (DESIGN_H + 2 * MARGIN_Y))
        # 物理尺寸：窗口、DIB、壁纸裁剪、位置都用它；渲染在 SUPERSAMPLE× 下进行再缩回
        self.pk = pk
        self.pw = int(round((DESIGN_W + 2 * MARGIN_X) * pk))
        self.ph = int(round((DESIGN_H + 2 * MARGIN_Y) * pk))
        self.k = pk * SUPERSAMPLE
        k = self.k
        self.ox = int(round(MARGIN_X * k))          # 纸符左上角相对窗口的偏移
        self.oy = int(round(MARGIN_Y * k))
        self.W = int(round((DESIGN_W + 2 * MARGIN_X) * k))
        self.H = int(round((DESIGN_H + 2 * MARGIN_Y) * k))

        self.f_date = self._font(self._b("BarlowCondensed-SemiBold.ttf", SYS_NUM), 17 * k)
        self.f_week = self._font(SYS_CN, 11 * k)
        self.f_cap = self._font(SYS_CN, 11.5 * k)
        self.f_num = self._font(self._b("BarlowCondensed-SemiBold.ttf", SYS_NUM), 74 * k)
        self.f_unit = self._font(SYS_CN_BOLD, 22 * k)
        self.f_time = self._font(self._b("BarlowCondensed-Medium.ttf", SYS_NUM_LIGHT), 23 * k)
        self.f_tunit = self._font(SYS_CN, 12 * k)
        self.f_info = self._font(SYS_CN, 11.5 * k)
        self.f_lunar = self._font(SYS_CN, 11 * k)
        self.f_seal = self._font(SYS_CN_BOLD, 18 * k)
        self.f_tip = self._font(SYS_CN, 10 * k)
        self._art_cache = {}
        self._flow_cache = {}

        self.locked = True
        self.hotkey_ok = False
        self.dark_bg = True
        self.debug = os.environ.get("HC_DEBUG")
        # 调试用：HC_FORCE_TOP=1 时临时置顶，方便截图检查渲染效果
        self.force_top = bool(os.environ.get("HC_FORCE_TOP"))
        # 调试用：HC_PREVIEW=2027-02-01 可预览指定日期下的渲染
        self.preview = os.environ.get("HC_PREVIEW")
        self._drag = None
        self._tick = 0
        self._dib = None
        self._bits = None
        self._memdc = None
        self._under = None         # 静态底层（毛玻璃 / 描边 / 投影 / 次要文字）
        self._ink = []             # 需要套流光渐变的蒙版列表
        self._stops = DEFAULT_STYLE["stops"]
        self._flow_t0 = time.time()          # 动画相位用系统单调时钟，不受校时跳变影响
        self._glass = None         # 毛玻璃底（按窗口位置缓存）
        self._glass_key = None
        self._wp = None            # 壁纸原图缓存
        self._wp_key = None
        self._deco = None          # 手绘边框相关蒙版缓存
        self._deco_key = None
        self._active_now = None    # 当前渲染所用时间（预览模式下为指定日期）
        self._sync_stop = threading.Event()

        # 天气层：只解码当前选中的一种；资源缺失或未知天气时保持原样
        self.weather = None
        if WeatherLayer is not None:
            folder = None
            if getattr(sys, "frozen", False):
                ext = os.path.join(os.path.dirname(sys.executable), "weather_layers")
                if os.path.isdir(ext):
                    folder = ext          # 外置资源优先（目录版）
            self.weather = WeatherLayer(folder=folder)
        self.weather_mask = None
        self._weather_req = None   # 上次读到的测试参数（含关闭标记）
        self._sync_weather()

        self._create_window()
        self._create_dib()
        self._apply_style()
        self.hotkey_ok = bool(user32.RegisterHotKey(
            self.hwnd, HOTKEY_ID, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, 0x48))  # H
        user32.SetTimer(self.hwnd, TIMER_ID, 1000, None)
        user32.SetTimer(self.hwnd, FLOW_TIMER_ID, int(1000 / FLOW_FPS), None)
        self.dark_bg = self._detect_bg()
        self.render()
        threading.Thread(target=self._sync_worker, daemon=True,
                         name="hc-sync").start()

    # ---------- 天气层（实时天气 + 手动覆盖） ----------
    def _sync_weather(self):
        """决定当前天气：手动参数优先，否则用联网拉到的真实天气。

        优先级：环境变量 HC_WEATHER > 本地参数文件 > 联网自动天气。
        参数文件写 off 关闭特效；写 auto 或不存在则用自动天气。
        select 内部比较 key，重复调用无副作用。
        """
        if self.weather is None:
            return
        mode = None       # None=自动 / "off" / 手动天气名
        # 1) 环境变量最高优先
        val = os.environ.get("HC_WEATHER")
        if val is None:
            # 2) 本地参数文件
            try:
                with open(WEATHER_TEST_FILE, "r", encoding="utf-8") as f:
                    val = f.read().strip()
            except Exception:
                val = None
        if val is not None:
            val = str(val).strip()
            low = val.lower()
            if low in WEATHER_OFF:
                mode = "off"
            elif low in WEATHER_AUTO:
                mode = None
            else:
                mode = val
        # 3) 计算目标天气
        if mode == "off":
            req = None
        elif mode is not None:
            req = mode
        else:
            req = weather_net.auto_weather() if weather_net is not None else None
        if req == self._weather_req:
            return
        self._weather_req = req
        self.weather.select(req)

    # ---------- 后台校准 ----------
    def _sync_worker(self):
        """整点校时；每天 9 点后拉取放假安排；每 30 分钟拉取真实天气。全程不阻塞界面。"""
        global _TIME_HOUR_KEY, _HOLIDAY_ATTEMPT
        while True:
            t = app_now()
            hour_key = (t.year, t.timetuple().tm_yday, t.hour)
            if hour_key != _TIME_HOUR_KEY:
                sync_clock()
                _TIME_HOUR_KEY = hour_key
            t = app_now()
            if (_HOLIDAY_ATTEMPT != t.date().isoformat()
                    and (t.hour >= 9 or not _HOLIDAY_ATTEMPT)):
                if fetch_holidays():
                    _HOLIDAY_ATTEMPT = t.date().isoformat()
            # 天气：30 分钟一次，失败沿用缓存，超时由 auto_weather() 退回无特效
            if weather_net is not None and weather_net.should_fetch():
                try:
                    weather_net.fetch_weather()
                    _note(f"天气拉取成功 {weather_net.auto_weather()}")
                except Exception as exc:
                    _note(f"天气拉取失败 {type(exc).__name__}")
            if self._sync_stop.wait(60):
                return

    # ---------- 资源 ----------
    def _b(self, name, fallback):
        """打包字体优先，缺失时回退系统字体。"""
        p = os.path.join(FONT_DIR, name)
        return [p] + list(fallback) if os.path.exists(p) else list(fallback)

    def _font(self, paths, px):
        if isinstance(paths, str):
            paths = [paths]
        for p in paths:
            if os.path.exists(p):
                try:
                    return ImageFont.truetype(p, max(8, int(round(px))))
                except Exception:
                    continue
        return ImageFont.load_default()

    def _art_font(self, name, px):
        """节日艺术字体（带缓存）。"""
        key = (name, int(round(px)))
        if key not in self._art_cache:
            st = STYLE.get(name, DEFAULT_STYLE)
            self._art_cache[key] = self._font(self._b(st["font"], SYS_CN_BOLD), px)
        return self._art_cache[key]

    def _create_window(self):
        self.hinst = kernel32.GetModuleHandleW(None)
        self._wndproc = WNDPROC(self._proc)
        cls = WNDCLASSEXW()
        cls.cbSize = ctypes.sizeof(WNDCLASSEXW)
        cls.lpfnWndProc = self._wndproc
        cls.hInstance = self.hinst
        cls.hCursor = user32.LoadCursorW(None, ctypes.c_void_p(32512))  # IDC_ARROW
        cls.lpszClassName = "HolidayCountdownWidget"
        user32.RegisterClassExW(ctypes.byref(cls))

        x, y = self._load_pos()
        self.hwnd = user32.CreateWindowExW(
            WS_EX_LAYERED | WS_EX_TOOLWINDOW,
            cls.lpszClassName, APP_NAME, WS_POPUP,
            x, y, self.pw, self.ph, None, None, self.hinst, None)
        user32.ShowWindow(self.hwnd, 5)  # SW_SHOW
        self._to_bottom()

    def _to_bottom(self):
        if self.force_top or not self.locked:
            # 解锁是「编辑模式」，临时允许它浮到前面，否则被窗口盖住没法拖动
            user32.SetWindowPos(self.hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                                SWP_NOSIZE | SWP_NOACTIVATE | 0x0002)
            return
        user32.SetWindowPos(self.hwnd, HWND_BOTTOM, 0, 0, 0, 0,
                            SWP_NOSIZE | SWP_NOACTIVATE | 0x0002)  # +SWP_NOMOVE

    def _create_dib(self):
        hdc = user32.GetDC(None)
        self._memdc = gdi32.CreateCompatibleDC(hdc)
        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = self.pw
        bmi.bmiHeader.biHeight = -self.ph  # top-down
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0
        bits = ctypes.c_void_p()
        self._dib = gdi32.CreateDIBSection(hdc, ctypes.byref(bmi), DIB_RGB_COLORS,
                                           ctypes.byref(bits), None, 0)
        gdi32.SelectObject(self._memdc, self._dib)
        self._bits = bits
        user32.ReleaseDC(None, hdc)

    # ---------- 位置 ----------
    def _load_pos(self):
        try:
            with open(CONFIG, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            x, y = cfg.get("x"), cfg.get("y")
            if isinstance(x, int) and isinstance(y, int):
                sw, sh = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
                if -self.pw < x < sw and -self.ph < y < sh:
                    return x, y
        except Exception:
            pass
        sw = user32.GetSystemMetrics(0)
        return sw - self.pw - int(48 * self.pk), int(60 * self.pk)

    def _save_pos(self):
        r = wintypes.RECT()
        user32.GetWindowRect(self.hwnd, ctypes.byref(r))
        try:
            cfg = {}
            if os.path.exists(CONFIG):
                with open(CONFIG, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
            cfg["x"], cfg["y"] = r.left, r.top
            with open(CONFIG, "w", encoding="utf-8") as f:
                json.dump(cfg, f)
        except Exception:
            pass

    # ---------- 锁定 / 穿透 ----------
    def _apply_style(self):
        style = user32.GetWindowLongW(self.hwnd, GWL_EXSTYLE)
        style |= WS_EX_LAYERED | WS_EX_TOOLWINDOW
        if self.locked:
            style |= WS_EX_TRANSPARENT | WS_EX_NOACTIVATE
        else:
            style &= ~(WS_EX_TRANSPARENT | WS_EX_NOACTIVATE)
        user32.SetWindowLongW(self.hwnd, GWL_EXSTYLE, style)
        self._to_bottom()

    def toggle_lock(self):
        self.locked = not self.locked
        self._apply_style()
        if not self.locked:
            user32.SetForegroundWindow(self.hwnd)
        self.render()

    # ---------- 背景亮度检测 ----------
    def _wallpaper(self):
        """读取桌面壁纸原图（带缓存）。取不到时返回 None。"""
        try:
            buf = ctypes.create_unicode_buffer(520)
            if not user32.SystemParametersInfoW(0x0073, 520, buf, 0):  # SPI_GETDESKWALLPAPER
                return None
            path = buf.value
            if not path or not os.path.isfile(path):
                return None
            mtime = os.path.getmtime(path)
            if self._wp_key != (path, mtime):
                self._wp = Image.open(path).convert("RGB")
                self._wp_key = (path, mtime)
            return self._wp
        except Exception:
            return None

    def _wallpaper_crop(self):
        """按挂件当前所在位置，裁出与屏幕对齐的壁纸区域。"""
        im = self._wallpaper()
        if im is None:
            return None
        try:
            sw, sh = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
            r = wintypes.RECT()
            user32.GetWindowRect(self.hwnd, ctypes.byref(r))
            scale = max(sw / im.width, sh / im.height)
            w2, h2 = max(1, int(im.width * scale)), max(1, int(im.height * scale))
            im = im.resize((w2, h2))
            ox, oy = (w2 - sw) // 2, (h2 - sh) // 2
            box = (max(0, r.left + ox), max(0, r.top + oy),
                   min(w2, r.right + ox), min(h2, r.bottom + oy))
            if box[2] <= box[0] or box[3] <= box[1]:
                return None
            return im.crop(box).resize((self.W, self.H))
        except Exception:
            return None

    def _glass_bg(self, shape):
        """毛玻璃底：把挂件背后的壁纸模糊后，以半透明铺在边框形状内。"""
        W, H, k = self.W, self.H, self.k
        crop = self._wallpaper_crop()
        if crop is None:
            tint = (20, 22, 28) if self.dark_bg else (250, 250, 252)
            img = Image.new("RGB", (W, H), tint)
        else:
            img = crop.filter(ImageFilter.GaussianBlur(max(10.0, 24.0 * k)))
        img = img.convert("RGBA")
        # 顶部一层极淡的高光，做出玻璃的厚度感
        veil = Image.new("L", (W, 1))
        px = veil.load()
        for x in range(W):
            px[x, 0] = 255
        veil = veil.resize((W, H))
        grad = Image.new("L", (1, H))
        gp = grad.load()
        for y in range(H):
            t = y / max(1, H - 1)
            gp[0, y] = int(255 * max(0.0, (1 - t * 3.2)) ** 1.6)
        veil = ImageChops.multiply(veil, grad.resize((W, H)))
        img = self._layer(img, veil, (255, 255, 255), 0.10 if self.dark_bg else 0.16)
        alpha = Image.new("L", (W, H), int(round(255 * GLASS_ALPHA)))
        img.putalpha(ImageChops.multiply(alpha, shape))
        return img

    def _detect_bg(self):
        """按挂件所在位置的壁纸亮度，返回是否深色背景。"""
        try:
            with open(CONFIG, "r", encoding="utf-8") as f:
                theme = json.load(f).get("theme")
            if theme == "dark":
                return True
            if theme == "light":
                return False
        except Exception:
            pass
        try:
            im = self._wallpaper_crop()
            if im is None:
                return self._detect_by_screen()
            lum = im.resize((8, 8)).convert("L")
            return (sum(lum.tobytes()) / 64.0) < 128
        except Exception:
            return self._detect_by_screen()

    def _detect_by_screen(self):
        """壁纸不可读时，直接抓屏幕区域判断亮度。"""
        try:
            r = wintypes.RECT()
            user32.GetWindowRect(self.hwnd, ctypes.byref(r))
            w, h = max(1, r.right - r.left), max(1, r.bottom - r.top)
            hdc = user32.GetDC(None)
            mdc = gdi32.CreateCompatibleDC(hdc)
            bmi = BITMAPINFO()
            bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
            bmi.bmiHeader.biWidth = w
            bmi.bmiHeader.biHeight = -h
            bmi.bmiHeader.biPlanes = 1
            bmi.bmiHeader.biBitCount = 32
            bmi.bmiHeader.biCompression = 0
            bits = ctypes.c_void_p()
            dib = gdi32.CreateDIBSection(hdc, ctypes.byref(bmi), DIB_RGB_COLORS,
                                         ctypes.byref(bits), None, 0)
            gdi32.SelectObject(mdc, dib)
            gdi32.BitBlt(mdc, 0, 0, w, h, hdc, r.left, r.top, 0x00CC0020)
            data = ctypes.string_at(bits, w * h * 4)
            gdi32.DeleteObject(dib)
            gdi32.DeleteDC(mdc)
            user32.ReleaseDC(None, hdc)
            step = max(1, (w * h) // 256)
            total = cnt = 0
            for i in range(0, w * h, step):
                b, g, rr = data[i * 4], data[i * 4 + 1], data[i * 4 + 2]
                total += 0.299 * rr + 0.587 * g + 0.114 * b
                cnt += 1
            return (total / max(1, cnt)) < 128
        except Exception:
            return True

    # ---------- 绘制工具 ----------
    def _layer(self, base, mask, color, alpha_scale=1.0):
        if alpha_scale != 1.0:
            mask = mask.point(lambda v: int(v * alpha_scale))
        layer = Image.new("RGBA", base.size, color + (0,))
        layer.putalpha(mask)
        return Image.alpha_composite(base, layer)

    def _row(self, cx, base_y, segs):
        """按基线居中排布一串 (文本, 字体, 前置间距) 片段。"""
        total = sum(f.getlength(t) + gap for t, f, gap in segs)
        x = cx - total / 2
        items = []
        for t, f, gap in segs:
            x += gap
            items.append((x, base_y, t, f, "ls"))
            x += f.getlength(t)
        return items

    def _vcol(self, cx, top, height, text, font, advance):
        """竖排：每个字一行，在给定高度内垂直居中。"""
        n = len(text)
        y = top + (height - advance * n) / 2
        items = []
        for ch in text:
            items.append((cx, y + advance / 2, ch, font, "mm"))
            y += advance
        return items

    def _mask_of(self, size, items):
        mask = Image.new("L", size, 0)
        dr = ImageDraw.Draw(mask)
        for x, y, s, font, anchor in items:
            dr.text((x, y), s, font=font, fill=255, anchor=anchor)
        return mask

    @staticmethod
    def _diamond(dr, cx, cy, r, fill=255):
        dr.polygon([(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)], fill=fill)

    def _hfade(self, mask, lo=0.18, hi=0.82):
        """给横向线条做两端淡出。"""
        W, H = mask.size
        prof = Image.new("L", (W, 1))
        px = prof.load()
        a, b = int(W * lo), int(W * hi)
        for x in range(W):
            if x < a:
                v = 0.0
            elif x > b:
                v = 0.0
            else:
                t = (x - a) / max(1, b - a)
                v = 1.0 - abs(t * 2 - 1) ** 2.2
            px[x, 0] = int(255 * v)
        return ImageChops.multiply(mask, prof.resize((W, H)))

    @staticmethod
    def _merge(masks):
        """把多张蒙版按最大值合并成一张，减少每帧的合成次数。"""
        out = masks[0]
        for mk in masks[1:]:
            out = ImageChops.lighter(out, mk)
        return out

    # ---------- 手绘笔触 ----------
    @staticmethod
    def _smooth_noise(n, seed, amp=1.0, freq=6):
        """闭合的平滑随机曲线（余弦插值），用于笔触抖动与粗细变化。"""
        rnd = random.Random(seed)
        m = max(3, int(freq))
        cps = [rnd.uniform(-1.0, 1.0) for _ in range(m)]
        cps.append(cps[0])
        out = []
        for i in range(n):
            t = i / n * m
            j = int(t)
            f = t - j
            f = f * f * (3 - 2 * f)
            out.append((cps[j] * (1 - f) + cps[j + 1] * f) * amp)
        return out

    @staticmethod
    def _rrect_pts(x0, y0, x1, y1, r, step):
        """圆角矩形轮廓采样点（顺时针）。"""
        pts = []

        def line(ax, ay, bx, by):
            n = max(1, int(math.hypot(bx - ax, by - ay) / step))
            for i in range(n):
                pts.append((ax + (bx - ax) * i / n, ay + (by - ay) * i / n))

        def arc(cx, cy, a0, a1):
            n = max(4, int(abs(a1 - a0) * r / step))
            for i in range(n):
                a = a0 + (a1 - a0) * i / n
                pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))

        line(x0 + r, y0, x1 - r, y0)
        arc(x1 - r, y0 + r, -math.pi / 2, 0)
        line(x1, y0 + r, x1, y1 - r)
        arc(x1 - r, y1 - r, 0, math.pi / 2)
        line(x1 - r, y1, x0 + r, y1)
        arc(x0 + r, y1 - r, math.pi / 2, math.pi)
        line(x0, y1 - r, x0, y0 + r)
        arc(x0 + r, y0 + r, math.pi, 1.5 * math.pi)
        return pts

    def _wobble(self, pts, amp, seed, freq=7, bites=0, bite_w=3.0, bite_d=2.5):
        """沿法线方向给轮廓加低频抖动，模拟手绘的不规整；bites>0 时再咬几处撕口。"""
        n = len(pts)
        disp = self._smooth_noise(n, seed, amp, freq)
        if bites:
            rnd = random.Random(seed * 97 + 3)
            span = max(2, int(bite_w * 3))
            for _ in range(bites):
                c = rnd.randrange(n)
                for j in range(-span, span + 1):
                    i = (c + j) % n
                    disp[i] -= bite_d * math.exp(-(j / max(1.0, bite_w)) ** 2)   # 负值 = 向内咬
        out = []
        for i, (x, y) in enumerate(pts):
            px, py = pts[(i - 1) % n]
            nx, ny = pts[(i + 1) % n]
            tx, ty = nx - px, ny - py
            ln = math.hypot(tx, ty) or 1.0
            out.append((x + ty / ln * disp[i], y - tx / ln * disp[i]))
        return out

    def _brush(self, mask, pts, wmin, wmax, seed, gaps=0.0, closed=True):
        """沿路径盖一串粗细变化的圆点，得到毛笔笔触。"""
        n = len(pts)
        press = self._smooth_noise(n, seed + 7, 1.0, 9)
        dry = self._smooth_noise(n, seed + 13, 1.0, 26)
        dr = ImageDraw.Draw(mask)
        for i in range(n):
            if gaps and dry[i] < -1.0 + gaps * 2.0:
                continue          # 飞白：笔断意连
            r = (wmin + (wmax - wmin) * (press[i] * 0.5 + 0.5)) / 2.0
            x, y = pts[i]
            dr.ellipse([x - r, y - r, x + r, y + r], fill=255)
        return mask

    @staticmethod
    def _dense(pts, step, closed=True):
        """把折线按固定步长加密成点列（供 _brush 使用）。"""
        out = []
        n = len(pts)
        last = n if closed else n - 1
        for i in range(last):
            ax, ay = pts[i]
            bx, by = pts[(i + 1) % n]
            m = max(1, int(math.hypot(bx - ax, by - ay) / step))
            for j in range(m):
                out.append((ax + (bx - ax) * j / m, ay + (by - ay) * j / m))
        if not closed:
            out.append(pts[-1])
        return out

    def _glyph(self, mask, cx, cy, s, seed):
        """一枚毛笔伪文字：几笔带弧度的短笔画 + 偶尔一个点。"""
        rnd = random.Random(seed)
        k = self.k
        for i in range(rnd.randint(3, 5)):
            ax = cx + rnd.uniform(-0.45, 0.45) * s
            ay = cy + rnd.uniform(-0.50, 0.50) * s
            bx = cx + rnd.uniform(-0.45, 0.45) * s
            by = cy + rnd.uniform(-0.50, 0.50) * s
            bow = rnd.uniform(-0.28, 0.28) * s
            dx, dy = bx - ax, by - ay
            ln = math.hypot(dx, dy) or 1.0
            line = []
            for j in range(8):
                t = j / 7.0
                off = math.sin(t * math.pi) * bow
                line.append((ax + dx * t - dy / ln * off, ay + dy * t + dx / ln * off))
            self._brush(mask, line, 0.7 * k, 1.9 * k, seed * 13 + i, closed=False)
        if rnd.random() < 0.45:
            r = 0.9 * k
            px_, py_ = cx + rnd.uniform(-0.4, 0.4) * s, cy + rnd.uniform(-0.4, 0.4) * s
            ImageDraw.Draw(mask).ellipse([px_ - r, py_ - r, px_ + r, py_ + r], fill=255)

    def _zod_icon(self, idx, size):
        """从生肖剪影素材中取一枚单色蒙版，便于统一着色 / 走流光。"""
        if not hasattr(self, "_zod_cache"):
            self._zod_cache = {}
        key = (idx, int(round(size)))
        if key in self._zod_cache:
            return self._zod_cache[key]
        path = _asset(ZODIAC_ICONS)
        if not path:
            self._zod_cache[key] = None
            return None
        if "sheet" not in self._zod_cache:
            self._zod_cache["sheet"] = Image.open(path).convert("RGBA")
        sheet = self._zod_cache["sheet"]
        cx, cy = (idx % 6) * 64, (idx // 6) * 64
        icon = sheet.crop((cx, cy, cx + 64, cy + 64)).getchannel("A")
        s = size / 64.0
        icon = icon.resize((max(1, int(round(64 * s))),
                            max(1, int(round(64 * s)))), Image.LANCZOS)
        self._zod_cache[key] = icon
        return icon

    def _gold_metal(self, mask):
        """给生肖蒙版填暗金色金属质感：暗金基调 + 沿竖直方向的反光条带。"""
        W, H = mask.size
        k = self.k
        strip = Image.new("RGB", (1, H))
        px = strip.load()
        period = max(6.0, 9.0 * k)          # 反光条带的竖直周期
        for y in range(H):
            t = y / period
            s = 0.5 + 0.5 * math.sin(t * 2 * math.pi)          # 主反光
            s2 = 0.5 + 0.5 * math.sin(t * 2 * math.pi * 0.37 + 1.2)
            v = 0.30 + 0.46 * s + 0.24 * s2                    # 0..1 亮度
            px[0, y] = (int(84 + 142 * v), int(60 + 132 * v), int(22 + 92 * v))
        grad = strip.resize((W, H))
        out = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        out.paste(grad.convert("RGBA"), (0, 0), mask)
        return out

    @staticmethod
    def _zodiac_today(at=None):
        """按当前公历年返回亮起的生肖：2026 马、2027 羊……跨年自动切换。"""
        at = at or app_now()
        return ZODIAC[(at.year - 4) % 12]

    def _deco_masks(self):
        """阴阳师式符纸：纸形 / 纸边 / 墨框 / 两侧符字 / 符头星印 / 四角角标 / 外发光。"""
        W, H, k = self.W, self.H, self.k
        zod = self._zodiac_today(getattr(self, "_active_now", None))
        key = (W, H, zod)
        if self._deco_key == key and self._deco is not None:
            return self._deco
        step = max(1.0, 0.8 * k)
        x0, y0 = self.ox, self.oy
        x1, y1 = W - self.ox, H - self.oy

        # ---- 纸形：直边小圆角 + 手绘抖动 + 几处撕口 ----
        base = self._rrect_pts(x0, y0, x1, y1, int(round(4 * k)), step)
        pts = self._wobble(base, 1.0 * k, 11, 12, bites=8, bite_w=3.2 * k, bite_d=2.6 * k)
        shape = Image.new("L", (W, H), 0)
        ImageDraw.Draw(shape).polygon(pts, fill=255)
        shape = shape.filter(ImageFilter.GaussianBlur(max(0.5, 0.6 * k)))

        # ---- 纸边：极细的浅色描边（符纸露出来的白边）----
        edge = Image.new("L", (W, H), 0)
        self._brush(edge, pts, 0.9 * k, 1.7 * k, 21, gaps=0.05)

        # ---- 墨框：内侧一圈深色宽带 ----
        b0, bw = 4.0 * k, 7.0 * k
        outer = Image.new("L", (W, H), 0)
        ImageDraw.Draw(outer).polygon(
            self._wobble(self._rrect_pts(x0 + b0, y0 + b0, x1 - b0, y1 - b0,
                                         int(round(3 * k)), step), 0.7 * k, 31, 12),
            fill=255)
        field = Image.new("L", (W, H), 0)
        ImageDraw.Draw(field).polygon(
            self._wobble(self._rrect_pts(x0 + b0 + bw, y0 + b0 + bw,
                                         x1 - b0 - bw, y1 - b0 - bw,
                                         int(round(2 * k)), step), 0.8 * k, 37, 13),
            fill=255)
        band = ImageChops.subtract(outer, field).filter(
            ImageFilter.GaussianBlur(max(0.4, 0.5 * k)))

        # ---- 两侧：十二生肖图案（各六个；间隔缩小到原来的 2/3，整组居中）----
        glyphs = Image.new("L", (W, H), 0)
        glyphs_year = Image.new("L", (W, H), 0)
        year_idx = ZODIAC.index(zod)
        icon_px = 14.0 * k
        top, bot = y0 + 62 * k, y1 - 62 * k
        pitch = (bot - top) / 6.0 * (2.0 / 3.0)
        group_h = pitch * 5.0                       # 六个图案占 5 个间隔
        top = (top + bot) / 2.0 - group_h / 2.0     # 重新居中
        for side, gx in ((0, x0 + b0 + bw + 9.5 * k), (1, x1 - b0 - bw - 9.5 * k)):
            for i in range(6):
                idx = side * 6 + i
                icon = self._zod_icon(idx, icon_px)
                if icon is None:
                    continue
                gy = top + i * pitch
                pos = (int(round(gx - icon.width / 2)), int(round(gy - icon.height / 2)))
                (glyphs_year if idx == year_idx else glyphs).paste(icon, pos)

        # ---- 符头：圆圈 + 六芒星 ----
        emblem = Image.new("L", (W, H), 0)
        ecx, ecy, er = W / 2.0, y0 + 27 * k, 15.0 * k
        circ = [(ecx + er * math.cos(i / 56 * 2 * math.pi),
                 ecy + er * math.sin(i / 56 * 2 * math.pi)) for i in range(56)]
        self._brush(emblem, circ, 1.1 * k, 2.0 * k, 71, gaps=0.04)
        # 五角星（一笔闭合，尖角朝上）
        star = []
        for i in range(10):
            a = -math.pi / 2 + i * math.pi / 5
            rr = er * (0.94 if i % 2 == 0 else 0.38)
            star.append((ecx + rr * math.cos(a), ecy + rr * math.sin(a)))
        self._brush(emblem, self._dense(star, step), 1.0 * k, 1.9 * k, 81, gaps=0.03)

        # ---- 外发光：纸形外侧的一圈柔光 ----
        glow = shape.filter(ImageFilter.GaussianBlur(max(2.0, 5.0 * k)))
        glow = ImageChops.subtract(glow, shape)

        self._deco = {"shape": shape, "edge": edge, "band": band, "glyphs": glyphs,
                      "glyphs_year": glyphs_year, "emblem": emblem, "glow": glow}
        self._deco_key = key
        return self._deco

    # ---------- 流光渐变 ----------
    def _flow_strip(self, stops):
        """预计算一条带斜度的循环渐变带，之后每帧只需裁剪。"""
        key = tuple(tuple(s) for s in stops)
        if key in self._flow_cache:
            return self._flow_cache[key]
        W, H = self.W, self.H
        tilt = 0.34
        P = max(8, int(W * FLOW_SPAN))        # 一个循环的宽度
        span = W + P
        L = span + int(H * tilt) + 4
        cyc = list(stops) + [stops[0]]          # 首尾相接，循环无跳变
        n = len(cyc) - 1
        prof = Image.new("RGB", (L, 1))
        px = prof.load()
        for x in range(L):
            t = (x % P) / P * n
            i = min(n - 1, int(t))
            f = t - i
            a, b = cyc[i], cyc[i + 1]
            px[x, 0] = tuple(int(round(a[j] + (b[j] - a[j]) * f)) for j in range(3))
        strip = Image.new("RGB", (span, H))
        for y in range(H):
            off = int((H - 1 - y) * tilt)
            strip.paste(prof.crop((off, 0, off + span, 1)), (0, y))
        self._flow_cache[key] = strip
        self._flow_period_px = P
        return strip

    def _flow(self, stops, phase):
        strip = self._flow_strip(stops)
        P = getattr(self, "_flow_period_px", self.W)
        off = int(round((phase % 1.0) * P)) % P
        return strip.crop((off, 0, off + self.W, self.H))

    # ---------- 主渲染 ----------
    def render(self):
        k, W, H = self.k, self.W, self.H
        now = app_now()
        if self.preview:
            try:
                now = datetime.datetime.fromisoformat(self.preview)
            except Exception:
                pass
        self._active_now = now
        today = now.date()
        h, state, _ = next_holiday(today)
        work = is_workday(today)

        # ---- 文案 ----
        if h is None:
            name = "节假日"
            caption = "安排待公布"
            days, hh, mm, ss = 0, 0, 0, 0
            info = ["", ""]
            seal = "候"
            show_time = False
        elif state == "during":
            name = h["name"]
            caption = f"{h['year']} 年 · 假期中"
            target = datetime.datetime.combine(d(h["end"]) + datetime.timedelta(days=1),
                                               datetime.time(0, 0))
            days, hh, mm, ss = split_delta(target, now)
            s, e = d(h["start"]), d(h["end"])
            info = [f"{s.month}月{s.day}日 — {e.month}月{e.day}日", "假期进行中"]
            seal = "休"
            show_time = True
        else:
            name = h["name"]
            caption = f"距 {h['year']} 年"
            target = datetime.datetime.combine(d(h["start"]), datetime.time(0, 0))
            days, hh, mm, ss = split_delta(target, now)
            s, e = d(h["start"]), d(h["end"])
            span = (e - s).days + 1
            info = [f"{s.month}月{s.day}日（周{WEEKDAY[s.weekday()]}）起",
                    f"共 {span} 天" + (" · 需调休" if h["work"] else "")]
            seal = "班" if work else "候"
            show_time = True
        if work and state != "during":
            info = ["今天调休上班", f"（{work}）"]

        st = STYLE.get(name, DEFAULT_STYLE)
        self._stops = st["stops"]

        # ---- 版式坐标（设计单位 × k；整体相对纸符左上角偏移 oy）----
        oy = self.oy
        cx = W / 2
        y_date = oy + 57 * k
        y_week = oy + 76 * k
        y_div1 = oy + 93 * k
        y_cap = oy + 108 * k
        name_top, name_h = oy + 120 * k, 164 * k
        y_num = oy + 352 * k
        y_time = oy + 386 * k
        y_div2 = oy + 404 * k
        y_info1, y_info2 = oy + 422 * k, oy + 440 * k
        y_seal = oy + 478 * k
        y_lun1, y_lun2 = oy + 518 * k, oy + 536 * k
        y_tip = H - oy - 13 * k

        # ---- 文字分组 ----
        mute_items = [
            (cx, y_date, f"{today.year}.{today.month:02d}.{today.day:02d}", self.f_date, "mm"),
            (cx, y_week, f"星期{WEEKDAY[today.weekday()]}", self.f_week, "mm"),
            (cx, y_cap, caption, self.f_cap, "mm"),
        ]
        for y, t in ((y_info1, info[0]), (y_info2, info[1])):
            if t:
                mute_items.append((cx, y, t, self.f_info, "mm"))

        li = lunar_info(now)
        if li:
            lunar_date, year, term, fest = li
            l1 = f"{lunar_date} · {year}"
            l2 = " · ".join([x for x in (term, fest) if x])
            mute_items.append((cx, y_lun1, l1, self.f_lunar, "mm"))
            if l2:
                mute_items.append((cx, y_lun2, l2, self.f_lunar, "mm"))

        tip = None
        if not self.locked:
            tip = "已解锁 · 可拖动 · Esc 退出"
        elif not self.hotkey_ok:
            tip = "热键被占用，Ctrl+Alt+H 可能无效"
        if tip:
            mute_items.append((cx, y_tip, tip, self.f_tip, "mm"))

        # 节日名竖排大字
        chars = len(name)
        art_px = (58 if chars <= 2 else 50) * k
        f_art = self._art_font(name, art_px)
        name_items = self._vcol(cx, name_top, name_h, name,
                                f_art, art_px * (1.02 if chars <= 2 else 1.08))

        # 天数
        num = str(days) if h is not None else "--"
        wn = self.f_num.getlength(num)
        wu = self.f_unit.getlength("天")
        gap = 6 * k
        x0 = cx - (wn + gap + wu) / 2
        num_items = [(x0, y_num, num, self.f_num, "ls"),
                     (x0 + wn + gap, y_num, "天", self.f_unit, "ls")]

        # 时分秒
        time_items = []
        if show_time:
            segs = [(f"{hh:02d}", self.f_time, 0), ("时", self.f_tunit, 3 * k),
                    (f"{mm:02d}", self.f_time, 7 * k), ("分", self.f_tunit, 3 * k),
                    (f"{ss:02d}", self.f_time, 7 * k), ("秒", self.f_tunit, 3 * k)]
            time_items = self._row(cx, y_time, segs)

        seal_items = []   # 用户要求：太极印中间不放文字，只保留阴阳鱼图案

        # ---- 装饰线条（全部手绘笔触） ----
        step = max(1.0, 0.8 * k)
        deco_m = self._deco_masks()
        shape = deco_m["shape"]

        divs = Image.new("L", (W, H), 0)
        for idx, y in enumerate((y_div1, y_div2)):
            g = 11 * k
            for sgn in (-1, 1):
                x1, x2 = cx + sgn * g, cx + sgn * W * 0.30
                n = max(12, int(abs(x2 - x1) / step))
                line = [(x1 + (x2 - x1) * i / n,
                         y + self._smooth_noise(n + 1, 100 + idx * 7 + sgn, 1.1 * k, 5)[i])
                        for i in range(n + 1)]
                self._brush(divs, line, 0.9 * k, 2.1 * k, 120 + idx * 9 + sgn, closed=False)
            self._diamond(ImageDraw.Draw(divs), cx, y, 3.4 * k)
        divs = self._hfade(divs, 0.18, 0.82)

        # ---- 符胆：太极阴阳鱼圆印（中间压「候 / 休 / 班」）----
        r = 24 * k
        hr = r / 2.0
        seal_pts = self._wobble(
            [(cx + r * math.cos(i / 64 * 2 * math.pi),
              y_seal + r * math.sin(i / 64 * 2 * math.pi)) for i in range(64)],
            0.6 * k, 131, 6)
        seal_stroke = Image.new("L", (W, H), 0)
        self._brush(seal_stroke, seal_pts, 1.2 * k, 2.6 * k, 141, gaps=0.06)

        disc = Image.new("L", (W, H), 0)
        ImageDraw.Draw(disc).polygon(seal_pts, fill=255)
        # 阴阳分界：上半小圆取右半 + 下半小圆取左半，再沿大圆右侧闭合
        s_pts = [(cx + hr * math.cos(a), y_seal - hr + hr * math.sin(a))
                 for a in (-math.pi / 2 + i / 20 * math.pi for i in range(21))]
        s_pts += [(cx + hr * math.cos(a), y_seal + hr + hr * math.sin(a))
                  for a in (math.pi / 2 + i / 20 * math.pi for i in range(21))]
        s_pts += [(cx + r * math.cos(a), y_seal + r * math.sin(a))
                  for a in (math.pi / 2 - i / 40 * math.pi for i in range(41))]
        yang = Image.new("L", (W, H), 0)
        ImageDraw.Draw(yang).polygon(s_pts, fill=255)
        yang = ImageChops.multiply(yang, disc)
        yin = ImageChops.subtract(disc, yang)
        dots = Image.new("L", (W, H), 0)
        drd = ImageDraw.Draw(dots)
        for dy in (-hr, hr):
            drd.ellipse([cx - 2.5 * k, y_seal + dy - 2.5 * k,
                         cx + 2.5 * k, y_seal + dy + 2.5 * k], fill=255)

        # ---- 蒙版 ----
        m_name = self._mask_of((W, H), name_items)
        m_num = self._mask_of((W, H), num_items)
        m_time = self._mask_of((W, H), time_items)
        m_seal = self._mask_of((W, H), seal_items)
        m_mute = self._mask_of((W, H), mute_items)
        m_ink_text = ImageChops.lighter(ImageChops.lighter(m_name, m_num), m_time)
        m_all_text = ImageChops.lighter(ImageChops.lighter(m_ink_text, m_seal), m_mute)

        if self.dark_bg:
            c_edge, c_glow, c_mute = (10, 10, 14), (0, 0, 0), (238, 240, 246)
        else:
            c_edge, c_glow, c_mute = (18, 18, 22), (255, 255, 255), (40, 42, 54)

        # ---- 静态底层：毛玻璃 + 墨框 + 纸边 + 两侧符字 + 描边 + 投影 + 次要文字 ----
        try:
            rr = wintypes.RECT()
            user32.GetWindowRect(self.hwnd, ctypes.byref(rr))
            gkey = (rr.left, rr.top, self.dark_bg)
        except Exception:
            gkey = (0, 0, self.dark_bg)
        if self._glass is None or self._glass_key != gkey:
            self._glass = self._glass_bg(shape)
            self._glass_key = gkey

        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        img = Image.alpha_composite(img, self._glass)
        img = self._layer(img, deco_m["edge"], (236, 240, 250), 0.60)        # 浅色纸边
        img = self._layer(img, deco_m["glyphs"], c_mute, 0.50)               # 其余生肖（灰色不变）
        img = Image.alpha_composite(img, self._gold_metal(deco_m["glyphs_year"]))  # 当年生肖：暗金金属
        outline = m_all_text.filter(ImageFilter.MaxFilter(3))
        img = self._layer(img, outline, c_edge, 0.62 if self.dark_bg else 0.46)
        shadow = m_all_text.filter(ImageFilter.GaussianBlur(max(2.0, 3.5 * k)))
        img = self._layer(img, shadow, c_glow, 0.38)
        self._under = img

        # ---- 流光层（全部文字都走霓虹流光） ----
        halo = m_all_text.filter(ImageFilter.GaussianBlur(max(3.0, 6.0 * k)))
        halo = halo.point(lambda v: int(v * (0.20 if self.dark_bg else 0.12)))
        deco = self._merge([
            yang.point(lambda v: int(v * 0.40)),
            yin.point(lambda v: int(v * 0.04)),
            dots.point(lambda v: int(v * 0.78)),
            deco_m["emblem"].point(lambda v: int(v * 0.92)),
            divs.point(lambda v: int(v * 0.58)),
            seal_stroke.point(lambda v: int(v * 0.90)),
        ])
        text = self._merge([
            m_time, m_seal, m_name, m_num,
            m_mute.point(lambda v: int(v * 0.94)),
        ])
        self._ink = [halo, deco, text]

        # 天气层保护蒙版：只在纸面内、且不覆盖任何文字 / 生肖 / 太极 / 边框
        if getattr(self, "weather", None) is not None and make_mask is not None:
            self.weather_mask = make_mask(
                shape, outline, deco_m["edge"], deco_m["glyphs"],
                deco_m["glyphs_year"], deco, disc)
        self._frame()

    def _sparkle_mask(self, t):
        """符纸两侧缓缓上飘的四角星光点。"""
        W, H, k = self.W, self.H, self.k
        mask = Image.new("L", (W, H), 0)
        dr = ImageDraw.Draw(mask)
        x0, y0, x1, y1 = self.ox, self.oy, W - self.ox, H - self.oy
        for i in range(SPARK_N):
            rnd = random.Random(700 + i)
            per = rnd.uniform(4.0, 7.5)
            ph = (t / per + rnd.random()) % 1.0
            side = -1 if i % 2 == 0 else 1
            ex = x0 if side < 0 else x1
            x = ex + side * rnd.uniform(-5.0, 4.5) * k
            y = y1 - ph * (y1 - y0) * rnd.uniform(0.55, 1.0)
            a = math.sin(ph * math.pi) ** 1.5
            if a <= 0.02:
                continue
            r = (1.0 + 1.5 * a) * k
            v = int(255 * a * 0.85)
            dr.polygon([(x, y - r * 2.3), (x + r * 0.55, y), (x, y + r * 2.3),
                        (x - r * 0.55, y)], fill=v)
            dr.polygon([(x - r * 2.3, y), (x, y - r * 0.55), (x + r * 2.3, y),
                        (x, y + r * 0.55)], fill=v)
        return mask

    def _breeze(self, img, t):
        """微风：上端固定、越往下摆幅越大。

        三个互不成有理比的主频叠加，各自相位再做长周期漂移，
        外加阵风式的幅度起伏——合成波在数分钟内不会重复，
        看不出轮播感，同时整体是连续平滑的。
        """
        W, H = img.size
        k = self.k
        amp = BREEZE_AMP * k
        n = BREEZE_STRIPS
        # 无理数比频率，避免短周期公倍数
        f1, f2, f3 = 0.371, 0.613, 0.931
        dr1 = 1.1 * math.sin(2 * math.pi * t / 37.7)
        dr2 = 1.4 * math.sin(2 * math.pi * t / 23.3 + 0.7)
        dr3 = 0.9 * math.sin(2 * math.pi * t / 51.1 + 2.1)
        gust = 0.80 + 0.26 * math.sin(2 * math.pi * t / 19.7) \
                    + 0.13 * math.sin(2 * math.pi * t / 31.3 + 1.1)
        mesh = []
        for i in range(n):
            y0, y1 = int(H * i / n), int(H * (i + 1) / n)

            def off(y):
                p = (y / H) ** 1.7
                yy = y / (H * 1.3)
                wave = (0.55 * math.sin(2 * math.pi * (f1 * t - yy) + dr1)
                        + 0.30 * math.sin(2 * math.pi * (f2 * t - yy * 0.7) + dr2)
                        + 0.15 * math.sin(2 * math.pi * (f3 * t - yy * 1.6) + dr3))
                return amp * p * gust * wave

            d0, d1 = int(round(off(y0))), int(round(off(y1)))
            mesh.append(((0, y0, W, y1), (d0, y0, d1, y1, W + d1, y1, W + d0, y0)))
        return img.transform((W, H), Image.Transform.MESH, mesh, resample=Image.BICUBIC)

    def _frame(self):
        """套用当前相位的流光渐变并输出。"""
        if self._under is None:
            return
        t = time.time() - self._flow_t0
        phase = (t % FLOW_PERIOD) / FLOW_PERIOD
        grad = self._flow(self._stops, phase)
        img = self._under.copy()
        # 天气层：先叠在底层上，再走原来的流光 / 星光 / 飘动
        weather = getattr(self, "weather", None)
        if weather is not None and getattr(self, "weather_mask", None) is not None:
            img = weather.apply(img, self.weather_mask, t)
        # 纸外柔光：缓慢呼吸
        glow = self._deco_masks()["glow"]
        ga = 0.20 + 0.08 * math.sin(t * 2 * math.pi / 5.0)
        img.paste(grad, (0, 0), glow.point(lambda v: int(v * ga)))
        for mask in self._ink:
            img.paste(grad, (0, 0), mask)
        img.paste(grad, (0, 0), self._sparkle_mask(t))
        self._paint(self._breeze(img, t))

    def _paint(self, img):
        """超采样图缩回物理尺寸 -> 预乘 alpha -> BGRA -> UpdateLayeredWindow。"""
        if img.size != (self.pw, self.ph):
            img = img.resize((self.pw, self.ph), Image.LANCZOS)
        W, H = self.pw, self.ph
        r, g, b, a = img.split()
        pm = Image.merge("RGBA", (ImageChops.multiply(r, a),
                                  ImageChops.multiply(g, a),
                                  ImageChops.multiply(b, a), a))
        data = pm.tobytes("raw", "BGRA")
        ctypes.memmove(self._bits, data, len(data))

        rc = wintypes.RECT()
        user32.GetWindowRect(self.hwnd, ctypes.byref(rc))
        pt = POINT(rc.left, rc.top)
        sz = SIZE(W, H)
        src = POINT(0, 0)
        blend = BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
        user32.UpdateLayeredWindow(self.hwnd, None, ctypes.byref(pt),
                                   ctypes.byref(sz), self._memdc,
                                   ctypes.byref(src), 0,
                                   ctypes.byref(blend), ULW_ALPHA)

    # ---------- 消息处理 ----------
    def _proc(self, hwnd, msg, wp, lp):
        if self.debug:
            try:
                with open(self.debug, "a", encoding="utf-8") as f:
                    f.write(f"{msg:#x} wp={wp} lp={lp} locked={self.locked}\n")
            except Exception:
                pass
        if msg == WM_HOTKEY and wp == HOTKEY_ID:
            self.toggle_lock()
            return 0
        if msg == WM_TIMER:
            if wp == FLOW_TIMER_ID:
                self._frame()
                return 0
            self._tick += 1
            if self._tick % 60 == 0:      # 每分钟重新判断一次壁纸亮度
                self.dark_bg = self._detect_bg()
            if getattr(self, "weather", None) is not None:
                self._sync_weather()      # 测试参数变化时即时切换天气
            self.render()
            return 0
        if msg == WM_WINDOWPOSCHANGING:
            # 锁定时永远压在 Z 序最底部：只在桌面层展示，不遮挡任何窗口
            if self.force_top or not self.locked:
                return user32.DefWindowProcW(hwnd, msg, wp, lp)
            wpos = ctypes.cast(lp, ctypes.POINTER(WINDOWPOS)).contents
            wpos.hwndInsertAfter = HWND_BOTTOM
            wpos.flags &= ~SWP_NOZORDER
            return 0
        if msg == WM_LBUTTONDOWN and not self.locked:
            cp = POINT()
            user32.GetCursorPos(ctypes.byref(cp))
            r = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(r))
            self._drag = (cp.x - r.left, cp.y - r.top)
            user32.SetCapture(hwnd)
            return 0
        if msg == WM_MOUSEMOVE and self._drag and not self.locked:
            cp = POINT()
            user32.GetCursorPos(ctypes.byref(cp))
            x, y = cp.x - self._drag[0], cp.y - self._drag[1]
            user32.SetWindowPos(hwnd, HWND_TOPMOST, x, y, 0, 0,
                                SWP_NOSIZE | SWP_NOACTIVATE)
            return 0
        if msg == WM_LBUTTONUP and self._drag:
            user32.ReleaseCapture()
            self._drag = None
            self._save_pos()
            self.dark_bg = self._detect_bg()
            self.render()
            return 0
        if msg == WM_KEYDOWN and wp == VK_ESCAPE:
            self.quit()
            return 0
        if msg == WM_DISPLAYCHANGE:
            self.render()
            return 0
        if msg == WM_DESTROY:
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wp, lp)

    def quit(self):
        if self.locked:
            return
        self._sync_stop.set()
        if getattr(self, "weather", None) is not None:
            self.weather.close()
        self._save_pos()
        user32.UnregisterHotKey(self.hwnd, HOTKEY_ID)
        user32.DestroyWindow(self.hwnd)

    def run(self):
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))


if __name__ == "__main__":
    Widget().run()
