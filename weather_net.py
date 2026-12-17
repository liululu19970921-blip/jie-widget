# -*- coding: utf-8 -*-
"""联网天气：IP 定位 + Open-Meteo（免费、免密钥），映射为挂件的 14 种天气。

- 定位：ipinfo.io 取经纬度，缓存 7 天；可用 place 文件手动覆盖。
- 天气：Open-Meteo current=weather_code,temperature_2m...
- 结果：写 ~/.holiday_countdown_weather_auto.json，带时间戳。
- 回退：拉取失败沿用上次结果；超过 2 小时未成功 → 无特效（晴天）。
- 晴天（code 0）默认不显示任何特效；低温晴朗清晨推断为霜。
"""
import datetime
import json
import os
import time
import urllib.request

AUTO_CACHE = os.path.expanduser("~/.holiday_countdown_weather_auto.json")
LOC_CACHE = os.path.expanduser("~/.holiday_countdown_weather_loc.json")
PLACE_FILE = os.path.expanduser("~/.holiday_countdown_weather_place.json")

LOC_TTL = 7 * 24 * 3600      # 定位缓存有效期
AUTO_TTL = 2 * 3600          # 天气结果超过 2 小时视为过期 → 无特效
FETCH_INTERVAL = 1800        # 拉取间隔 30 分钟

_UA = {"User-Agent": "Mozilla/5.0 (HolidayCountdown)"}


def _get_json(url, timeout=8):
    req = urllib.request.Request(url, headers=_UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read(500000).decode("utf-8"))


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _write_json(path, obj):
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False)
        os.replace(tmp, path)
    except Exception:
        pass


def resolve_location():
    """返回 (lat, lon, place_desc)。手动坐标 > 定位缓存 > IP 定位。"""
    place = _read_json(PLACE_FILE)
    if place:
        try:
            return (float(place["latitude"]), float(place["longitude"]),
                    str(place.get("name") or "指定位置"))
        except Exception:
            pass
    loc = _read_json(LOC_CACHE)
    if loc and time.time() - float(loc.get("ts", 0)) < LOC_TTL:
        try:
            return (float(loc["lat"]), float(loc["lon"]),
                    str(loc.get("city") or "缓存位置"))
        except Exception:
            pass
    data = _get_json("https://ipinfo.io/json")
    lat_s, lon_s = str(data["loc"]).split(",")[:2]
    lat, lon = float(lat_s), float(lon_s)
    city = str(data.get("city") or "")
    _write_json(LOC_CACHE, {"lat": lat, "lon": lon, "city": city, "ts": time.time()})
    return lat, lon, city or "当前位置"


# WMO weather_code → 中文天气名（与 weather_layer.TYPES 的键一致）
_CODE_MAP = {
    0: None,                                   # 晴：无特效
    1: "多云", 2: "多云",
    3: "阴",
    45: "雾", 48: "雾",
    51: "毛毛雨", 53: "毛毛雨", 55: "毛毛雨",
    56: "冻雨", 57: "冻雨", 66: "冻雨", 67: "冻雨",
    61: "小雨", 63: "中雨", 65: "大雨",
    80: "小雨", 81: "中雨", 82: "大雨",
    71: "小雪", 77: "小雪", 73: "中雪",
    75: "大雪", 85: "小雪", 86: "大雪",
    95: "雷暴", 96: "雷暴", 99: "雷暴",
}


def wmo_to_weather(code, temp=None, hour=None):
    """把 WMO code 映射成 14 种天气之一；晴天返回 None。低温晴朗清晨推断为霜。"""
    try:
        code = int(code)
    except Exception:
        return None
    name = _CODE_MAP.get(code)
    if name is None and code == 0:
        # 霜：晴/少云 + 低温 + 清晨，条件较严格，避免冬天整天挂霜
        try:
            t = float(temp)
        except Exception:
            t = 99
        if t <= 1 and hour is not None and 4 <= int(hour) <= 9:
            return "霜"
        return None
    return name


def fetch_weather():
    """拉取一次真实天气并写缓存，返回 dict。失败抛异常由调用方处理。"""
    lat, lon, place = resolve_location()
    url = ("https://api.open-meteo.com/v1/forecast"
           f"?latitude={lat}&longitude={lon}"
           "&current=weather_code,temperature_2m,precipitation,rain,snowfall"
           "&timezone=auto")
    data = _get_json(url)
    cur = data.get("current") or {}
    code = cur.get("weather_code")
    temp = cur.get("temperature_2m")
    try:
        hour = datetime.datetime.fromisoformat(cur["time"]).hour
    except Exception:
        hour = datetime.datetime.now().hour
    name = wmo_to_weather(code, temp, hour)
    result = {"name": name, "code": code, "temp": temp, "place": place,
              "time": cur.get("time"), "ts": time.time()}
    _write_json(AUTO_CACHE, result)
    return result


def auto_weather():
    """读取自动天气结果；无缓存或过期返回 None（无特效）。"""
    d = _read_json(AUTO_CACHE)
    if not d:
        return None
    try:
        if time.time() - float(d.get("ts", 0)) > AUTO_TTL:
            return None
    except Exception:
        return None
    return d.get("name") or None


def should_fetch():
    """是否该拉取（后台每 60 秒检查一次，实际 30 分钟一次）。"""
    d = _read_json(AUTO_CACHE)
    if not d:
        return True
    try:
        return time.time() - float(d.get("ts", 0)) >= FETCH_INTERVAL
    except Exception:
        return True
