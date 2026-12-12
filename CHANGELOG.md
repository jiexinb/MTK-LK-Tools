# 更新日志

## 1.0.1

### 新增

- **签名 / 证书页**：移植并重写 mtk-lk-tools 的全部签名操作（纯标准库，不依赖 OpenSSL / cryptography / liblk）。
  - 检查 LK 各分区 cert1 / cert2：公钥指纹、内嵌数据 hash / 段头 hash 与计算值是否一致、RSA-PSS 签名是否有效、是否 MTK 测试密钥。
  - 智能重签 LK：只重签 hash 变化的分区，未改动的保留原签名；也可强制重签全部。
  - Preloader 重签：解析 GFH 链与两段式 SLA 签名区，更新内容哈希并重签 Block2（RSA-PSS SHA256，salt=32），Block1 根证书不动。
  - 清零 `AND_ROMINFO_v`（DA 绕过），清零后可一键接着重签。
  - 支持「自定义密钥…」替换内置 MTK 测试密钥。
  - 所有写入走统一撤销栈，可「撤销上一步」。
- **Preloader 容器支持扩展**：除 MMM 裸格式外，现在可直接打开 UFS_BOOT / EMMC_BOOT 包装的 preloader（通过 BRLYT 定位 GFH），概览、熔丝分析与签名检查均可使用。
- **检查更新**：顶栏新增按钮，依次尝试官方 GitHub API、gh-proxy、ghproxy.net、kkgithub；发现新版本时显示更新说明，并提供官方与加速下载链接。
- **熔丝 / 安全位可改写**：新增「偏移 / 新字节 / 写入 / 撤销上一步」编辑行，双击列表行自动预填该位当前字节。
- **Preloader 刷写自检** 与签名检查结果统一在「签名 / 证书」页展示，带颜色标记。

### 优化

- **补丁库不再卡顿**：检测结果按「文档 + 镜像内容哈希」缓存，切页签直接渲染；首次扫描放到后台线程，扫描期间显示「检测中…」，分类筛选只重绘表格不重复扫描。
- 重签、清零等操作后自动同步工作区并刷新所有页签。

### 变更

- Release 只发布 `LKTools-1.0.1-win64.zip`（exe + 使用说明 + 补丁库），**不再随 Release 附带源码包**，源码直接在仓库查看。
- 版本号、窗口标题、RC 元数据统一升到 1.0.1。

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
