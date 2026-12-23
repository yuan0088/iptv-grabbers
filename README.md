# IPTV 组播源探测工具

基于 PySide6 的 Windows 桌面工具，通过 udpxy 代理探测组播源有效性，并导出播放列表。无浏览器、无 Web 服务。

## 功能

- 按网段 CIDR + 端口范围扫描，或按预置端口规律精准扫描，支持「一键抓取全部三段」
- 加载内置频道表匹配频道名，也可手动导入自定义 JSON 频道表（首次启动静默加载默认表，不弹框）
- 并发数与请求间隔可控，默认并发 2、间隔 0.2s
- 导出 M3U / TXT / 纯组播地址三种格式
- 附带独立命令行脚本 `app/identify_unknown.py`，从 MPEG-TS 的 SDT/PMT 解析真实频道名

## 环境

- Python 3.13
- PySide6：`pip install PySide6`
- 仅打包时需要 PyInstaller：`pip install pyinstaller`

## 运行

```bash
python app/desktop.py
```

启动后在界面填入你的 udpxy 地址（`host:port`），默认值为 `192.168.0.10:10800`。udpxy 格式为 `http://<udpxy>/rtp/<ip>:<port>`。

独立识别脚本：

```bash
python app/identify_unknown.py <udpxy host:port> <ip>:<port> ...
```

## 运行截图

![运行截图](docs/screenshot.png)

## 打包

```bash
python -m PyInstaller "IPTV组播源探测工具.spec" --noconfirm --clean
```

产物在 `dist/`。spec 内已配置瘦身规则，剔除不用的 Qt 资源与插件，保留全部核心 DLL。

## 配置

`data/config.json`：

```json
{
  "udpxy": "192.168.0.10:10800",
  "cidr": "239.69.2.0/24",
  "ports": "11154-11490",
  "workers": 2
}
```

`data/iptv_channels.json` 为内置频道表模板，`channels` 每条含 `ip`、`port`、`name`、`group`、`epg` 等字段，程序实际读取 `ip/port/name/group/epg`。

> **示例数据说明**：仓库内的频道表为**示例数据、非正式数据**，所有 IP 均为 RFC 5737 文档保留地址（`192.0.2.x`），不可用于实际播放。请按自己的网络环境替换为合法可用的组播源。

## 许可与免责

本项目采用 MIT 许可证，详见 [LICENSE](LICENSE)。

**用途限定**：本工具仅用于自有或已获授权网络内的组播连通性测试、网络调试与技术学习。使用者须确保对目标网络及组播资源拥有合法访问权限。

**功能边界**：本工具仅作为 udpxy 代理的前端，执行 HTTP 请求、MPEG-TS 解析与播放列表格式化；不包含任何解密、鉴权绕过、破解、内容存储或转发功能。

**数据说明**：内置频道表与网段预设仅为技术示例与配置模板，由使用者自行核对、维护或替换；作者不保证其准确性、时效性、完整性或合法性，亦不提供任何内容服务。

**责任声明**：使用本工具前，请自行确认所在地区的法律法规及所属网络服务协议是否允许相关操作。本工具按现状提供，作者不对使用或改编它产生的后果承担责任；因自身网络环境或使用方式引发的纠纷，请自行处理。本工具为独立个人项目，与任何运营商无关联。

**权利处置**：如相关权利人认为仓库内数据不妥，请通过 GitHub Issue 联系，将及时处理。

**依赖许可**：PySide6 采用 LGPL-3.0 / GPL-3.0 双许可，打包分发时请遵守其许可条款及 PyInstaller 相关例外。

## 关于

<h1 align="center">:cn: :octopus: Hi 👋</h1>
<p align="center">
  <img src="https://img.shields.io/badge/-JAVA-%257A143?logo=JAVA&amp;style=for-the-badge&amp;logoColor=black" alt="JAVA">
  <img src="https://img.shields.io/badge/-Android-%233776AB?logo=Android&amp;style=for-the-badge&amp;logoColor=white" alt="Android">
  <img src="https://img.shields.io/badge/-Javascript-%233776AB?logo=Javascript&amp;style=for-the-badge&amp;logoColor=black" alt="Javascript">
  <img src="https://img.shields.io/badge/-Ext.js-%234FC08D?logo=Extjs&amp;style=for-the-badge&amp;logoColor=white" alt="Ext.js">
</p>
🤗 你好~ 我是一名全栈开发工程师，喜欢折腾，热爱编程，开源有我。
🌈 闲暇之余，听摇滚乐，但不偏颇，也听点古典。看电影，也看点理论书，勤快，但也懒散；快乐，但也为许多事情深感痛苦和愤怒；安静，但也聒噪。
