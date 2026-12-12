# LKTools

**MTK LK 引导镜像解包 / 魔改 / 重打包工具** —— 单文件 Windows 程序，原生窗口，不依赖浏览器，不需要安装 Python。

解包结果全部落在磁盘上的可见工作区（`.bin` / `.txt` / `.hdr` / `manifest.json`），用任何编辑器都能改，
改完一键从工作区读盘重新打包，并与原始镜像逐字节对比。

- 最新版本：**1.0.0**
- 下载：[Releases](https://github.com/jiexinb/MTK-LK-Tools/releases)
- 更新日志：[CHANGELOG.md](CHANGELOG.md)
- 详细说明：[使用说明.txt](使用说明.txt)

---

## 功能列表

### 镜像支持
| 功能 | 说明 |
| --- | --- |
| MTK LK 容器 | 自动识别 `0x58881688` 段表；兼容 header `0x200` / `0x100`、size 语义 `payload` / `total`、对齐 `16/8/4/0x200` 等魔改变体 |
| ELF 版 LK | 按 ELF 节表解析，段内字节可改，段大小不可变 |
| Preloader.bin | MMM 容器：头信息、平台名（`AND_ROMINFO_v`）、入口桩、代码/数据区、`AND_SECCTRL_v` / `AND_SECRO_v`、安全字符串报告 |

### 编辑与工作流
- **文件中心工作流**：每个镜像解包到 `LKTools-Workspace\<镜像名>_<md5前8位>\`，生成 `NN_name.bin`、`NN_name.hdr`、`NN_name.txt`、`manifest.json`、`original.img`。
- **可视化文本编辑**：`.txt` 里不是十六进制，而是 `@偏移 编码 原文` 的可读字符串，直接改文字；可缩短，空白填充处可加长；重打包优先读比 `.bin` 新的 `.txt`。
- **十六进制直接编辑**：视图内改字节，`Ctrl+S` 写回；行尾多写即加长，超出文件末尾自动延长。ASCII 列仅展示。
- **从工作区重新打包**：读盘重建容器，输出 `repacked.img`，附带改动段清单。
- **差异对比**：与 `original.img` 逐字节对比，列偏移、长度、旧值/新值。
- **撤销**：字节补丁与整包重排都可回退（最多 200 步）。

### 补丁库
- 内置 18 条特征码，按 **FastBoot / 启动校验 / DM-Verity / 系统属性 / Preloader** 分类筛选。
- 支持 `??` 通配，命中数实时显示；应用前可预览，应用后可撤销。
- 「编辑补丁库…」「导入补丁文本…」可自行扩展（格式：`2DE9F04FADF5AC5D -> 00207047  # 说明`）。
- 「批量处理已打开镜像」：对顶栏所有镜像批量应用安全补丁并导出。

### 分析工具
- **搜索 / 替换**：字符串、十六进制、通配符。
- **反汇编**：Thumb / ARM（capstone），支持从字符串回溯 `ldr/add pc` 引用与函数序言。
- **引导模式**：扫描按键组合与 Boot Mode 菜单能力，识别 `fastboot flashing unlock`、`oem unlock`、`unlock_ability`。
- **熔丝 / 安全位**：SBC、eFuse、DFD、USB2JTAG、seccfg、`AND_SECCTRL_v` 等定位，双击跳转。
- **Preloader 刷写自检**：检查 MMM 头、ROM_INFO / SECCTRL / SECRO、改动量、`sbc_en` 分支。

### 桌面体验
- **多文档**：顶栏下拉切换多个镜像，互不干扰；适合批量制作。
- **拖拽导入**：把 `lk.img` / `preloader.bin` 拖到窗口或 exe 图标上，支持多个。
- **会话恢复**：退出时保留工作区，下次启动自动恢复打开的镜像（`session.json`）。
- **关闭即清理**：关闭单个工程直接删除其工作区目录；退出程序时询问是否清空全部工作区。
- **原生 Tkinter 界面**：深色主题，不启动浏览器、不起 HTTP 服务。

---

## 使用方法

### 1. 打开镜像

双击 `LKTools.exe`；或把 `lk.img` / `preloader.bin` 拖到 exe / 窗口里。
拖拽没反应时：不要用「以管理员身份运行」（Windows UIPI 会拦截拖拽），改为拖到 exe 图标上，或点「打开镜像」多选。

首次启动会把运行时自解压到 `%LOCALAPPDATA%\LKTools\`（约 30 MB，1 秒内），之后直接复用，不再解压。

### 2. 解包到工作区

打开后自动解包到 **exe 所在目录** 的 `LKTools-Workspace\<镜像名>_<md5前8位>\`：

```
original.img        原始镜像备份（回滚 / 对比）
00_lk.hdr           第 0 段段头
00_lk.bin           第 0 段载荷
00_lk.txt           可视化字符串视图（推荐编辑）
manifest.json       段表、偏移、MD5
repacked.img        重新打包结果
```

### 3. 改内容

- 改屏幕文字 / 警告：直接编辑 `00_lk.txt`，或到「文本 / 提示」页搜索关键词后双击定位再写入。
- 改字节：到「十六进制」页改数字，`Ctrl+S` 写回；行尾多写字节就是加长写入。
- 改校验 / 警告行为：到「补丁库」页选分类，应用条目前先看命中数，应用后可撤销。

### 4. 重新打包并导出

点「从工作区重新打包」，再用「差异对比」核对只改了预期位置，最后导出 `repacked.img`。

### 5. 关闭

- 关闭单个工程：**删除该工程的工作区目录**（不是只从列表移除）。
- 退出程序：询问是否清理全部工作区；选「否」则保留，下次启动自动恢复。

> 刷机有变砖风险，务必保留 `original.img` 与原机备份；改完先对比再刷。

---

## 体积与启动

| 项目 | 数值 |
| --- | --- |
| 单文件 EXE | **10.9 MB** |
| 首次自解压 | 约 0.6 秒 / 1020 个文件 / 30.2 MB |
| 缓存后启动 | 直接复用 `%LOCALAPPDATA%\LKTools\v<size>\`，零解压 |

优化手段：payload 改 deflate 压缩 + 自写 raw DEFLATE 解压器（启动器内置，无外部 DLL）；
裁掉 `python.cat`、`python.exe`、`_socket`、`_bz2`、`_lzma` 等无用组件；
`python311.zip` 裁掉 asyncio / email / http / unittest / lib2to3 等全部用不到的包。

---

## 构建

需要 Linux + mingw-w64（`x86_64-w64-mingw32-gcc`、`x86_64-w64-mingw32-windres`）：

```bash
python3 build/build_exe.py            # 首次会下载 Python 3.11 embeddable 与 capstone wheel
python3 build/build_exe.py --no-download
```

产物在 `dist/`：

- `LKTools.exe` —— 单文件程序（启动器 + `payload.zip` + 24 字节尾部）
- `LKTools-1.0.0-win64.zip` —— 发布包（exe + 使用说明 + 补丁库）
- `LKTools-1.0.0-source.zip` —— 源码包

## 目录结构

```
lktools_app.py       原生 Tkinter 界面（主程序）
server.py            容器解析 / 补丁 / 重打包 / 分析核心（也可 python3 server.py --open 跑 Web 版）
signatures.json      内置补丁库
static/              Web 版前端（原生 GUI 不需要）
build/launcher.c     自解压启动器（store + deflate）
build/inflate.c      极简 raw DEFLATE 解压器
build/test_inflate.c inflate 自测程序
build/build_exe.py   打包脚本
```

---

## 限制与风险

- `eFuse` 是一次性熔丝，软件只能绕过检查、不能恢复；SBC / DFD 等代码分支没有符号表，本工具不生成不可靠的分支补丁。
- 「解锁 Fastboot 访问」只解锁 fastboot 模式访问，**不是解锁 BL**。`fastboot flashing unlock` 本来就存在时，被拒通常是 `oeminfo` 的 `unlock_ability` 为 0（分区数据，不在 `lk.img` 里）。
- 修改后的镜像没有厂商签名，能否通过校验取决于设备安全策略；部分设备需先用 mtkclient 处理 seccfg。
- 复杂情况（Boot Mode 菜单没编译进来、SBC 已熔断）只能改 LK 源码重编，字节补丁无能为力。

## 致谢与许可

- fastboot / 警告屏特征码部分集成自 [R0rt1z2/lkpatcher](https://github.com/R0rt1z2/lkpatcher)（GPL-3.0-or-later）。
- 本项目以 **GPL-3.0-or-later** 发布，见 [LICENSE](LICENSE)。

仅供个人学习与设备维护使用，请自行承担风险。
