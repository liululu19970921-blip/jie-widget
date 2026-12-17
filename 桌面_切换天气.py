# -*- coding: utf-8 -*-
"""测试版天气切换：把参数写入用户目录的配置，运行中的挂件 1 秒内生效。

默认挂件会自动按本机位置拉取真实天气并切换特效（无需运行本脚本）。
本脚本仅用于手动指定天气 / 预览某种特效 / 关闭特效。

用法：
    py -3.11 切换天气.py auto         # 恢复自动跟随真实天气（默认）
    py -3.11 切换天气.py 中雪          # 手动固定为某种天气
    py -3.11 切换天气.py thunder
    py -3.11 切换天气.py off           # 关闭天气特效，恢复原样

可用值（中文名或英文键均可）：
    晴 sunny / 多云 cloudy / 阴 overcast / 雾 fog / 霜 frost
    毛毛雨 drizzle / 冻雨 freezing / 小雨 rain1 / 中雨 rain2 / 大雨 rain3
    小雪 snow1 / 中雪 snow2 / 大雪 snow3 / 雷暴 thunder
"""
import os
import sys

CONFIG = os.path.expanduser("~/.holiday_countdown_weather.json")

if __name__ == "__main__":
    val = " ".join(sys.argv[1:]).strip()
    if not val:
        print(__doc__)
        raise SystemExit(0)
    with open(CONFIG, "w", encoding="utf-8") as f:
        f.write(val)
    print("已设置天气：", val)
    print("配置文件：", CONFIG)
