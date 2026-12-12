# LKTools

**MTK LK 引导镜像解包 / 魔改 / 重打包工具** —— 单文件 Windows 程序，原生窗口，不依赖浏览器、不需要装 Python。

解包结果全部落在磁盘上的可见工作区（`.bin` / `.txt` / `.hdr` / `manifest.json`），
可以用任何编辑器改，再一键从工作区读盘重新打包，并与原始镜像逐字节对比。

## 功能

- **容器解析**：自动识别 MTK LK 容器（`0x58881688`，header 0x200/0x100，size 语义 payload/total，
  对齐 16/8/4/0x200 等魔改变体），也支持 ELF 版 LK 与 `preloader.bin`（MMM 格式）。
- **文件中心工作流**：每个镜像解包到 `LKTools-Workspace\<镜像名>_<md5前8位>\`，
  每段生成 `NN_name.bin`、`NN_name.hdr`、`NN_name.txt`（可视化字符串视图）、`manifest.json`。
- **可视化文本编辑**：直接改 `.txt` 里的字符串（可缩短，空白填充处可加长），重打包时优先读比 `.bin` 新的 `.txt`。
- **十六进制编辑**：视图内直接改字节、`Ctrl+S` 写回，支持加长写入（自动延长文件）。
- **补丁库**：18 条内置特征码，按 FastBoot / 启动校验 / DM-Verity / 系统属性 / Preloader 分类筛选；
  支持导入自定义补丁文本，全部补丁可撤销。
- **分析能力**：Thumb/ARM 反汇编（capstone）、字符串与 `ldr/add pc` 引用定位、函数序言回溯、
  引导模式检测、熔丝/安全位扫描、Preloader 刷写自检、与原始镜像差异对比。
- **多文档**：顶栏切换多个镜像，互不干扰；支持拖拽导入、批量应用补丁并导出。
- **会话恢复**：关闭程序时保留工作区，下次启动自动恢复打开的镜像列表（`session.json`）。
- **关闭即清理**：关闭单个工程会删除该工程的工作区目录；退出程序时询问是否清空全部工作区。

## 体积与启动

| 项目 | 数值 |
| --- | --- |
| 单文件 EXE | **10.9 MB**（此前 store 版 35.1 MB，-69%） |
| 首次自解压 | 约 0.6 秒（内置 raw DEFLATE 解压器） |
| 缓存后启动 | 直接复用 `%LOCALAPPDATA%\LKTools\v<size>\`，不再解压 |

优化手段：payload 改用 deflate 压缩 + 自写 inflate；裁掉 `python.cat`、`python.exe`、
`_socket`、`_bz2`、`_lzma` 等无用组件；`python311.zip` 裁掉 asyncio / email / http / unittest /
lib2to3 等全部用不到的包。

## 使用

1. 双击 `LKTools.exe`，或把 `lk.img` / `preloader.bin` 拖到 exe 或窗口里（支持多选）。
2. 首次启动自解压运行时到 `%LOCALAPPDATA%\LKTools\`。
3. 打开镜像后自动解包到 exe 同级的 `LKTools-Workspace\`。
4. 改完点「从工作区重新打包」，用「差异对比」核对改动，再导出 `repacked.img`。

> 拖拽无反应时不要用“以管理员身份运行”（Windows UIPI 会拦截拖拽），
> 可改为把文件拖到 exe 图标上，或点「打开镜像」。

详细说明见 [使用说明.txt](使用说明.txt)。

## 构建

需要 Linux + mingw-w64（`x86_64-w64-mingw32-gcc`、`x86_64-w64-mingw32-windres`）：

```bash
python3 build/build_exe.py            # 首次会下载 Python 3.11 embeddable 与 capstone wheel
python3 build/build_exe.py --no-download
```

产物：

- `dist/LKTools.exe` —— 单文件程序（启动器 + `payload.zip` + 24 字节尾部）
- `dist/LKTools-1.0.0-win64.zip` —— 发布包
- `dist/LKTools-1.0.0-source.zip` —— 源码包

结构说明：

```
lktools_app.py       原生 Tkinter 界面（主程序）
server.py            容器解析 / 补丁 / 重打包 / 分析核心（也可单独 python3 server.py --open 跑 Web 版）
signatures.json      内置补丁库
static/              Web 版前端（原生 GUI 不需要）
build/launcher.c     自解压启动器（store + deflate）
build/inflate.c      极简 raw DEFLATE 解压器
build/build_exe.py   打包脚本
```

## 限制与风险

- 刷机有变砖风险，务必保留 `original.img` 与原机备份。
- `eFuse` 是一次性熔丝，软件只能绕过检查，不能恢复；SBC / DFD 等代码分支没有符号表，本工具不生成
  不可靠的分支补丁。
- 「解锁 Fastboot 访问」只解锁 fastboot 模式访问，**不是解锁 BL**。
  `fastboot flashing unlock` 本身存在于 LK 时，被拒通常是 `oeminfo` 的 `unlock_ability` 为 0，
  属于分区数据，不在 `lk.img` 内。
- 修改后的镜像没有厂商签名，能否通过校验取决于设备安全策略。

## 致谢与许可

- fastboot / 警告屏特征码部分集成自 [R0rt1z2/lkpatcher](https://github.com/R0rt1z2/lkpatcher)（GPL-3.0-or-later）。
- 本项目以 **GPL-3.0-or-later** 发布，见 [LICENSE](LICENSE)。

仅供个人学习与设备维护使用，请自行承担风险。
