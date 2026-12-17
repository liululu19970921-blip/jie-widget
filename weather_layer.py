"""桌面挂件的可选适配器，Python 3 + Pillow，资源放在 weather_layers/。
只缓存当前天气和当前帧。由宿主的 _frame() 传入单调递增的秒数。
"""
import sys
from pathlib import Path

from PIL import Image, ImageChops

TYPES = {
    "晴": "sunny", "多云": "cloudy", "阴": "overcast", "雾": "fog",
    "霜": "frost", "毛毛雨": "drizzle", "冻雨": "freezing", "小雨": "rain1",
    "中雨": "rain2", "大雨": "rain3", "小雪": "snow1", "中雪": "snow2",
    "大雪": "snow3", "雷暴": "thunder",
}


def make_mask(shape, *protected):
    """仅在原挂件 render() 更新静态内容时调用。蒙版均应为同尺寸的 L 图。"""
    mask = shape.copy()
    for item in protected:
        if item is not None:
            mask = ImageChops.subtract(mask, item)
    return mask


class WeatherLayer:
    def __init__(self, folder=None):
        root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
        self.folder = Path(folder) if folder is not None else root / "weather_layers"
        self.key = None
        self.movie = None
        self.cached = None
        self.index = -1
        self.error = None

    def close(self):
        if self.movie is not None:
            self.movie.close()
        self.movie = self.cached = self.key = None
        self.index = -1

    def select(self, name):
        """接受中文或英文键。空值、未知天气及资源缺失时不显示天气层。"""
        key = TYPES.get(name, name)
        if key == self.key:
            return self.movie is not None
        self.close()
        self.error = None
        if key not in TYPES.values():
            return False
        self.key = key
        try:
            self.movie = Image.open(self.folder / (key + ".webp"))
            if self.movie.n_frames != 180 or self.movie.size != (224, 541):
                raise ValueError("天气资源的帧数或画布尺寸不匹配")
            return True
        except (OSError, ValueError, EOFError, SyntaxError) as exc:
            self.close()
            self.error = str(exc)
            self.key = key
            return False

    def apply(self, base, mask, seconds, strength=1.0):
        """输入 RGBA 原底层和 L 蒙版。返回合成图，保持原 Alpha 通道不变。"""
        if self.movie is None or strength <= 0:
            return base
        frame = int((seconds % 6) * 30) % 180
        try:
            if self.index != frame or self.cached is None or self.cached.size != base.size:
                self.movie.seek(frame)
                layer = self.movie.convert("RGBA")
                if layer.size != base.size:
                    layer = layer.resize(base.size, Image.Resampling.BILINEAR)
                self.cached, self.index = layer, frame
        except (EOFError, OSError, ValueError, SyntaxError) as exc:
            key = self.key
            self.close()
            self.key, self.error = key, str(exc)
            return base
        a = ImageChops.multiply(self.cached.getchannel("A"), mask)
        if strength < 1:
            a = a.point(lambda v: round(v * strength))
        result = Image.composite(self.cached, base, a)
        result.putalpha(base.getchannel("A"))
        return result

