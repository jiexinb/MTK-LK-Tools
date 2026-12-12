# 更新日志

## 1.0.0

首个正式版。相对于早期 1.2.x 预览版，这一版把界面、工作流、体积全部重做。

### 新增

- **原生桌面界面**：Tkinter 单文件程序，不再启动浏览器、不再起 HTTP 服务。
- **文件中心工作流**：解包到可见工作区（`.bin` / `.hdr` / `.txt` / `manifest.json`），任意编辑器可改，一键读盘重打包。
- **可视化文本编辑**：`00_lk.txt` 直接改字符串，支持加长（空白填充直接占用，否则弹窗确认）。
- **十六进制直接编辑**：视图内改字节、`Ctrl+S` 写回、支持加长写入。
- **多文档**：顶栏切换多个镜像，互不干扰；支持批量应用补丁并导出。
- **拖拽导入**：支持一次拖入多个 `lk.img` / `preloader.bin`。
- **会话恢复**：退出时保留工作区，下次启动自动恢复打开的镜像列表。
- **补丁库分类**：FastBoot / 启动校验 / DM-Verity / 系统属性 / Preloader 五类筛选，18 条内置特征码。
- **引导模式分析**：按键组合、Boot Mode 菜单、`fastboot flashing unlock` / `oem unlock` / `unlock_ability` 识别。
- **熔丝 / 安全位页**：SBC、eFuse、DFD、USB2JTAG、seccfg、`AND_SECCTRL_v` 定位与说明。
- **Preloader 支持**：MMM 解析、平台名 / 入口 / 安全结构、安全字符串报告、刷写自检。
- **差异对比**：与 `original.img` 逐字节对比，列偏移 / 长度 / 旧值 / 新值。

### 变更

- 项目更名为 **LKTools**：窗口标题、EXE 名、工作区目录（`LKTools-Workspace`）、缓存目录（`%LOCALAPPDATA%\LKTools`）、版本元数据、文档同步更新。
- 关闭单个工程改为 **删除该工程的工作区目录**（此前仅从列表移除），并同步 `session.json`。
- 退出程序时仍询问是否清理全部工作区；选「否」则保留并支持下次恢复。

### 优化

- **单文件 EXE 从 35.1 MB 降到 10.9 MB（-69%）**：payload 改用 deflate 压缩，启动器内置自写 raw DEFLATE 解压器（支持 stored / fixed / dynamic 三种块），不依赖外部 DLL。
- 首次自解压约 0.6 秒；缓存命中时零解压直接启动。
- 精简运行时：移除 `python.cat`、`python.exe`、`_socket`、`_bz2`、`_lzma`、`_uuid` 等无用组件（约 7 MB）。
- 裁剪 `python311.zip`：去掉 asyncio、concurrent、distutils、email、http、unittest、lib2to3、xml、sqlite3 等全部用不到的包（约 1.9 MB）。
- 补丁库表格改为分类筛选，修复列溢出与说明看不全的问题。

### 修复

- 修复拖拽导入无效：补齐 Tk 三层 HWND 注册并处理管理员权限下的 UIPI 拦截提示。
- 修复「保留工作区后重启，工程不在线」：新增 `session.json` 会话恢复。
- 修复补丁库说明无法滚动看完。

### 已知限制

- eFuse 为一次性熔丝，软件只能绕过检查，无法恢复。
- SBC / DFD 等分支无符号表，不生成不可靠的代码分支补丁。
- 「解锁 Fastboot 访问」仅解锁 fastboot 模式，不是解锁 BL；`unlock_ability` 属于 oeminfo 分区数据。
- 修改后的镜像无厂商签名，能否通过校验取决于设备安全策略。
