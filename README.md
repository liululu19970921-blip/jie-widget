# 节 · 节假日倒计时桌面挂件

一个 Windows 桌面挂件：竖版「符箓」风格，显示距下一个法定节假日的天数与时分秒，并叠加实时天气特效。默认停留在桌面层、不置顶、锁定后鼠标穿透，不出现在任务栏与 Alt+Tab。

![符箓挂件](节.ico)

## 功能

- **节假日倒计时**：天数 + 时分秒实时走秒，节假日安排每天从网络拉取本年与次年数据并缓存
- **自动校时**：每小时用 HTTP `Date` 头校准时间，无网络时回退系统时间
- **日期信息**：公历日期、星期、农历、节气、生肖（按公历年切换），生肖剪影随年份点亮
- **气象特效**：14 种天气（晴 / 多云 / 阴 / 雾 / 霜 / 毛毛雨 / 冻雨 / 小雨 / 中雨 / 大雨 / 小雪 / 中雪 / 大雪 / 雷暴），默认按本机位置自动获取真实天气，每 30 分钟更新
  - 云雨雪雾在符箓**背面**透过毛玻璃呈现；雷电是唯一在符箓**表面**渲染的特效
  - 晴天无特效；断网/超时自动退回无特效，不影响倒计时
- **符箓视觉**：多彩渐变 + 含蓄流光、微风摆动、12 生肖暗金剪影、五角星、太极印、逐像素透明、2× 超采样
- **交互**：`Ctrl + Alt + H` 切换锁定 / 解锁，解锁后可拖动，解锁态按 `Esc` 退出
- **开机自启**：注册表 `HKCU\...\Run`（安装时手动配置，见下）

## 运行

```bash
# 需要 Python 3.11 + Pillow + cnlunar
pip install pillow cnlunar
python holiday_countdown.pyw
```

打包后的 `节.exe` 为单文件，需与 `weather_layers\` 目录放在同一目录。

## 天气模式

默认自动跟随真实天气。手动控制：

```bash
python 桌面_切换天气.py auto      # 恢复自动（默认）
python 桌面_切换天气.py 大雨       # 手动固定为某种天气
python 桌面_切换天气.py off        # 关闭特效
```

等价方式：写 `~/.holiday_countdown_weather.json`（内容为中文名 / 英文键 / `auto` / `off`），运行中的挂件 1 秒内生效。也可用环境变量 `HC_WEATHER`。

天气数据源：
- 定位：`ipinfo.io`（IP 定位，经纬度缓存 7 天）；可用 `~/.holiday_countdown_weather_place.json` 写 `{"latitude":31.86,"longitude":117.28,"name":"合肥"}` 手动指定
- 天气：`Open-Meteo`（免费、免密钥），读 `weather_code` 映射为 14 种特效

## 打包

```bash
py -3.11 -m PyInstaller --clean --noconfirm 节.spec
```

`天气测试版.spec` 为外置天气资源版本：`节.exe` 与 `weather_layers\` 同目录即可加载。

## 目录结构

| 文件 | 说明 |
|---|---|
| `holiday_countdown.pyw` | 主程序：窗口、渲染、倒计时、校时、热键、后台同步 |
| `weather_layer.py` | 天气特效渲染适配器（透明 WebP 分层 + 蒙版裁切） |
| `weather_net.py` | 联网天气：定位、拉取、WMO 代码映射、缓存与回退 |
| `weather_layers/` | 14 个 180 帧透明 WebP 动画（特效资源） |
| `fonts_sub/` | 开源字体子集（节日艺术字体） |
| `zodiac_icons.png` | 十二生肖剪影图集 |
| `桌面_切换天气.py` | 天气切换助手 |
| `节.ico` / `节.spec` | 图标与 PyInstaller 打包配置 |

## 字体授权

`fonts_sub/` 中的字体均来自 Google Fonts，采用 **SIL Open Font License 1.1**，可免费商用与再分发：

ZCOOL KuaiLe / XiaoWei / QingKeHuangYou（站酷系列）、MaShanZheng（马善政）、LongCang（龙藏）、ZhiMangXing（志莽行书）、Smiley Sans（得意黑）、Barlow Condensed、Bebas Neue。

生肖剪影图集 `zodiac_icons.png` 为项目内部绘制素材。

## 许可

源码可自由使用与修改；字体与素材遵循各自的开源许可证（见上）。天气数据来自 Open-Meteo 与 ipinfo.io，请遵守其服务条款。
