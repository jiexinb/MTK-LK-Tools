#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""界面多语言：以中文原文为 key，切换到英文时查表替换。

翻译范围：按钮 / 标签 / 页签 / 表头 / 下拉值 / 状态栏 / 提示对话框 /
补丁库说明，即所有「界面文字」。镜像分析报告与反汇编输出保持中文原文
（机器翻译会误导判断），需要时切回中文界面查看。
"""

LANG = 'zh'

# 中文原文 -> English
EN = {
    # 顶栏
    '关闭': 'Close',
    '导出镜像': 'Export Image',
    '打包导出': 'Pack & Export',
    'MTK LK / Preloader 工具  v%s': 'MTK LK / Preloader Toolkit  v%s',
    '打包镜像并导出': 'Pack & Export Image',
    '检查更新': 'Check Updates',
    '打开镜像': 'Open Image',
    '设置': 'Settings',
    'LKTools': 'LKTools',
    'MTK LK / Preloader 解包 / 魔改工作台  v%s':
        'MTK LK / Preloader Toolkit  v%s',
    '段列表': 'Sections',
    '未载入镜像': 'No image loaded',
    '跳过十六进制': 'Go to Hex',
    '跳到十六进制': 'Go to Hex',
    '一键修改：清零 AND_SECCTRL_v': 'One-click: clear AND_SECCTRL_v',
    '提取段…': 'Extract Section…',
    '替换该段…': 'Replace Section…',
    # 页签
    '概览': 'Overview',
    '补丁库': 'Patch Library',
    '十六进制': 'Hex Editor',
    '搜索 / 引用': 'Search / Xref',
    '反汇编': 'Disassembly',
    '差异对比': 'Diff',
    '文本 / 提示': 'Text / Prompts',
    '引导模式': 'Boot Mode',
    '熔丝 / 安全位': 'eFuse / Security',
    '签名 / 证书': 'Signing / Certs',
    'OEM 解锁': 'OEM Unlock',
    'OEM': 'OEM',
    '搜索': 'Search',
    '熔丝': 'eFuse',
    '签名': 'Signing',
    '文本': 'Text',
    '检查解锁能力': 'Check Unlock Support',
    '一键应用解锁补丁': 'Apply Unlock Patches',
    # 概览
    '解包到工作区': 'Unpack to Workspace',
    '打开工作区文件夹': 'Open Workspace Folder',
    '从工作区重新打包': 'Repack from Workspace',
    '与原始镜像对比': 'Compare with Original',
    # 补丁库
    '重新检测': 'Rescan',
    '应用选中': 'Apply Selected',
    '应用全部安全补丁': 'Apply All Safe',
    '应用全部命中补丁': 'Apply All Hits',
    '应用全部命中': 'Apply All Hits',
    '安全补丁': 'Safe Patches',
    '命中补丁': 'Hit Patches',
    '编辑库': 'Edit Library',
    '导入': 'Import',
    '编辑补丁库': 'Edit Library',
    '编辑补丁库（JSON）': 'Edit Patch Library (JSON)',
    '直接编辑 JSON：id / name / sig / rep / desc / scope / risk':
        'Edit JSON directly: id / name / sig / rep / desc / scope / risk',
    '导入补丁': 'Import Patches',
    '导入补丁（JSON 或文本）': 'Import Patches (JSON or text)',
    '补丁文件': 'Patch file',
    '批量处理': 'Batch All',
    '解锁 Preloader': 'Unlock Preloader',
    '解锁 Fastboot': 'Unlock Fastboot',
    '检查签名': 'Check Signatures',
    '清零 ROMINFO': 'Zero ROMINFO',
    '编辑补丁库…': 'Edit Library…',
    '导入补丁文本…': 'Import Patches…',
    '解锁 Fastboot 访问': 'Unlock Fastboot Access',
    '去除启动警告': 'Remove Boot Warning',
    '尝试解锁 Preloader': 'Try Unlock Preloader',
    'Fastboot ≠ BL': 'Fastboot ≠ BL',
    '批量处理已打开镜像': 'Batch Process Opened',
    '分类筛选': 'Filter',
    '全部': 'All',
    '启动校验': 'Boot Verify',
    '系统属性': 'System Props',
    '选中一条补丁可在下方查看完整说明（双击弹窗）':
        'Select a patch to see the full description below (double-click to pop up)',
    'ID': 'ID',
    '分类': 'Category',
    '名称': 'Name',
    '大小': 'Size',
    # 段名（解析器生成的固定标签）
    'MMM 文件头': 'MMM Header',
    'MMM 容器': 'MMM Container',
    'MTK LK 容器': 'MTK LK Container',
    '安全信息区': 'Security Info',
    '代码区': 'Code',
    '字符串/数据区': 'Strings / Data',
    '文件头': 'Header',
    '载荷': 'Payload',
    '作用': 'Effect',
    '命中': 'Hits',
    '风险': 'Risk',
    '安全': 'Safe',
    '高风险': 'Risky',
    '正在检测特征码…': 'Scanning signatures…',
    '正在后台检测特征码…': 'Scanning signatures in background…',
    '未载入镜像，或补丁库为空。': 'No image loaded, or the patch library is empty.',
    '正在后台扫描 %d 条特征码（镜像 %s），完成后自动刷新…':
        'Scanning %d signatures in background (image %s), refreshing when done…',
    '扫描特征码 %d/%d：%s': 'Scanning signature %d/%d: %s',
    '正在检测补丁特征码…': 'Scanning patch signatures…',
    '补丁库共 %d 条，当前分类（%s）显示 %d 条，当前镜像命中 %d 条。\n'
    '「应用选中」写入当前条目；「解锁 Fastboot 访问」只让 fastboot 模式可用，'
    '不等于解锁 BL。\n修改会自动回写到工作区的 .bin / .txt。':
        '%d patches in library, %d shown in "%s", %d hit this image.\n'
        '"Apply Selected" writes the selected entry; "Unlock Fastboot Access" only '
        'enables fastboot mode, it does NOT unlock the bootloader.\n'
        'Edits are written back to .bin / .txt in the workspace automatically.',
    '[%s] %s  命中 %d 处\n%s': '[%s] %s  %d hit(s)\n%s',
    '（无说明）': '(no description)',
    '补丁库已保存：%s（%d 条）': 'Patch library saved: %s (%d entries)',
    '已导入 %d 条补丁，补丁库共 %d 条':
        'Imported %d patches, %d entries in library',
    '补丁库格式错误：\n%s': 'Invalid patch library:\n%s',
    '导入失败：\n%s': 'Import failed:\n%s',
    '保存失败：\n%s': 'Save failed:\n%s',
    '正在应用补丁…': 'Applying patches…',
    '应用补丁 %d/%d：%s': 'Applying patch %d/%d: %s',
    '[失败] %s：%s': '[FAILED] %s: %s',
    '[已应用] %s：%d 处': '[APPLIED] %s: %d site(s)',
    '[已应用] %s：%d 处（复检通过）': '[APPLIED] %s: %d site(s) (verified)',
    '[未生效] %s：复检仍有 %d 处未变成目标字节':
        '[NOT APPLIED] %s: %d site(s) still not matching the replacement',
    '[注意] %s：替换长度 %d 超过特征码 %d，已截断':
        '[NOTE] %s: replacement length %d > signature length %d, truncated',
    '已应用 %d 条补丁，共 %d 处修改': 'Applied %d patches, %d byte sites changed',
    '已应用 %d 条安全补丁，共 %d 处修改':
        'Applied %d safe patches, %d byte sites changed',
    '%s：应用 %d 条补丁，共 %d 处修改': '%s: applied %d patches, %d byte sites changed',
    '已应用补丁 %s，共 %d 处': 'Applied patch %s, %d site(s)',
    '请先选择一条补丁': 'Select a patch first',
    '该补丁在当前镜像中没有命中': 'This patch does not match the current image',
    '当前镜像没有命中任何补丁': 'No patch matches the current image',
    '没有可应用的安全补丁': 'No safe patch to apply',
    '当前镜像没有命中的「%s」补丁。\n不同机型的函数序言不同，'
    '可在补丁库里导入对应机型的特征码。':
        'No "%s" patch matches this image.\n'
        'Function prologues differ between models; import the matching '
        'signatures in the patch library.',
    '将应用 %d 条命中的补丁（共 %d 处）。': 'About to apply %d matching patches (%d sites).',
    '\n\n其中包含高风险项：\n': '\n\nRisky entries included:\n',
    '\n\n继续？': '\n\nContinue?',
    '还没有打开任何镜像': 'No image is open yet',
    '对已打开的 %d 个镜像批量应用安全补丁并导出 repacked.img？':
        'Apply safe patches to all %d opened images and export repacked.img?',
    '批量处理中…': 'Batch processing…',
    '批量完成：%d 个镜像已应用并导出 repacked.img':
        'Batch done: %d image(s) patched and exported as repacked.img',
    '\n\n失败：\n': '\n\nFailed:\n',
    '没有可应用的解锁补丁': 'No unlock patch to apply',
    '当前镜像没有命中 FastBoot 分类的补丁。\n'
    '说明这些命令要么本来就没有，要么函数序言与内置特征码不同；\n'
    '可以在「补丁库 → 导入补丁文本」加入对应机型的特征码。':
        'No FastBoot-category patch matches this image.\n'
        'Either the commands are absent, or the prologue differs from the built-in '
        'signatures.\n'
        'Use "Patch Library → Import Patches" to add signatures for your model.',
    '将对 %d 条命中补丁写入 %d 处修改：\n%s\n\n写入后可撤销，继续？':
        'Will write %d byte sites for %d matching patches:\n%s\n\n'
        'You can undo afterwards. Continue?',
    '解锁补丁：%d 条，共 %d 处修改': 'Unlock patches: %d, %d sites changed',
    '已应用 %d 条补丁，共 %d 处修改。\n\n'
    '别忘了：oeminfo / seccfg 不在 lk.img 里，解锁仍需在设备侧完成。':
        'Applied %d patches, %d sites changed.\n\n'
        'Remember: oeminfo / seccfg are not inside lk.img, '
        'unlocking still happens on the device.',
    '正在扫描解锁相关补丁…': 'Scanning unlock patches…',
    # 十六进制
    '偏移': 'Offset',
    '长度': 'Length',
    '跳转': 'Go',
    '写入偏移': 'Write Offset',
    '写入': 'Write',
    '应用编辑 (Ctrl+S)': 'Apply Edits (Ctrl+S)',
    '撤销': 'Undo',
    '导出整段 hex 文本': 'Export Hex Text',
    '下方可直接修改十六进制数字（ASCII 列只读），改完按 Ctrl+S 或点「应用编辑」；'
    '行尾加字节即写入更长的数据，超出文件长度会自动加长。':
        'You can edit the hex digits below (the ASCII column is read-only). '
        'Press Ctrl+S or click "Apply Edits" when done; extra bytes at the end of a '
        'line write longer data, and the file grows automatically if needed.',
    '十六进制内容为空': 'Hex content is empty',
    '十六进制长度必须为偶数': 'Hex length must be even',
    '没有识别到可应用的十六进制行。\n请只修改每行偏移后面的十六进制部分。':
        'No applicable hex line found.\nOnly edit the hex part after the offset.',
    '应用失败：\n%s': 'Apply failed:\n%s',
    '已应用 %d 处编辑、共 %d 字节%s': 'Applied %d edits, %d bytes total%s',
    '，忽略 %d 行': ', %d line(s) ignored',
    '已写入 0x%X（%d 字节），并回写工作区':
        'Wrote 0x%X (%d bytes) and synced to workspace',
    '已写入 0x%X 起 %d 字节（可点「撤销上一步」还原）':
        'Wrote %d bytes at 0x%X (use "Undo Last" to revert)',
    '写入失败：%s': 'Write failed: %s',
    '该位置已经是这个值，无需写入': 'Those bytes already match, nothing to write',
    # 搜索
    '分析引用': 'Analyze Xref',
    '段': 'Section',
    '内容预览': 'Preview',
    '搜索中…': 'Searching…',
    '正在搜索…': 'Searching…',
    '正在后台搜索…': 'Searching in background…',
    '搜索失败：\n%s': 'Search failed:\n%s',
    '搜索完成：%d 处命中': 'Search done: %d hit(s)',
    '共 %d 处命中%s（双击跳转到十六进制）。':
        '%d hit(s)%s (double-click to jump to hex).',
    '，仅显示前 %d 条': ', showing first %d only',
    '引用分析失败：\n%s': 'Xref analysis failed:\n%s',
    '引用分析：%d 处': 'Xref analysis: %d reference(s)',
    '请先选中一条搜索结果，或在十六进制页填写偏移':
        'Select a search result first, or enter an offset in the Hex page',
    # 反汇编
    '条数': 'Count',
    '未检测到 capstone': 'capstone not found',
    '反汇编失败：\n%s': 'Disassembly failed:\n%s',
    '（无输出）': '(no output)',
    '已反汇编 %d 条指令（0x%X 起）': 'Disassembled %d instructions (from 0x%X)',
    # 差异
    '刷新对比': 'Refresh Diff',
    '对比对象：当前内存镜像 vs 载入时的原始镜像':
        'Comparing: current in-memory image vs the original image as loaded',
    # 文本
    '过滤': 'Filter',
    '扫描 / 过滤': 'Scan / Filter',
    '双击定位到十六进制': 'Double-click to jump to hex',
    '选中一条字符串后可在这里改写（等长或更短）':
        'Select a string, then rewrite it here (same length or shorter)',
    '编码': 'Encoding',
    '字符串内容': 'String',
    '请先选中一条字符串': 'Select a string first',
    '正在后台扫描字符串…': 'Scanning strings in background…',
    '扫描中…': 'Scanning…',
    '正在扫描字符串…': 'Scanning strings…',
    '共 %d 条，显示 %d 条': '%d found, %d shown',
    '字符串扫描完成：%d 条匹配': 'String scan done: %d match(es)',
    '已改写字符串 @0x%X：%s': 'String @0x%X rewritten: %s',
    '写入失败：\n%s': 'Write failed:\n%s',
    # 引导 / 熔丝 / 签名
    '重新扫描': 'Rescan',
    'Preloader 刷写自检': 'Preloader Flash Check',
    '项目': 'Item',
    '说明': 'Notes',
    '状态': 'Status',
    '新字节': 'New Bytes',
    '撤销上一步': 'Undo Last',
    '双击行可预填该位当前字节': 'Double-click a row to prefill its bytes',
    '检查证书 / 签名': 'Check Certs / Signatures',
    '智能重签': 'Smart Re-sign',
    '强制重签全部': 'Force Re-sign All',
    '清零 AND_ROMINFO_v': 'Zero AND_ROMINFO_v',
    '自定义密钥…': 'Custom Keys…',
    '对象': 'Object',
    '结果': 'Result',
    '等级': 'Level',
    '重签使用内置 MTK 测试密钥（keys/）；设备若用私有密钥，'
    '「检查」会显示不匹配，重签后的镜像也不会被该设备接受。':
        'Re-signing uses the built-in MTK test keys (keys/). If your device uses '
        'private keys, "Check" will report a mismatch and the device will reject '
        'the re-signed image.',
    '打开 LK 镜像或 preloader.bin 后可检查证书链与签名。':
        'Open an LK image or preloader.bin to inspect the certificate chain and signatures.',
    '打开 LK 镜像后可分析按键引导方式。':
        'Open an LK image to analyse the key-combination boot paths.',
    '打开 LK / Preloader 后可分析熔丝与安全位。':
        'Open an LK / Preloader image to analyse fuses and security bits.',
    '命中 %d / %d 项': '%d / %d items present',
    '正在检查签名…': 'Checking signatures…',
    '正在渲染签名报告…': 'Rendering signature report…',
    '正在重签…': 'Re-signing…',
    '正在写回镜像…': 'Writing back to the image…',
    '重签失败：%s': 'Re-sign failed: %s',
    '重签失败': 'Re-sign failed',
    '重签完成：%s': 'Re-sign done: %s',
    '无法分析此镜像': 'Cannot analyse this image',
    '分析失败：%s\n\n可能是 ELF 版 LK 或未签名的变体。':
        'Analysis failed: %s\n\nThis may be an ELF LK or an unsigned variant.',
    '有': 'Yes',
    '无': 'No',
    '高': 'High',
    '中': 'Mid',
    '信息': 'Info',
    '正常': 'OK',
    '异常': 'Error',
    '有效': 'Valid',
    '无效': 'Invalid',
    '未验证': 'Unverified',
    '签名有效': 'Signature valid',
    '签名无效': 'Signature invalid',
    '一致': 'Match',
    '不一致': 'Mismatch',
    '存在': 'Present',
    '已清零': 'Cleared',
    '已清零/不存在': 'Cleared / absent',
    '未找到': 'Not found',
    'MTK 测试密钥': 'MTK test key',
    '设备自有密钥': 'Device private key',
    'MTK 测试根密钥': 'MTK test root key',
    '设备自有根密钥': 'Device root key',
    'MTK 测试镜像密钥': 'MTK test image key',
    '设备自有镜像密钥': 'Device image key',
    '内容哈希': 'Content hash',
    '数据 hash %s，段头 hash %s，证书 %d 个':
        'data hash %s, header hash %s, %d certificate(s)',
    '这个 preloader 没有可识别的 GFH / SLA 签名结构，无法重签。':
        'This preloader has no recognisable GFH / SLA signature structure, cannot re-sign.',
    '所有分区的 hash 都正确，无需重签。\n\n':
        'All partition hashes are correct, no re-sign needed.\n\n',
    '无需重签': 'No re-sign needed',
    '[重签结果]': '[RE-SIGN]',
    '将更新内容哈希并重签 Block2（根证书 Block1 不动）。':
        'Will update the content hash and re-sign Block2 (Block1 root cert untouched).',
    '将重签所有分区的 cert2（包括 hash 未变化的）。':
        'Will re-sign cert2 of every partition (including unchanged hashes).',
    '只重签 hash 已变化的分区，未改动的保留原签名。':
        'Only partitions whose hash changed are re-signed; others keep the original signature.',
    '正在检查更新…': 'Checking for updates…',
    '检查更新失败': 'Update check failed',
    '检查更新失败：%s\n\n可直接访问：\nhttps://github.com/%s/releases':
        'Update check failed: %s\n\nYou can visit:\nhttps://github.com/%s/releases',
    '已是最新版本 %s': 'Already up to date: %s',
    '当前已是最新版本：v%s': 'You are on the latest version: v%s',
    '发现新版本：v%s（当前 v%s）': 'New version available: v%s (current v%s)',
    '发现新版本 v%s': 'New version v%s',
    '更新内容：': 'What is new:',
    'GitHub 加速镜像：': 'GitHub mirrors:',
    '下载地址：': 'Download:',
    '是否用浏览器打开加速下载链接？': 'Open the accelerated download link in your browser?',
    # 段 / 文件操作
    '导出段载荷': 'Export Section Payload',
    '选择新的段载荷': 'Choose a new section payload',
    '请先在左侧选择一个段': 'Select a section on the left first',
    '请先在左侧选择要替换的段': 'Select the section to replace on the left first',
    'preloader 模式不支持整段替换（可直接改字节后导出）':
        'Section replacement is not supported in preloader mode '
        '(edit bytes and export instead)',
    'ELF 模式不支持整段替换（可改段文件后重新打包）':
        'Section replacement is not supported in ELF mode '
        '(edit the section file, then repack)',
    '替换失败：\n%s': 'Replace failed:\n%s',
    '已替换段 %d，并回写工作区': 'Section %d replaced and synced to workspace',
    '已导出段 %s → %s': 'Section %s exported → %s',
    '请先解包到工作区': 'Unpack to the workspace first',
    '正在解包到工作区…': 'Unpacking to workspace…',
    '解包失败：\n%s': 'Unpack failed:\n%s',
    '已解包 %d 个段到 %s': 'Unpacked %d sections to %s',
    '正在从工作区打包…': 'Repacking from workspace…',
    '重新打包失败：\n%s': 'Repack failed:\n%s',
    '打包结果无法解析为 LK 镜像：\n%s': 'Packed result is not a valid LK image:\n%s',
    '正在导出镜像…': 'Exporting image…',
    '正在导出 %s / %s': 'Exporting %s / %s',
    '导出失败：\n%s': 'Export failed:\n%s',
    '已导出 %s（%s）': 'Exported %s (%s)',
    '与原始镜像逐字节一致 ✓': 'Byte-identical to the original ✓',
    '与原始镜像不同：%d 字节差异': 'Differs from the original: %d byte(s)',
    '已重新打包 → %s（%s）': 'Repacked → %s (%s)',
    '已从工作区重新打包：\n%s\n\n大小：%s\nMD5：%s\n%s':
        'Repacked from workspace:\n%s\n\nSize: %s\nMD5: %s\n%s',
    '所有文件': 'All files',
    '镜像文件': 'Image files',
    '还没有工作区，请先解包': 'No workspace yet, unpack first',
    '还没有可用的工作区，请先解包': 'No usable workspace yet, unpack first',
    '打开文件夹失败：%s\n%s': 'Cannot open the folder: %s\n%s',
    '回写工作区失败：%s': 'Failed to sync to workspace: %s',
    '选择 LK / Preloader 镜像（可多选，支持批量）':
        'Choose LK / Preloader images (multi-select supported)',
    '正在解析 %s …': 'Parsing %s …',
    '载入失败：\n%s\n\n%s': 'Load failed:\n%s\n\n%s',
    '已载入 %s，工作区：%s': 'Loaded %s, workspace: %s',
    '已载入 %s': 'Loaded %s',
    '工作区已重新解包：%s': 'Workspace re-unpacked: %s',
    '解包到工作区失败：\n%s': 'Unpack to workspace failed:\n%s',
    '已关闭 %s 并删除工作区 %s': 'Closed %s and removed workspace %s',
    '已关闭全部文档': 'All documents closed',
    '工作区：': 'Workspace: ',
    '关闭窗口时询问是否清理本次解包的工作目录。':
        'Ask whether to clean the unpacked workspace on exit.',
    '是否顺便清理本次解包的工作目录？\n\n将删除 %d 个目录（含 original.img / repacked.img）：\n%s\n\n'
    '选“否”则保留，下次打开可继续使用。':
        'Also clean the workspace created by this session?\n\n'
        '%d directorie(s) will be deleted (including original.img / repacked.img):\n%s\n\n'
        'Choose "No" to keep them for next time.',
    '工作区已存在：\n%s\n\n是否用当前镜像重新解包并覆盖段文件？\n'
    '（选“否”则沿用磁盘上已有的文件，稍后可从工作区重新打包）':
        'Workspace already exists:\n%s\n\nRe-unpack the current image and overwrite '
        'section files?\n(Choose "No" to keep the files on disk; you can repack from '
        'the workspace later)',
    '正在重新解包到工作区…': 'Re-unpacking to workspace…',
    '拖入/多选：每个文件独立解析成一个文档，互不冲突。':
        'Drag in / multi-select: every file becomes an independent document.',
    # 其它
    '保存并重新检测': 'Save & Rescan',
    '取消': 'Cancel',
    '确定': 'OK',
    '保存': 'Save',
    '设置已保存': 'Settings saved',
    '共 %d 段': '%d sections',
    '已撤销一步': 'Undone one step',
    '没有可撤销的操作': 'Nothing to undo',
    '请先打开镜像': 'Open an image first',
    '请先打开 preloader.bin': 'Open preloader.bin first',
    '请先打开 preloader.bin 或 LK 镜像': 'Open preloader.bin or an LK image first',
    '请填写要写入的新字节': 'Enter the new bytes to write',
    '偏移用十六进制，新字节写 00 FF 这类十六进制对':
        'Offset is hex; new bytes look like 00 FF',
    '偏移/长度格式错误（偏移用十六进制，长度用十进制）':
        'Invalid offset/length (offset in hex, length in decimal)',
    '就绪': 'Ready',
    '就绪：打开或拖入 LK / Preloader 镜像（支持多选 / 多开）':
        'Ready: open or drop an LK / Preloader image (multi-select / multi-window supported)',
    '已以管理员运行：系统会拦截资源管理器拖拽，请用「打开镜像」或普通权限启动':
        'Running as administrator: Windows blocks drag & drop from Explorer. '
        'Use "Open Image" or start without elevation.',
    '正在恢复上次的 %d 个工程…': 'Restoring %d project(s) from last session…',
    '已跳转到 0x%X（%s）': 'Jumped to 0x%X (%s)',
    '写入成功': 'Written',
    # 设置
    '语言': 'Language',
    '界面风格': 'UI style',
    '配色': 'Colors',
    '浅色': 'Light',
    '深色': 'Dark',
    '跟随系统': 'System',
    '经典': 'Classic',
    'Material 3 Expressive': 'Material 3 Expressive',
    '界面缩放': 'UI scale',
    '启动时恢复上次工程': 'Restore last project on start',
    '设置会保存在程序旁的 settings.json；配色可选「跟随系统」，'
    '随 Windows 深 / 浅色自动切换；界面缩放会同时调整字号、'
    '按钮、行高与页签；语言切换只影响界面文字，分析报告仍用中文。':
        'Settings are stored in settings.json next to the program. Colors can follow '
        'the system (auto light / dark). UI scale adjusts fonts, buttons, row height '
        'and tabs together. Language only affects the UI; analysis reports stay in '
        'Chinese.',
    '选择强调色': 'Pick an accent color',
    # 补充状态 / 提示
    '安全标志已经是目标值，未做改动': 'Security flags already match, nothing changed',
    '%s 完成（可撤销）': '%s done (undoable)',
    '已清零 AND_ROMINFO_v（未重签，刷机会校验失败）':
        'AND_ROMINFO_v cleared (not re-signed, flashing will fail verification)',
    '已切换签名密钥目录：%s': 'Signing key directory switched: %s',
    '新文本加长 %d 字节，占用后续空白填充':
        'New text is %d bytes longer, using following padding',
    '已导出 hex 文本：%s（比 .bin 新时会优先使用）':
        'Hex text exported: %s (used when newer than the .bin)',
    '已写入': 'written',
    '%d 条补丁存在问题：\n%s': '%d patch(es) had problems:\n%s',
    '%s  大小=0x%X': '%s  size=0x%X',
    '解包 %d/%d 段：%s': 'Unpacking section %d/%d: %s',
    '打包 %d/%d 段：%s': 'Packing section %d/%d: %s',
    '解包中…': 'Unpacking…',
}


def set_lang(lang):
    global LANG
    LANG = 'en' if str(lang).lower().startswith('en') else 'zh'


def tr(text):
    """按当前语言翻译一条界面文本；没有译文时原样返回。"""
    if LANG == 'zh':
        return text
    return EN.get(text, text)


def trf(text, *args):
    """翻译后做 % 格式化（用于「共 %d 段」这类模板）。"""
    out = tr(text)
    try:
        return out % args
    except Exception:
        return out
