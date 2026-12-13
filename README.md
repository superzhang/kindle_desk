# Kindle Desk · 老 Kindle 模块化桌面看板

把闲置的老 Kindle，变成可以每天使用的墨水屏桌面看板。

天气、日程、待办、倒数日、农历节气、资讯和番茄钟，直接运行在 Kindle 上。安装完成后，电脑可以关机。

<img src="docs/images/cover.png" alt="老 Kindle 重新上岗：桌面墨水屏看板宣传效果图" width="560">

> 宣传图为设备效果示意，屏幕使用虚构示例数据。

**当前版本 v1.0.0** · [更新记录与实机实测](CHANGELOG.md)

> **原项目**：[fangheihei-137/kindle-desk](https://github.com/fangheihei-137/kindle-desk) —— 这套看板从界面设计、模块体系到越狱侧的适配，绝大部分都是上游作者从零做出来的。本仓库只是在其 v2.0.0 基础上按个人习惯改的分支，功能思路与代码骨架都来自原作者，特此致谢。想了解原版、给原作者提反馈或参与上游开发，请去上面的地址。

## 这个仓库改了什么

从 v1.0.0 重新起版，改动集中在「一屏能看多少」和「待机能不能看下去」两件事上，功能面与上游一致，逐条差异见 [更新记录](CHANGELOG.md)。

## 能做什么

| 功能 | 使用方式 |
| --- | --- |
| 四槽位自由布局 | 左上、右上、中部、底部四个区域各选一个模块，可选天气、室内环境、日程、待办、倒数日、金融资讯、综合新闻、RSS、微博热搜、抖音热搜、AI 用量与余额、图片，或留空。 |
| 天气与七天预报 | 首页查看温度；点击天气查看未来预报。按网络出口估算城市，也可手动设置。 |
| 日程与日历 | 底部通栏两列共七条即将到来的日程；点击日期或日程进入列表、月历。 |
| 待办事项 | 勾选方框完成，后续待办自动补位，完成记录仍可查看。 |
| 倒数日 | 纪念日、截止日期、旅行出发；最多 12 个，过去的日期显示「已过 N 天」。 |
| 室内环境 | 接本机 Home Assistant，读取温度、湿度、PM2.5、CO₂、VOC；只发 GET，不会去动灯或空调。 |
| 每日一句 | 内置励志与哲思，可接入「今日诗词」联网取句，或选「整首诗词」：内置唐诗、宋词三百首，每天一首完整的诗，离线可用；同一天恒定，手机页可换一句、换一首。 |
| 待机桌面 | 电源键休眠/唤醒；日历版式（天气带、室内环境、名言或整首诗、日程大日历）或诗词版式（天气横带，大幅整首诗竖排、作者落款在右），也可全屏图片。诗再长也整首显示。 |
| 番茄钟 | 点时间进入，默认 45 分钟，可设 5–180 分钟；圆环随时间顺时针消失。 |
| 农历与节气 | 日期下方显示农历，星期上方显示当日节日或节气，断网可用。 |
| 本机输入 | 看板内直接填写，支持离线拼音、英文、数字；无需切换浏览器。 |
| 手机管理 | 扫码编辑日程/待办/倒数日/RSS，选模块，上传图片，看诗词与室内环境状态。 |
| 墨水屏刷新 | 启动全刷，随后每 10 次实际画面变化全刷一次，减少残影。 |
| 无线更新 | 打开手机连接页后，电脑可在同一局域网更新程序，保留日程和待办。 |

天气、资讯、RSS、今日诗词需要互联网；日程、待办、倒数日、计时、农历与整首诗词在本地运行。室内环境需要局域网内有一台 Home Assistant。手机管理需要局域网互通。

看板显示与系统待机分开：短按电源键进入待机，运行中的番茄钟保持前台。待机期间 Wi-Fi 关闭、所有网络循环挂起，画面不会自己刷新，唤醒后才更新。详见 [待机实测与限制](CHANGELOG.md)。

## 一屏能放多少

四个槽位的高度不同，能塞的条目数也不同（日程与倒数日在通栏里排两列）：

| 槽位 | 位置 | 日程 | 资讯 / 倒数日 | 待办 |
| --- | --- | --- | --- | --- |
| `top_left` | 左上 | 3 | 5 | 3 |
| `top_right` | 右上 | 3 | 5 | 3 |
| `middle` | 中部通栏 | 10 | 6 | 6 |
| `bottom` | 底部通栏 | 7 | 4 | 4 |

底部右下的手机、设置、退出三个图标只占图形本身，不画外框；列表会按坐标避让这一块，不会被压住。

## 开始之前

这是一套**已越狱 Kindle 上的看板应用**，不是通用越狱工具，也不是任意 Kindle 都能直接安装的商店应用。

目前实测机型：**Kindle Voyage，固件 5.13.6**，物理分辨率 1072×1436。布局仍按 600×800 的逻辑坐标绘制，再整体放大到真实像素，因此其他 600×800 / 更高分辨率的 6 寸机型在原理上同样适用；上游基线曾在 **Kindle Basic 7 / KT2（2014），固件 5.12.2.2** 上验证。其他机型未逐一验证。

安装前需要准备兼容的越狱/启动器，以及带 Pillow 的 Kindle Python 3.9 运行环境。

**先看 [安装指南](docs/INSTALL.md)**，确认型号和环境，再复制程序。完整操作见 [使用说明](docs/USAGE.md)，遇到问题见 [常见问题](docs/FAQ.md)。

## 首次安装

电脑安装 Python 3.9 或更高版本，下载仓库并解压。按安装指南准备好 Kindle 的 Python 环境，退出 Kindle 上的其他全屏应用后接入 USB。

**[下载完整项目 ZIP](https://github.com/superzhang/kindle_desk/archive/refs/heads/main.zip)** · [安装指南](docs/INSTALL.md)

```sh
python -m pip install -r requirements.txt
python install.py --check
python install.py F:/
```

`F:/` 只是示例，请换成你的 Kindle 磁盘根目录。macOS / Linux 传入实际挂载目录即可（macOS 上如果分区没有自动挂载，先 `diskutil mount` 再传入 `/Volumes/Kindle`）。安装工具只接受含 `documents` 和 Kindle Python 运行环境的目录，遇到已有看板会停止，不会把旧日程替换成空数据。

完成后安全弹出，连接 Wi-Fi，在书库打开 `IndependentDashboard`；若你的启动环境不支持书库脚本入口，从 KUAL 菜单打开 **Kindle Desk**。初次启动日程、待办为空，点手机图标扫码或用本机加号添加。

## 画面预览

以下均为示例数据，全部由 `python scripts/render_demo.py` 按实测机分辨率 1072×1436 生成，不含任何真实日程。

<img src="docs/images/features.png" alt="一台老 Kindle 的六种新用途：桌面看板、待机桌面与整句诗词" width="560">

| 首页（默认四槽位） | 待机：月历与整句名言 | 待机：诗词版式，整首诗竖排 |
| --- | --- | --- |
| ![首页](docs/images/dashboard.png) | ![待机整句](docs/images/standby-quote.png) | ![整首词](docs/images/standby-poem.png) |

| 待机大日历 | 底槽倒数日 | 中部室内环境 |
| --- | --- | --- |
| ![待机大日历](docs/images/standby-calendar.png) | ![倒数日](docs/images/dashboard-countdown.png) | ![室内环境](docs/images/dashboard-home.png) |

| 日历 | 天气与七天预报 | 模块选择 |
| --- | --- | --- |
| ![日历](docs/images/calendar.png) | ![天气](docs/images/weather.png) | ![模块选择](docs/images/modules.png) |

| 番茄钟设置 | 番茄钟进行中 | 本机输入 |
| --- | --- | --- |
| ![番茄钟设置](docs/images/timer-setup.png) | ![番茄钟进行中](docs/images/timer-running.png) | ![本机输入](docs/images/native-input.png) |

## 数据和项目结构

```text
kindle-standalone/   Kindle 应用、字体、离线拼音和二维码组件
  app.py             主循环、设置接口、各后台抓取循环
  renderer.py        全部画面绘制（首页、模块、待机、详情）
  layout.py          四槽位定义、模块清单、各槽位的条目容量与避让
  store.py           数据读写、字段校验、默认设置
  quotes.py          每日一句：内置励志/哲思、祝福语与节日映射
  poetry.py          今日诗词接口，当天缓存与限流退避
  anthology.py       内置整首诗词库（poems.json）：按日期取诗、换一首
  countdowns.py      倒数日数据
  feeds.py           RSS / Atom 订阅
  homeassistant.py   Home Assistant 传感器只读接入
  phone.py           手机管理页
  check_*.py         六套回归：槽位、室内环境、手机页、待机、诗词、整首诗词上屏
extensions/         KUAL 启动入口
install.py          首次 USB 安装（已有安装会拒绝覆盖）
docs/               安装指南、使用说明、示例画面
scripts/            示例画面与公开包构建工具
tests/              数据保存、触摸、刷新、更新恢复等回归检查
```

每台设备首次安装时生成随机连接凭据。私有数据保存在设备的 `kindle-standalone/data/`；Home Assistant 的地址与令牌单独存在 `data/home.json`（0600），不进日程数据，手机端读日程时不会顺带把令牌吐出来。电脑无线更新的凭据保存在本地 `wireless-device.json`，Wi-Fi 凭据在 `wifi.conf`。这些都被 Git 忽略，也不会打进公开发布包。不要公开自己设备的连接二维码。

没有账号系统或云端日程服务。程序联网获取天气、按 IP 估算城市、读取资讯与诗句；第三方数据服务的可用性会影响这些内容。

## 开发与贡献

```sh
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python scripts/render_demo.py
python scripts/build_release.py
```

本版新增的六套回归可直接运行，都不依赖线上接口（诗词用本地 HTTP 桩冒充接口）：

```sh
cd kindle-standalone
python check_slots.py     # 槽位组合、条目容量、图标点击区与避让
python check_home.py      # 室内环境：假 HA 服务器 + 真实出帧
python check_phone.py     # 手机管理页表单不互相覆盖
python check_standby.py   # 待机版式：文字坐标断言，不靠肉眼看图
python check_poetry.py    # 诗词取词、缓存、限流退避、待机绘制
python check_poems.py      # 整首诗词：词库每一首 × 每种待机版式，逐句画全、不出界
```

Python 源码兼容 3.9。桌面端可执行 `python kindle-standalone/app.py --preview` 启动本地预览服务，生成的图像位于 `kindle-standalone/data/preview.png`；此模式不验证 Kindle 硬件接口。想按真实屏幕尺寸出图，设 `KINDLE_SCREEN=1072x1436`。

欢迎反馈其他机型的适配情况。提交问题时写明型号、固件、启动方式和现象，日志中请去掉连接凭据及个人日程。

## 许可与致谢

本项目原创代码使用 [MIT License](LICENSE)。第三方字体、词库和库继续使用各自许可，见 [第三方组件说明](THIRD_PARTY_NOTICES.md)。

**最要感谢的是原项目作者 [fangheihei-137](https://github.com/fangheihei-137/kindle-desk)**。这个看板能在老 Kindle 上跑起来，靠的是上游把 eips 显示、触摸上报、休眠唤醒、手机管理这一整套脏活都趟了一遍；四槽位、待机、诗词这些改动，也只是在他打好的地基上添了几块砖。原项目地址：<https://github.com/fangheihei-137/kindle-desk>。

同时感谢 KindleModding、NiLuJe、Rime、Adobe 思源字体、lunar-python、Open-Meteo、今日诗词、chinese-poetry，以及相关开源社区。Kindle 是 Amazon 的商标，本项目为社区项目，与 Amazon 无关联。
