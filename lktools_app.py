#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
LKTools —— MTK LK 原生桌面工作台（Tkinter，不依赖浏览器）

设计原则：解包产物全部落在磁盘上的可见工作区，随时可用任何编辑器修改，
再一键从工作区读盘重新打包，并与原始镜像逐字节对比。

工作区结构（默认 <程序目录>\\LKTools-Workspace\\<镜像名>_<md5前8位>\\）：
    original.img        原始镜像备份（用于往返校验 / 差异对比）
    00_lk.hdr           第 0 段的段头（header_size 为 0 时无此文件）
    00_lk.bin           第 0 段的载荷
    ...
    _trailer.bin        尾部数据（若存在）
    manifest.json       段表、布局、偏移、MD5 等元数据
"""

import hashlib
import json
import os
import queue
import re
import shutil
import struct
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from tkinter import filedialog, messagebox, ttk

# embeddable Python 的 _pth 隔离模式不会把脚本目录加入 sys.path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import server
import mtk_sign
import i18n
import md3e


class _Msg:
    """messagebox 代理：弹窗前把固定文案按当前语言翻译。

    带 %s 的提示一般在调用处就格式化好了，这类长句翻译不到就原样显示（分析类
    说明本来就保持中文），但「请先打开镜像」这类固定提示会跟随语言切换。
    """

    @staticmethod
    def _args(args, kwargs):
        a = list(args)
        if len(a) >= 2 and isinstance(a[1], str):
            a[1] = i18n.tr(a[1])
        elif isinstance(kwargs.get('message'), str):
            kwargs = dict(kwargs)
            kwargs['message'] = i18n.tr(kwargs['message'])
        return tuple(a), kwargs

    def showinfo(self, *a, **k):
        a, k = self._args(a, k)
        return messagebox.showinfo(*a, **k)

    def showerror(self, *a, **k):
        a, k = self._args(a, k)
        return messagebox.showerror(*a, **k)

    def showwarning(self, *a, **k):
        a, k = self._args(a, k)
        return messagebox.showwarning(*a, **k)

    def askyesno(self, *a, **k):
        a, k = self._args(a, k)
        return messagebox.askyesno(*a, **k)

    def askokcancel(self, *a, **k):
        a, k = self._args(a, k)
        return messagebox.askokcancel(*a, **k)

    def askquestion(self, *a, **k):
        a, k = self._args(a, k)
        return messagebox.askquestion(*a, **k)


msg = _Msg()

APP_TITLE = 'LKTools'
APP_VER = '1.1.0'
UPDATE_REPO = 'jiexinb/MTK-LK-Tools'
UPDATE_APIS = (
    'https://api.github.com/repos/%s/releases/latest' % UPDATE_REPO,
    'https://gh-proxy.com/https://api.github.com/repos/%s/releases/latest' % UPDATE_REPO,
    'https://ghproxy.net/https://api.github.com/repos/%s/releases/latest' % UPDATE_REPO,
    'https://api.kkgithub.com/repos/%s/releases/latest' % UPDATE_REPO,
)
GH_MIRRORS = ('https://gh-proxy.com/', 'https://ghproxy.net/')
FONT_CANDIDATES = ('Microsoft YaHei UI', 'Microsoft YaHei', 'Segoe UI',
                   'Noto Sans CJK SC', 'WenQuanYi Micro Hei', 'DejaVu Sans')
MONO_CANDIDATES = ('Consolas', 'Cascadia Mono', 'DejaVu Sans Mono', 'Courier New')

C = {
    'bg': '#0f1117', 'panel': '#171a23', 'panel2': '#1e222d', 'line': '#2a3040',
    'fg': '#e7eaf2', 'muted': '#8c94a8', 'accent': '#7c5cff', 'cyan': '#22d3ee',
    'ok': '#3ddc84', 'warn': '#f5a524', 'err': '#ff5d73', 'sel': '#2c3350',
    'on_accent': '#ffffff',
}

# 主题拆成互相独立的两部分：
#   UI 风格（形状 / 密度）：经典（紧凑矩形，1.0.2 外观）/ MD3E（大圆角药丸）
#   配色（颜色）：跟随系统 / 浅色 / 深色
# 颜色与尺寸分开定义，任意组合都成立。默认 MD3E + 跟随系统（Google 蓝）。
UI_STYLES = {
    'classic': {
        'pad': (11, 6), 'font': 10, 'row': 25, 'tab_pad': (18, 8), 'brand': 14,
        'btn_h': 28, 'radius': 3, 'tab_h': 26, 'classic': True,
    },
    'md3e': {
        'pad': (13, 8), 'font': 10, 'row': 27, 'tab_pad': (14, 8), 'brand': 15,
        'btn_h': 34, 'radius': 17, 'tab_h': 34, 'classic': False,
    },
}
UI_NAMES = ('classic', 'md3e')

# 只描述颜色，不含任何尺寸参数
COLOR_SCHEMES = {
    'dark': {
        'bg': '#141218', 'panel': '#1e1f22', 'panel2': '#2b2930', 'line': '#49454f',
        'fg': '#e6e0e9', 'muted': '#a3a6ad', 'accent': '#a8c7fa', 'cyan': '#7fcfff',
        'ok': '#7dda9a', 'warn': '#ffb95c', 'err': '#ffb4ab', 'sel': '#2f3b4d',
        'on_accent': '#003258', 'tab_sel_fg': '#d3e3fd', 'head_fg': '#c4c7cf',
        'appbar': '#141218', 'appbar_fg': '#e6e0e9',
    },
    'light': {
        'bg': '#f6f8fc', 'panel': '#ffffff', 'panel2': '#e8f0fe', 'line': '#c4c7cf',
        'fg': '#1f1f1f', 'muted': '#44474e', 'accent': '#0b57d0', 'cyan': '#00639b',
        'ok': '#146c2e', 'warn': '#8f5000', 'err': '#b3261e', 'sel': '#d3e3fd',
        'on_accent': '#ffffff', 'tab_sel_fg': '#041e49', 'head_fg': '#041e49',
        'appbar': '#ffffff', 'appbar_fg': '#1f1f1f',
    },
}
COLOR_NAMES = ('system', 'light', 'dark')

THEME = 'md3e-system-light'     # 仅用于日志 / 调试：ui-color
UI_STYLE = 'md3e'
COLOR_MODE = 'system'
RESOLVED = 'light'              # system 解析后的实际基底（light / dark）

# 旧版本 settings.json 的 theme 值 -> (ui, color)
LEGACY_THEMES = {
    'dark': ('classic', 'dark'), 'light': ('classic', 'light'),
    'md3e': ('md3e', 'light'), 'md3e-dark': ('md3e', 'dark'),
    'android': ('md3e', 'light'), 'android-dark': ('md3e', 'dark'),
}


def system_is_dark():
    """跟随系统：Windows 读注册表的应用主题；其它平台用环境变量模拟。"""
    if os.name == 'nt':
        try:
            import winreg
            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r'Software\Microsoft\Windows\CurrentVersion\Themes\Personalize')
            try:
                light, _ = winreg.QueryValueEx(key, 'AppsUseLightTheme')
            finally:
                winreg.CloseKey(key)
            return not bool(light)
        except Exception:
            return False
    return os.environ.get('LKTOOLS_SYSTEM_DARK', '0') == '1'


def detect_touch():
    """是否触屏设备：Windows 取 SM_MAXIMUMTOUCHES；可用 LKTOOLS_TOUCH 强制。"""
    env = os.environ.get('LKTOOLS_TOUCH')
    if env in ('0', '1'):
        return env == '1'
    if os.name == 'nt':
        try:
            import ctypes
            return ctypes.windll.user32.GetSystemMetrics(95) > 0
        except Exception:
            return False
    return False


def _rgb(color):
    try:
        s = color.lstrip('#')
        if len(s) == 3:
            s = ''.join(c * 2 for c in s)
        return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    except Exception:
        return 0, 0, 0


def _mix(c1, c2, t):
    """把 c1 按比例 t 混进 c2（t=0 全是 c2，t=1 全是 c1）。"""
    a, b = _rgb(c1), _rgb(c2)
    return '#%02x%02x%02x' % tuple(int(round(a[i] * t + b[i] * (1 - t))) for i in range(3))


def _luma(color):
    r, g, b = _rgb(color)
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0


def apply_palette(ui='md3e', color='system'):
    """按「UI 风格 + 配色」组合全局色板。

    color='system' 跟随系统浅 / 深色；旧配置里的 custom 按基底折算。
    """
    global THEME, UI_STYLE, COLOR_MODE, RESOLVED
    ui = ui if ui in UI_STYLES else 'md3e'
    color = color if color in COLOR_NAMES else 'system'
    scheme = ('dark' if system_is_dark() else 'light') if color == 'system' else color
    UI_STYLE, COLOR_MODE, RESOLVED = ui, color, scheme
    pal = dict(COLOR_SCHEMES[scheme])
    pal.update(UI_STYLES[ui])
    THEME = '%s-%s' % (ui, 'system-' + scheme if color == 'system' else color)
    C.clear()
    C.update(pal)


apply_palette()


def hsize(n):
    for unit in ('B', 'KB', 'MB', 'GB'):
        if n < 1024 or unit == 'GB':
            return ('%d %s' % (n, unit)) if unit == 'B' else ('%.1f %s' % (n, unit))
        n /= 1024.0


def safe_name(s, fallback='sec'):
    s = re.sub(r'[^0-9A-Za-z._-]+', '_', (s or '').strip())
    s = s.strip('._')
    return s or fallback


def parse_off(text):
    """解析用户输入的偏移：支持 1A2B / 0x1A2B。"""
    s = (text or '').strip().lower()
    if s.startswith('0x'):
        s = s[2:]
    return int(s, 16)


class Switch(tk.Canvas):
    """极简开关：Canvas 绘制的胶囊 + 圆点，跟随当前主题配色。"""

    def __init__(self, master, command=None, width=52, height=28):
        bg = ttk.Style().lookup('TFrame', 'background') or C['panel']
        super().__init__(master, width=width, height=height, bg=bg,
                         highlightthickness=0, bd=0, cursor='hand2')
        self._sw, self._sh = width, height
        self._on = False
        self._cmd = command
        self.bind('<Button-1>', self._click)
        self._draw()

    def _draw(self):
        self.delete('all')
        r = self._sh / 2.0
        fill = C['accent'] if self._on else C['line']
        self.create_oval(0, 0, self._sh, self._sh, fill=fill, outline=fill)
        self.create_oval(self._sw - self._sh, 0, self._sw, self._sh, fill=fill, outline=fill)
        self.create_rectangle(r, 0, self._sw - r, self._sh, fill=fill, outline=fill)
        kx = (self._sw - self._sh + 2) if self._on else 2
        self.create_oval(kx, 2, kx + self._sh - 4, self._sh - 2,
                         fill='#ffffff', outline='')

    def sync_bg(self):
        bg = ttk.Style().lookup('TFrame', 'background') or C['panel']
        try:
            super().configure(bg=bg)
        except tk.TclError:
            pass
        self._draw()

    def get(self):
        return self._on

    def set(self, value):
        value = bool(value)
        if value != self._on:
            self._on = value
            self._draw()

    def apply_theme(self):
        try:
            self.configure(bg=ttk.Style().lookup('TFrame', 'background') or C['panel'])
        except Exception:
            pass
        self._draw()

    def _click(self, _evt=None):
        if str(self['state']) == 'disabled':
            return
        self.set(not self._on)
        if self._cmd:
            self._cmd()


# --------------------------------------------------------------------------- #
# 网络（更新检测）
# --------------------------------------------------------------------------- #
def _winhttp_get(url, timeout=10):
    """用 WinHTTP 发 GET。精简运行时删掉了 _socket/_ssl，只能用系统 API。"""
    import ctypes
    from ctypes import wintypes
    from urllib.parse import urlsplit

    wh = ctypes.windll.winhttp
    P = ctypes.c_void_p
    wh.WinHttpOpen.restype = P
    wh.WinHttpOpen.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.LPCWSTR,
                               wintypes.LPCWSTR, wintypes.DWORD]
    wh.WinHttpConnect.restype = P
    wh.WinHttpConnect.argtypes = [P, wintypes.LPCWSTR, wintypes.WORD, wintypes.DWORD]
    wh.WinHttpOpenRequest.restype = P
    wh.WinHttpOpenRequest.argtypes = [P, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                      wintypes.LPCWSTR, wintypes.LPCWSTR,
                                      ctypes.c_void_p, wintypes.DWORD]
    wh.WinHttpSendRequest.argtypes = [P, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_void_p,
                                      wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
    wh.WinHttpReceiveResponse.argtypes = [P, ctypes.c_void_p]
    wh.WinHttpReadData.argtypes = [P, ctypes.c_void_p, wintypes.DWORD,
                                   ctypes.POINTER(wintypes.DWORD)]
    wh.WinHttpQueryHeaders.argtypes = [P, wintypes.DWORD, wintypes.LPCWSTR, ctypes.c_void_p,
                                       ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    wh.WinHttpSetTimeouts.argtypes = [P, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]
    wh.WinHttpCloseHandle.argtypes = [P]

    parts = urlsplit(url)
    host = parts.hostname
    port = parts.port or (443 if parts.scheme == 'https' else 80)
    path = (parts.path or '/') + (('?' + parts.query) if parts.query else '')
    sess = wh.WinHttpOpen('LKTools/%s' % APP_VER, 0, None, None, 0)
    if not sess:
        raise OSError('WinHttpOpen 失败')
    conn = req = 0
    try:
        wh.WinHttpSetTimeouts(sess, timeout * 1000, timeout * 1000,
                              timeout * 1000, timeout * 1000)
        conn = wh.WinHttpConnect(sess, host, port, 0)
        if not conn:
            raise OSError('连接失败：%s' % host)
        flags = 0x00800000 if parts.scheme == 'https' else 0   # WINHTTP_FLAG_SECURE
        req = wh.WinHttpOpenRequest(conn, 'GET', path, None, None, None, flags)
        if not req:
            raise OSError('创建请求失败')
        headers = ('User-Agent: LKTools/%s\r\nAccept: application/vnd.github+json\r\n'
                   % APP_VER)
        if not wh.WinHttpSendRequest(req, headers, len(headers), None, 0, 0, 0):
            raise OSError('发送请求失败')
        if not wh.WinHttpReceiveResponse(req, None):
            raise OSError('接收响应失败')
        status = wintypes.DWORD(0)
        size = wintypes.DWORD(4)
        wh.WinHttpQueryHeaders(req, 0x20000013, None, ctypes.byref(status),
                               ctypes.byref(size), None)      # 状态码
        if status.value and status.value != 200:
            raise OSError('HTTP %d' % status.value)
        buf = ctypes.create_string_buffer(65536)
        got = wintypes.DWORD(0)
        out = bytearray()
        while wh.WinHttpReadData(req, ctypes.cast(buf, P), 65536, ctypes.byref(got)) \
                and got.value:
            out += buf.raw[:got.value]
        return out.decode('utf-8', 'replace')
    finally:
        for h in (req, conn, sess):
            if h:
                wh.WinHttpCloseHandle(h)


def http_get_text(url, timeout=10):
    if os.name == 'nt':
        return _winhttp_get(url, timeout)
    import urllib.request                     # 仅开发环境（Linux）走标准库
    req = urllib.request.Request(url, headers={'User-Agent': 'LKTools/%s' % APP_VER})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode('utf-8', 'replace')


def open_url(url):
    """用系统默认浏览器打开链接（运行时不带 webbrowser 模块）。"""
    if os.name == 'nt':
        os.startfile(url)
        return
    import webbrowser
    webbrowser.open(url)


def ver_tuple(s):
    out = []
    for part in re.findall(r'\d+', s or ''):
        out.append(int(part))
    return tuple(out[:4]) if out else (0,)


def hexdump_text(data, title):
    """生成可编辑的十六进制文本视图。"""
    lines = ['# %s' % title,
             '# 只改中间的十六进制字节列，不要改左侧偏移；改完保存，重打包时会优先读取本文件',
             '']
    for i in range(0, len(data), 16):
        row = data[i:i + 16]
        hx = ' '.join('%02x' % b for b in row)
        asc = ''.join(chr(b) if 32 <= b < 127 else '.' for b in row)
        lines.append('%08x  %-47s  |%s|' % (i, hx, asc))
    return '\n'.join(lines) + '\n'


def parse_hexdump_text(text):
    """把十六进制文本视图还原成字节。"""
    out = bytearray()
    for line in text.splitlines():
        if not line or line.lstrip().startswith('#'):
            continue
        if '|' in line:
            line = line.split('|', 1)[0]
        parts = line.split(None, 1)
        if len(parts) != 2:
            continue
        try:
            off = int(parts[0], 16)
        except ValueError:
            continue
        toks = re.findall(r'(?<![0-9a-fA-F])[0-9a-fA-F]{2}(?![0-9a-fA-F])', parts[1])
        if not toks:
            continue
        blob = bytes(int(t, 16) for t in toks)
        if off < len(out):
            out[off:off + len(blob)] = blob
        else:
            out += b'\x00' * (off - len(out)) + blob
    return bytes(out)


def scan_strings(data, minlen=4, limit=60000):
    """扫描 UTF-8 / UTF-16LE 可打印字符串。"""
    out = []
    n = len(data)
    i = 0
    while i < n and len(out) < limit:
        # UTF-16LE
        j = i
        chars = []
        while j + 1 < n and 32 <= data[j] < 127 and data[j + 1] == 0:
            chars.append(chr(data[j]))
            j += 2
        if len(chars) >= minlen:
            out.append({'offset': i, 'enc': 'utf16', 'text': ''.join(chars)})
            i = max(j, i + 2)
            continue
        # UTF-8 / ASCII
        j = i
        while j < n and 32 <= data[j] < 127:
            j += 1
        if j - i >= minlen:
            out.append({'offset': i, 'enc': 'utf8', 'text': data[i:j].decode('latin1')})
            i = j
            continue
        i += 1
    return out


def text_view(data, title):
    """生成可直接编辑的文本视图：每条 @偏移 编码 原文。"""
    lines = ['# %s' % title,
             '# 直接改最后的原文即可（可缩短，不能超过原长度）；其他行不要动',
             '']
    for s in scan_strings(data, 4, 500000):
        if len(s['text']) > 200:
            continue
        lines.append('@%08X\t%s\t%s' % (s['offset'], s['enc'], s['text']))
    return '\n'.join(lines) + '\n'


def apply_text_view(raw, text):
    """把文本视图里改过的字符串写回字节，返回 (bytes, 超长条数)。"""
    out = bytearray(raw)
    n = len(out)
    bad = 0
    for line in text.splitlines():
        if not line.startswith('@'):
            continue
        parts = line[1:].split('\t', 2)
        if len(parts) != 3:
            continue
        try:
            off = int(parts[0], 16)
        except ValueError:
            continue
        enc, new = parts[1], parts[2]
        if enc == 'utf16':
            enc_bytes = new.encode('utf-16-le')
            end = off
            while end + 1 < n and 32 <= out[end] < 127 and out[end + 1] == 0:
                end += 2
            cap = max(0, end - off)
        else:
            enc_bytes = new.encode('utf-8')
            end = off
            while end < n and 32 <= out[end] < 127:
                end += 1
            cap = max(0, end - off)
        if off >= n or len(enc_bytes) > cap:
            bad += 1
            continue
        out[off:off + cap] = enc_bytes + b'\x00' * (cap - len(enc_bytes))
    return bytes(out), bad


class Workspace:
    """磁盘工作区：解包落盘 / 读盘重打包。"""

    def __init__(self, home):
        self.root = os.path.join(home, 'LKTools-Workspace')
        self.dir = None

    def path_for(self, source_name, data):
        stem = safe_name(os.path.splitext(os.path.basename(source_name or 'image'))[0], 'image')
        tag = hashlib.md5(data).hexdigest()[:8]
        return os.path.join(self.root, '%s_%s' % (stem, tag))

    def has_manifest(self, d=None):
        d = d or self.dir
        return bool(d) and os.path.isfile(os.path.join(d, 'manifest.json'))

    # ---- 内存 -> 磁盘 ----
    def unpack(self, studio, source_name, keep_original=True, with_text=True, progress=None):
        d = self.dir
        os.makedirs(d, exist_ok=True)
        data = bytes(studio.data)
        layout = studio.layout or {}
        man = {
            'tool': 'LKTools',
            'version': 1,
            'source_name': source_name or studio.name or 'image.img',
            'source_size': len(data),
            'source_md5': server.md5(data),
            'layout': layout,
            'trailer_file': None,
            'sections': [],
        }
        total = len(studio.sections)
        for s in studio.sections:
            base = '%02d_%s' % (s['index'], safe_name(s['name'], 'sec%d' % s['index']))
            hdr_name = None
            if s.get('header_size'):
                hdr_name = base + '.hdr'
                with open(os.path.join(d, hdr_name), 'wb') as f:
                    f.write(data[s['offset']:s['offset'] + s['header_size']])
            bin_name = base + '.bin'
            pay = data[s['payload_off']:s['payload_off'] + s['size']]
            with open(os.path.join(d, bin_name), 'wb') as f:
                f.write(pay)
            txt_name = base + '.txt'
            if with_text:
                with open(os.path.join(d, txt_name), 'w', encoding='utf-8') as f:
                    f.write(text_view(pay, '%s  大小=0x%X' % (bin_name, len(pay))))
            man['sections'].append({
                'index': s['index'], 'name': s['name'], 'offset': s['offset'],
                'header_size': s.get('header_size', 0), 'size': s['size'],
                'hdr': hdr_name, 'bin': bin_name, 'txt': txt_name,
                'md5': server.md5(pay),
            })
            if progress:
                try:
                    progress(s['index'] + 1, total,
                             i18n.trf('解包 %d/%d 段：%s',
                                      s['index'] + 1, total, s['name']))
                except Exception:
                    pass
        if studio.trailer:
            with open(os.path.join(d, '_trailer.bin'), 'wb') as f:
                f.write(studio.trailer)
            man['trailer_file'] = '_trailer.bin'
        with open(os.path.join(d, 'manifest.json'), 'w', encoding='utf-8') as f:
            json.dump(man, f, ensure_ascii=False, indent=2)
        orig = os.path.join(d, 'original.img')
        if keep_original and not os.path.isfile(orig):
            with open(orig, 'wb') as f:
                f.write(data)
        return d

    # ---- 磁盘 -> 镜像 ----
    def _read_payload(self, d, s):
        """优先应用用户改过的 .txt（字符串视图）/ .hex.txt，否则读 .bin。"""
        binp = os.path.join(d, s['bin'])
        base = os.path.splitext(binp)[0]
        txtp = base + '.txt'
        hexp = base + '.hex.txt'
        with open(binp, 'rb') as f:
            raw = f.read()
        src = 'bin'
        bt = os.path.getmtime(binp)
        if os.path.isfile(txtp) and os.path.getmtime(txtp) > bt + 1:
            try:
                with open(txtp, encoding='utf-8', errors='replace') as f:
                    raw, bad = apply_text_view(raw, f.read())
                src = 'txt' if not bad else 'txt(%d超长已跳过)' % bad
            except Exception:
                pass
        if os.path.isfile(hexp) and os.path.getmtime(hexp) > bt + 1:
            try:
                with open(hexp, encoding='utf-8', errors='replace') as f:
                    pay = parse_hexdump_text(f.read())
                if pay:
                    raw, src = pay, 'hex'
            except Exception:
                pass
        return raw, src

    def pack(self, progress=None):
        d = self.dir
        with open(os.path.join(d, 'manifest.json'), encoding='utf-8') as f:
            man = json.load(f)
        layout = man.get('layout') or {}
        notes = []
        total = len(man['sections'])

        def step(i, name):
            if progress:
                try:
                    progress(i + 1, total,
                             i18n.trf('打包 %d/%d 段：%s', i + 1, total, name))
                except Exception:
                    pass

        if layout.get('is_elf'):
            orig = os.path.join(d, 'original.img')
            if not os.path.isfile(orig):
                raise ValueError('ELF 模式缺少 original.img，无法重打包')
            with open(orig, 'rb') as f:
                base = bytearray(f.read())
            for i, s in enumerate(man['sections']):
                pay, _src = self._read_payload(d, s)
                if len(pay) != s['size']:
                    raise ValueError('段 %s 大小变化（%d -> %d），ELF 模式暂不支持改变段大小'
                                     % (s['name'], s['size'], len(pay)))
                base[s['offset']:s['offset'] + s['size']] = pay
                notes.append(s['name'])
                step(i, s['name'])
            return bytes(base), notes

        hs = int(layout.get('header_size') or 0)
        mode = layout.get('size_mode') or 'payload'
        align = int(layout.get('align') or 1)
        out = bytearray()
        for i, s in enumerate(man['sections']):
            pay, src = self._read_payload(d, s)
            if hs:
                with open(os.path.join(d, s['hdr']), 'rb') as f:
                    hdr = bytearray(f.read())
                if len(hdr) != hs:
                    raise ValueError('段头 %s 长度应为 %d，实际 %d' % (s['hdr'], hs, len(hdr)))
                struct.pack_into('<I', hdr, 4, len(pay) if mode == 'payload' else hs + len(pay))
                out += hdr
            out += pay
            if align > 1:
                pad = ((len(out) + align - 1) & ~(align - 1)) - len(out)
                out += b'\x00' * pad
            notes.append('%s:%d(%s)' % (s['name'], len(pay), src))
            step(i, s['name'])
        tf = man.get('trailer_file')
        if tf:
            with open(os.path.join(d, tf), 'rb') as f:
                out += f.read()
        return bytes(out), notes


# --------------------------------------------------------------------------- #
# 主窗口
# --------------------------------------------------------------------------- #
class Doc:
    """一个已打开的镜像文档（各自独立的 Studio 与工作区）。"""

    def __init__(self, studio, ws, name, path=None):
        self.studio = studio
        self.ws = ws
        self.name = name
        self.path = path

    def label(self):
        return self.studio.name or self.name


class App:
    def __init__(self, root, home):
        self.root = root
        self.home = home
        self.studio = server.Studio()
        self.ws = Workspace(home)
        self.docs = []
        self.doc = None
        self.lib = []
        self.lib_cat = None
        self.cat_btns = {}
        self.lib_cache = {}
        self.lib_key = None
        self.lib_scan_key = None
        self.sign_items = []
        self.sign_report = ''
        self.keys_dir = None
        self.str_items = []
        self.hex_off = 0
        self._search_token = 0
        self._loading = 0
        self._text_widgets = []
        self._zh_texts = []
        self._head_zh = []
        self._tab_zh = []
        self._combo_zh = []
        self.family = self._pick_font(FONT_CANDIDATES, 'TkDefaultFont')
        self.mono = self._pick_font(MONO_CANDIDATES, 'TkFixedFont')

        self.settings_file = os.path.join(home, 'settings.json')
        # 首次启动：MD3E + 跟随系统（浅色基底时是 Google 蓝）
        self.settings = {'lang': 'zh', 'ui': 'md3e', 'color': 'system',
                         'restore': True, 'scale': 1.0}
        loaded = {}
        try:
            with open(self.settings_file, encoding='utf-8') as f:
                loaded = json.load(f)
        except Exception:
            loaded = {}
        if not isinstance(loaded, dict):
            loaded = {}
        # 旧版只有 theme（dark/light/md3e/md3e-dark），先迁移成 ui + color 再合并
        if 'theme' in loaded and ('ui' not in loaded or 'color' not in loaded):
            ui, color = LEGACY_THEMES.get(str(loaded['theme']), ('md3e', 'system'))
            loaded['ui'], loaded['color'] = ui, color
        loaded.pop('theme', None)
        self.settings.update(loaded)
        self.settings['scale'] = self._norm_scale(self.settings.get('scale', 1.0))
        self.scale = self.settings['scale']
        # 触屏只改变交互方式（拖动滚动），不改任何尺寸 / 布局
        self.touch = detect_touch()
        self.settings.pop('touch', None)
        if self.settings['ui'] not in UI_STYLES:
            self.settings['ui'] = 'md3e'
        if self.settings['color'] not in COLOR_NAMES:
            # 旧配置里的 custom 按基底折算成浅色 / 深色
            base = self.settings.get('color_base')
            self.settings['color'] = base if base in ('dark', 'light') else 'light'
        if self.settings['ui'] not in UI_STYLES:
            self.settings['ui'] = 'md3e'
        i18n.set_lang(self.settings.get('lang', 'zh'))
        apply_palette(self.settings['ui'], self.settings['color'])

        root.title(APP_TITLE)
        root.geometry(self._win_geo())
        root.minsize(1024, 640)
        root.configure(bg=C['bg'])
        self._style()
        try:
            self._tab_layout = ttk.Style().layout('TNotebook.Tab')
        except Exception:
            self._tab_layout = None
        self._toolbar()
        self._body()
        self._statusbar()
        self._bind_keys()
        self._collect_i18n()
        self._apply_language()
        self._apply_theme_widgets()
        self.refresh_overview()
        self._ui_queue = queue.Queue()
        self._enable_drop()
        self.root.after(60, self._poll_ui_queue)
        self.root.after(2500, self._watch_system_color)
        self.root.protocol('WM_DELETE_WINDOW', self.on_close)
        self.session_file = os.path.join(home, 'session.json')
        self._restoring = 0
        if self._is_elevated():
            self.set_status(i18n.tr('已以管理员运行：系统会拦截资源管理器拖拽，'
                                    '请用「打开镜像」或普通权限启动'))
        else:
            self.set_status(i18n.tr('就绪：打开或拖入 LK / Preloader 镜像（支持多选 / 多开）'))
        self.root.after(250, self._restore_session)

    def _restore_session(self):
        """重新启动时恢复上次保留的工程（文件与工作区都还在才恢复）。"""
        if getattr(self, '_skip_restore', False) or not self.settings.get('restore', True):
            return
        try:
            with open(self.session_file, encoding='utf-8') as f:
                items = json.load(f)
        except Exception:
            return
        paths = []
        for it in (items if isinstance(items, list) else []):
            p = it.get('path') if isinstance(it, dict) else it
            if p and os.path.isfile(p) and p not in paths:
                paths.append(p)
        if not paths:
            return
        self._restoring = len(paths)
        self.set_status(i18n.trf('正在恢复上次的 %d 个工程…', len(paths)))
        self.open_paths(paths)
        self.root.after(15000, lambda: setattr(self, '_restoring', 0))

    def _save_session(self):
        docs = [d for d in self.docs if d.path and os.path.isfile(d.path)]
        try:
            with open(self.session_file, 'w', encoding='utf-8') as f:
                json.dump([{'path': d.path, 'ws': d.ws.dir} for d in docs],
                          f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    @staticmethod
    def _is_elevated():
        """Windows 下判断是否以管理员身份运行（UIPI 会拦截拖拽）。"""
        if os.name != 'nt':
            return False
        try:
            import ctypes
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return False

    def _poll_ui_queue(self):
        """后台线程只往队列里放回调，由主线程执行，避免 Tk 跨线程崩溃。"""
        try:
            while True:
                fn = self._ui_queue.get_nowait()
                try:
                    fn()
                except Exception:
                    pass
        except queue.Empty:
            pass
        self.root.after(60, self._poll_ui_queue)

    # ---------- 基础设施 ----------
    SCALES = (0.9, 1.0, 1.1, 1.25)

    @classmethod
    def _norm_scale(cls, v):
        try:
            v = float(v)
        except Exception:
            return 1.0
        return min(cls.SCALES, key=lambda s: abs(s - v))

    def _s(self, n):
        """按界面缩放系数换算像素尺寸（内边距 / 行高 / 控件高度）。"""
        return max(1, int(round(float(n) * getattr(self, 'scale', 1.0))))

    def _fs(self, n):
        """按界面缩放系数换算字号。"""
        return max(7, int(round(float(n) * getattr(self, 'scale', 1.0))))

    def _win_geo(self):
        """默认窗口尺寸：随缩放放大，但不超出屏幕可视区域。"""
        try:
            sw = self.root.winfo_screenwidth() - 40
            sh = self.root.winfo_screenheight() - 90
        except Exception:
            sw, sh = 1240, 800
        return '%dx%d' % (min(self._s(1240), max(1024, sw)),
                          min(self._s(800), max(640, sh)))

    def _pick_font(self, cands, fallback):
        try:
            fams = set(tkfont.families(self.root))
        except Exception:
            return fallback
        for f in cands:
            if f in fams:
                return f
        return fallback

    def _style(self):
        st = ttk.Style(self.root)
        try:
            st.theme_use('clam')
        except Exception:
            pass
        pad = (self._s(C['pad'][0]), self._s(C['pad'][1]))
        tab_pad = (self._s(C['tab_pad'][0]), self._s(C['tab_pad'][1]))
        base = (self.family, self._fs(C['font']))
        st.configure('.', background=C['bg'], foreground=C['fg'], font=base,
                     bordercolor=C['line'], focuscolor=C['accent'])
        st.configure('TFrame', background=C['bg'])
        st.configure('Panel.TFrame', background=C['panel'])
        st.configure('TLabel', background=C['bg'], foreground=C['fg'])
        st.configure('Panel.TLabel', background=C['panel'], foreground=C['fg'])
        st.configure('Muted.TLabel', background=C['bg'], foreground=C['muted'])
        st.configure('MutedPanel.TLabel', background=C['panel'], foreground=C['muted'])
        st.configure('Brand.TLabel', background=C['appbar'], foreground=C['appbar_fg'],
                     font=(self.family, self._fs(C['brand']), 'bold'))
        st.configure('AppBar.TFrame', background=C['appbar'])
        st.configure('AppBarMuted.TLabel', background=C['appbar'], foreground=C['muted'])
        st.configure('TButton', background=C['panel2'], foreground=C['fg'],
                     borderwidth=0, focusthickness=0, padding=pad)
        st.map('TButton', background=[('active', C['sel']), ('pressed', C['line'])])
        st.configure('Accent.TButton', background=C['accent'], foreground=C['on_accent'],
                     padding=pad)
        st.map('Accent.TButton', background=[('active', C['accent']), ('pressed', C['line'])])
        st.configure('TNotebook', background=C['bg'], borderwidth=0, tabmargins=(0, 4, 0, 0))
        st.configure('TNotebook.Tab', background=C['panel'], foreground=C['muted'],
                     padding=tab_pad, borderwidth=0, font=(self.family, self._fs(C['font'])))
        st.map('TNotebook.Tab', background=[('selected', C['panel2'])],
               foreground=[('selected', C['tab_sel_fg'])])
        st.configure('Treeview', background=C['panel'], fieldbackground=C['panel'],
                     foreground=C['fg'], rowheight=self._s(C['row']), borderwidth=0, font=base)
        st.map('Treeview', background=[('selected', C['sel'])],
               foreground=[('selected', C['fg'])])
        st.configure('Treeview.Heading', background=_mix(C['accent'], C['panel'], 0.12),
                     foreground=C['head_fg'],
                     borderwidth=0, relief='flat',
                     font=(self.family, self._fs(max(8, C['font'] - 1)), 'bold'))
        st.map('Treeview.Heading', background=[('active', C['sel'])])
        st.configure('TEntry', fieldbackground=C['panel'], foreground=C['fg'],
                     insertcolor=C['fg'], borderwidth=1, bordercolor=C['line'],
                     padding=pad[1] + 1)
        st.configure('TCombobox', fieldbackground=C['panel'], background=C['panel'],
                     foreground=C['fg'], arrowcolor=C['fg'], borderwidth=1,
                     bordercolor=C['line'], padding=pad[1])
        st.map('TCombobox',
               fieldbackground=[('readonly', C['panel']), ('!disabled', C['panel'])],
               foreground=[('readonly', C['fg']), ('!disabled', C['fg'])],
               selectbackground=[('readonly', C['panel'])],
               selectforeground=[('readonly', C['fg'])],
               background=[('readonly', C['panel']), ('active', C['panel'])])
        st.configure('TScrollbar', background=C['panel2'], troughcolor=C['panel'],
                     borderwidth=0, arrowcolor=C['fg'])
        st.map('TScrollbar', background=[('active', C['sel'])],
               arrowcolor=[('active', C['accent'])])
        st.configure('TPanedwindow', background=C['bg'])
        st.configure('TProgressbar', background=C['accent'],
                     troughcolor=C['panel2'], bordercolor=C['line'],
                     lightcolor=C['accent'], darkcolor=C['accent'],
                     thickness=max(8, self._s(9)))
        self.root.option_add('*TCombobox*Listbox.background', C['panel'])
        self.root.option_add('*TCombobox*Listbox.foreground', C['fg'])
        self.root.option_add('*TCombobox*Listbox.selectBackground', C['sel'])
        self.root.option_add('*TCombobox*Listbox.selectForeground', C['fg'])
        self.root.option_add('*TCombobox*Listbox.font',
                             (self.family, self._fs(C.get('font', 10))))

    def _toolbar(self):
        bar = ttk.Frame(self.root, padding=(self._s(14), self._s(12), self._s(14), self._s(8)),
                        style='AppBar.TFrame')
        bar.pack(fill='x')
        ttk.Label(bar, text='LKTools', style='Brand.TLabel').pack(side='left')
        self.brand_sub = ttk.Label(bar, text=i18n.trf('MTK LK / Preloader 工具  v%s', APP_VER),
                                   style='AppBarMuted.TLabel')
        self.brand_sub.pack(side='left', padx=(self._s(10), 0))
        self.doc_box = ttk.Combobox(bar, state='readonly', width=16, values=[])
        self.doc_box.pack(side='left', padx=(self._s(18), 0))
        self.doc_box.bind('<<ComboboxSelected>>',
                          lambda e: self._switch_doc(self.doc_box.current()))
        md3e.Btn(bar, text='关闭', command=self.close_doc).pack(side='left', padx=self._s(6))
        right = ttk.Frame(bar, style='AppBar.TFrame')
        right.pack(side='right')
        md3e.Btn(right, text='设置', command=self.open_settings).pack(
            side='right', padx=(self._s(8), 0))
        md3e.Btn(right, text='打包导出',
                   command=self.export_image).pack(side='right')
        md3e.Btn(right, text='检查更新', command=self.check_update).pack(
            side='right', padx=(0, self._s(8)))
        md3e.Btn(right, text='打开镜像', style='Accent.TButton',
                   command=self.open_image).pack(side='right', padx=(0, self._s(8)))

    def _body(self):
        body = ttk.Frame(self.root, padding=(self._s(14), 0, self._s(14), 0))
        body.pack(fill='both', expand=True)
        body.columnconfigure(0, weight=0, minsize=self._s(320))
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)

        left = ttk.Frame(body, style='Panel.TFrame', padding=self._s(10))
        left.grid(row=0, column=0, sticky='nsew', padx=(0, self._s(10)))
        left.rowconfigure(1, weight=1)
        left.columnconfigure(0, weight=1)
        ttk.Label(left, text='段列表', style='Panel.TLabel',
                  font=(self.family, self._fs(11), 'bold')).grid(
            row=0, column=0, sticky='w', pady=(0, self._s(6)))

        tree_wrap = ttk.Frame(left, style='Panel.TFrame')
        tree_wrap.grid(row=1, column=0, sticky='nsew')
        tree_wrap.rowconfigure(0, weight=1)
        tree_wrap.columnconfigure(0, weight=1)
        cols = ('idx', 'name', 'off', 'size', 'md5')
        self.sec_tree = ttk.Treeview(tree_wrap, columns=cols, show='headings', height=14)
        for c, t, w, a in (('idx', '#', 40, 'center'), ('name', '名称', 92, 'w'),
                           ('off', '偏移', 70, 'e'), ('size', '大小', 58, 'e'),
                           ('md5', 'MD5', 68, 'w')):
            self.sec_tree.heading(c, text=t)
            self.sec_tree.column(c, width=self._s(w), anchor=a, stretch=(c == 'name'))
        self.sec_tree.grid(row=0, column=0, sticky='nsew')
        sb = ttk.Scrollbar(tree_wrap, orient='vertical', command=self.sec_tree.yview)
        sb.grid(row=0, column=1, sticky='ns')
        self.sec_tree.configure(yscrollcommand=sb.set)
        self.sec_tree.bind('<<TreeviewSelect>>', lambda e: self._show_section())
        self.sec_tree.bind('<Double-1>', lambda e: self._section_to_hex())

        self.sec_info = ttk.Label(left, text='未载入镜像', style='MutedPanel.TLabel',
                                  justify='left', wraplength=self._s(330))
        self.sec_info.grid(row=2, column=0, sticky='w', pady=(self._s(8), self._s(6)))

        ops = ttk.Frame(left, style='Panel.TFrame')
        ops.grid(row=3, column=0, sticky='ew')
        md3e.Btn(ops, text='跳到十六进制', command=self._section_to_hex).pack(
            side='left', expand=True, fill='x', padx=(0, self._s(4)))
        md3e.Btn(ops, text='提取段…', command=self.extract_section).pack(
            side='left', expand=True, fill='x', padx=(self._s(4), 0))
        md3e.Btn(left, text='替换该段…', command=self.replace_section).grid(
            row=4, column=0, sticky='ew', pady=(self._s(6), 0))

        right = ttk.Frame(body)
        right.grid(row=0, column=1, sticky='nsew')
        right.rowconfigure(1, weight=1)
        right.columnconfigure(0, weight=1)
        self.tabbar = md3e.TabBar(right, on_select=self._pick_tab)
        self.tabbar.grid(row=0, column=0, sticky='ew', pady=(0, self._s(8)))
        self.nb = md3e.PageStack(right)
        self.nb.grid(row=1, column=0, sticky='nsew')
        self._tab_overview()
        self._tab_library()
        self._tab_hex()
        self._tab_search()
        self._tab_disasm()
        self._tab_diff()
        self._tab_strings()
        self._tab_boot()
        self._tab_efuse()
        self._tab_sign()
        self._tab_oem()
        self.nb.bind('<<NotebookTabChanged>>', self._on_tab_change)
        self._sync_tabbar()

    def _statusbar(self):
        bar = ttk.Frame(self.root, padding=(self._s(14), self._s(8), self._s(14), self._s(10)))
        bar.pack(fill='x')
        # 三段式（左状态 / 中进度 / 右工作区）用 grid 分配宽度：
        # pack 在窗口变窄时会把请求宽度很大的标签压到重叠，这里改成
        # 状态列可伸缩（weight=1），工作区列限宽，文字按实际像素宽度省略。
        bar.columnconfigure(0, weight=1)
        self._status_box = bar
        self._status_text = ''
        self._ws_text = ''
        # 进度：解析 / 解包 / 扫描 / 重签 / 打包时出现，空闲自动隐藏
        self._prog_job = None
        self._prog_busy = False
        self._prog_shown = False
        self._prog_text = ''
        self._prog_t0 = 0.0
        self.status_lbl = ttk.Label(bar, text='', style='Muted.TLabel', width=1, anchor='w')
        self.status_lbl.grid(row=0, column=0, sticky='ew')
        self._prog_box = ttk.Frame(bar)
        self._prog_box.grid(row=0, column=1, sticky='e', padx=(self._s(12), 0))
        self.prog_lbl = ttk.Label(self._prog_box, text='', style='Muted.TLabel')
        self.prog_lbl.pack(side='left', padx=(0, self._s(6)))
        self.prog = ttk.Progressbar(self._prog_box, mode='determinate', maximum=100,
                                    value=0, length=self._s(150))
        self.prog.pack(side='left')
        self._prog_box.grid_remove()
        self.ws_lbl = ttk.Label(bar, text='', style='Muted.TLabel', width=1, anchor='e')
        self.ws_lbl.grid(row=0, column=2, sticky='e', padx=(self._s(12), 0))
        try:
            self._status_font = tkfont.nametofont('TkDefaultFont', root=self.root)
        except Exception:
            self._status_font = tkfont.Font(root=self.root, family=self.family, size=self._fs(9))
        self._status_char = max(1, self._status_font.measure('0'))
        # 文本宽度 / 省略结果缓存：拖动改变窗口大小时不会再反复测量长路径
        self._measure_cache = {}
        self._elide_cache = {}
        self._layout_job = None
        bar.bind('<Configure>', self._schedule_layout)

    def _schedule_layout(self, _evt=None):
        try:
            if self._layout_job:
                self.root.after_cancel(self._layout_job)
        except Exception:
            pass
        self._layout_job = self.root.after(40, self._layout_status)

    def _px(self, text):
        c = self._measure_cache
        w = c.get(text)
        if w is None:
            try:
                w = self._status_font.measure(text)
            except Exception:
                w = len(text) * 8
            if len(c) > 300:
                c.clear()
            c[text] = w
        return w

    def _elide_mid(self, text, px):
        """把文字省略成「开头…结尾」，保证不超过 px 像素（路径保留盘符与文件名）。"""
        if not text:
            return ''
        full = self._px(text)
        if full <= px:
            return text
        key = (text, int(px) // 4)
        hit = self._elide_cache.get(key)
        if hit is not None:
            return hit
        sym = '…'
        n = len(text)
        keep = max(1, min(n - 1, int(n * px / max(1, full))))

        def build(k):
            head = k * 3 // 5
            tail = k - head
            return text[:head] + sym + (text[n - tail:] if tail else '')

        s = build(keep)
        w = self._px(s)
        # 按「实测宽度 / 目标宽度」比例再修正 1~2 次，避免二分查找的多次测量
        for _ in range(3):
            if px * 0.92 <= w <= px:
                break
            nk = max(1, min(n - 1, int(keep * px / max(1, w))))
            if nk == keep:
                break
            keep, s = nk, build(nk)
            w = self._px(s)
        if w > px:
            keep = max(1, keep - 1)
            s = build(keep)
            if self._px(s) > px:
                s = sym
        if len(self._elide_cache) > 200:
            self._elide_cache.clear()
        self._elide_cache[key] = s
        return s

    def _layout_status(self, _evt=None):
        """按窗口宽度重排状态栏文字，避免长路径与进度条互相重叠。"""
        if self._layout_job:
            try:
                self.root.after_cancel(self._layout_job)
            except Exception:
                pass
        self._layout_job = None
        try:
            bar = self._status_box
            total = bar.winfo_width() - self._s(28)
            if total <= 80:
                return
            gap = self._s(12)
            prog_w = (self._prog_box.winfo_reqwidth() + gap) if self._prog_shown else 0
            ws_px = 0
            if self._ws_text:
                want = self._px(self._ws_text)
                ws_px = min(want, max(self._s(110), int(total * 0.42)))
                chars = max(4, int(ws_px / self._status_char))
                self.ws_lbl.configure(width=chars, text=self._elide_mid(
                    self._ws_text, chars * self._status_char))
                ws_px = chars * self._status_char + gap
            else:
                self.ws_lbl.configure(width=1, text='')
            avail = max(60, total - ws_px - prog_w)
            self.status_lbl.configure(text=self._elide_mid(self._status_text, avail))
        except Exception:
            pass

    # ---------- 进度条 ----------
    def progress_start(self, text='', total=None):
        """开始显示进度条：total 为 None 走不确定动画，否则显示确定进度。

        延迟 250ms 才真正显示，避免一闪而过的操作造成闪烁。
        """
        try:
            if self._prog_job:
                self.root.after_cancel(self._prog_job)
                self._prog_job = None
            self._prog_busy = True
            self._prog_shown = False
            self._prog_text = text
            self._prog_t0 = time.time()
            self.prog.stop()
            if total:
                self.prog.configure(mode='determinate', maximum=max(1, int(total)), value=0)
            else:
                self.prog.configure(mode='indeterminate')
            self._prog_job = self.root.after(250, self._prog_show)
        except Exception:
            pass

    def _prog_show(self):
        self._prog_job = None
        self._prog_shown = True
        try:
            self.prog_lbl.configure(text=self._prog_text)
            self._prog_box.grid()
            if str(self.prog.cget('mode')) == 'indeterminate':
                self.prog.start(14)
            self.root.update_idletasks()
            self._layout_status()
        except Exception:
            pass

    def progress_set(self, done=None, total=None, text=None):
        try:
            if not self._prog_busy:
                return
            # 主线程被长循环占住时 after 延迟任务不会触发，这里按时间补显
            if self._prog_job and (time.time() - self._prog_t0) >= 0.25:
                self.progress_show_now()
            if total:
                self.prog.stop()
                total = max(1, int(total))
                self.prog.configure(mode='determinate', maximum=total,
                                    value=max(0, min(int(done or 0), total)))
            if text is not None:
                self._prog_text = text
                if self._prog_shown:
                    self.prog_lbl.configure(text=text)
            if self._prog_shown:
                self.root.update_idletasks()
        except Exception:
            pass

    def progress_show_now(self):
        """同步长操作里立即显示进度条（跳过 250 ms 防闪延迟）。"""
        if not self._prog_busy or self._prog_shown:
            return
        if self._prog_job:
            try:
                self.root.after_cancel(self._prog_job)
            except Exception:
                pass
            self._prog_job = None
        self._prog_show()

    def progress_done(self):
        try:
            if self._prog_job:
                self.root.after_cancel(self._prog_job)
                self._prog_job = None
            self.prog.stop()
            self.prog.configure(mode='determinate', value=0)
            self._prog_box.grid_remove()
            self._prog_shown = False
            self._prog_busy = False
            self._layout_status()
        except Exception:
            pass

    def _progress_async(self, done=None, total=None, text=None):
        """后台线程用的线程安全包装：把进度更新丢回主线程。"""
        try:
            self._ui_queue.put(lambda: self.progress_set(done, total, text))
        except Exception:
            pass

    def _bind_keys(self):
        self.root.bind('<Control-o>', lambda e: self.open_image())
        self.root.bind('<F5>', lambda e: self.refresh_all())

    # ---------- 设置 / 语言 / 主题 ----------
    def _walk_widgets(self, w=None):
        w = w or self.root
        yield w
        for c in w.winfo_children():
            for x in self._walk_widgets(c):
                yield x

    def _sync_tabbar(self):
        try:
            texts = [self.nb.tab(i, 'text') for i in range(len(self.nb.tabs()))]
            if [b._text for b in self.tabbar.buttons] == texts:
                self.tabbar.select(self.nb.index(self.nb.select()))
                return
            self.tabbar.set_tabs(texts, self.nb.index(self.nb.select()))
        except Exception:
            pass

    def _pick_tab(self, i):
        try:
            self.nb.select(i)
        except Exception:
            pass

    def _collect_i18n(self):
        """记录所有静态文本的中文原文，供语言切换时替换。"""
        for w in self._walk_widgets():
            try:
                if isinstance(w, (ttk.Label, ttk.Button, ttk.Checkbutton, md3e.Btn)):
                    if str(w.cget('textvariable')):
                        continue
                    txt = str(w.cget('text'))
                    if txt:
                        w._zh_text = txt
                        w._i18n_cur = txt
                        self._zh_texts.append(w)
                elif isinstance(w, ttk.Combobox):
                    vals = [str(v) for v in w.cget('values')]
                    if any(re.search(r'[\u4e00-\u9fff]', v) for v in vals):
                        self._combo_zh.append((w, vals))
                elif isinstance(w, ttk.Treeview):
                    for col in w['columns']:
                        txt = str(w.heading(col)['text'])
                        if txt:
                            self._head_zh.append((w, col, txt))
                elif isinstance(w, (ttk.Notebook, md3e.PageStack)):
                    for i in range(len(w.tabs())):
                        self._tab_zh.append((w, i, str(w.tab(i, 'text'))))
            except Exception:
                continue

    def _apply_language(self):
        for w in self._zh_texts:
            try:
                new = i18n.tr(w._zh_text)
                if getattr(w, '_i18n_cur', None) == new:
                    continue          # 已经显示目标文案，跳过 Tk 往返
                cur = str(w.cget('text'))
                # 只改仍是静态文案的控件（动态内容如段信息 / 补丁说明不要覆盖）
                if cur == w._zh_text or cur == i18n.EN.get(w._zh_text):
                    w.configure(text=new)
                    w._i18n_cur = new
            except Exception:
                pass
        for tree, col, zh in self._head_zh:
            try:
                tree.heading(col, text=i18n.tr(zh))
            except Exception:
                pass
        for nb, i, zh in self._tab_zh:
            try:
                nb.tab(i, text=i18n.tr(zh))
            except Exception:
                pass
        for box, vals in self._combo_zh:
            try:
                cur = box.current()
                box.configure(values=[i18n.tr(v) for v in vals])
                if cur >= 0:
                    box.current(cur)
            except Exception:
                pass
        try:
            self.brand_sub.configure(
                text=i18n.trf('MTK LK / Preloader 工具  v%s', APP_VER))
        except Exception:
            pass
        self._sync_tabbar()

    def _apply_theme_widgets(self):
        try:
            self._style()
        except Exception:
            pass
        self.root.configure(bg=C['bg'])
        md3 = self.settings.get('ui') == 'md3e'
        md3e.configure(self.family, {
            'surface': C['bg'], 'surface_high': C['panel'], 'line': C['line'],
            'fg': C['fg'], 'muted': C['muted'], 'primary': C['accent'],
            'on_primary': C['on_accent'], 'container': C['panel2'],
            'on_container': C['fg'], 'hover': _mix(C['accent'], C['panel'], 0.14),
            'radius': self._s(C.get('radius', 8)), 'btn_h': self._s(C.get('btn_h', 32)),
            'btn_font': self._fs(C.get('font', 10)), 'font': self._fs(C.get('font', 10)),
            'tab_h': self._s(C.get('tab_h', 34)),
            # 经典主题：页签紧贴、无间距、常规字重（1.0.2 样式）；MD3E 保持胶囊
            'tab_gap': 3 if md3 else 0, 'tab_row_gap': 4 if md3 else 0,
            'btn_bold': md3, 'tab_bold': md3,
            # 选中页签用实心强调色 + 高对比前景，未选中用正文色文字，悬停为淡强调底
            'tab_active': C['accent'], 'tab_active_fg': C['on_accent'],
            # 未选中页签用正文色而不是弱化色，避免小字号下对比度不足
            'tab_idle': C['bg'] if md3 else C['panel'], 'tab_idle_fg': C['fg'],
        })
        try:
            self.tabbar.set_bg(C['bg'])
            self.tabbar.grid()
            self.tabbar.grid_configure(pady=(0, self._s(8)) if md3 else (0, 0))
            self.nb.set_bg(C['bg'])
            self._sync_tabbar()
        except Exception:
            pass
        for sw in (getattr(self, 'ef_switch', None),):
            if sw is not None:
                try:
                    sw.sync_bg()
                except Exception:
                    pass
        for t in self._text_widgets:
            try:
                t.configure(bg=C['panel'], fg=C['fg'], insertbackground=C['fg'],
                            selectbackground=C['sel'], selectforeground=C['fg'],
                            font=(self.mono if getattr(t, '_mono', True) else self.family,
                                  self._fs(10)))
            except Exception:
                pass
            self._bind_touch_scroll(t)
        tag_colors = {'hit': C['ok'], 'miss': C['muted'], 'danger': C['warn'],
                      'ok': C['ok'], 'bad': C['err'], 'warn': C['warn']}
        # 一次遍历同时处理开关 / 表格标签 / 列宽，避免多次递归走整棵控件树
        for w in self._walk_widgets():
            if isinstance(w, Switch):
                w.apply_theme()
                continue
            if not isinstance(w, ttk.Treeview):
                continue
            self._bind_touch_scroll(w)
            for tag, color in tag_colors.items():
                try:
                    w.tag_configure(tag, foreground=color)
                except Exception:
                    pass
            base = getattr(w, '_base_cols', None)
            if base is None:
                try:
                    base = {c: int(w.column(c, 'width')) for c in w['columns']}
                except Exception:
                    continue
                w._base_cols = base
            for col, bw in base.items():
                try:
                    w.column(col, width=self._s(bw))
                except Exception:
                    pass
        try:
            for tag, color in (('high', C['err']), ('mid', C['warn']),
                               ('info', C['cyan'])):
                self.ov_text.tag_configure(tag, foreground=color)
            self.ov_text.tag_configure('title', foreground=C['fg'],
                                       font=(self.family, self._fs(10), 'bold'))
        except Exception:
            pass

    def _bind_touch_scroll(self, w):
        """触屏：在列表 / 文本上按住上下拖动即滚动（不必去抓细滚动条）。"""
        if not getattr(self, 'touch', False) or getattr(w, '_touch_ok', False):
            return
        try:
            w._touch_ok = True
            st = {'y': 0, 'moved': False}

            def press(e):
                st['y'] = e.y
                st['moved'] = False

            def move(e):
                dy = st['y'] - e.y
                if abs(dy) >= 8:
                    st['moved'] = True
                if st['moved']:
                    step = int(dy / 10)
                    w.yview_scroll(-step if step else (1 if dy > 0 else -1), 'units')
                    st['y'] = e.y
                    return 'break'
                return None

            w.bind('<ButtonPress-1>', press, add='+')
            w.bind('<B1-Motion>', move, add='+')
        except Exception:
            pass

    def _watch_system_color(self):
        """配色=跟随系统时，系统深浅色变化后自动切换（15 秒轮询一次）。"""
        if self.settings.get('color') == 'system':
            want = 'dark' if system_is_dark() else 'light'
            if want != RESOLVED:
                apply_palette(self.settings['ui'], 'system')
                self._apply_theme_widgets()
                self._refresh_after_theme()
        self.root.after(15000, self._watch_system_color)

    def _save_settings(self):
        try:
            with open(self.settings_file, 'w', encoding='utf-8') as f:
                json.dump(self.settings, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def open_settings(self):
        tr = i18n.tr
        win = tk.Toplevel(self.root)
        win.title(tr('设置'))
        win.geometry('%dx%d' % (self._s(470), self._s(455)))
        win.configure(bg=C['bg'])
        win.transient(self.root)
        win.grab_set()
        fr = ttk.Frame(win, padding=self._s(18))
        fr.pack(fill='both', expand=True)
        fr.columnconfigure(1, weight=1)

        ttk.Label(fr, text=tr('语言')).grid(row=0, column=0, sticky='w', pady=self._s(7))
        lang_box = ttk.Combobox(fr, values=('简体中文', 'English'), state='readonly')
        lang_box.current(1 if self.settings.get('lang') == 'en' else 0)
        lang_box.grid(row=0, column=1, sticky='ew', padx=(self._s(12), 0))

        ttk.Label(fr, text=tr('界面风格')).grid(row=1, column=0, sticky='w', pady=self._s(7))
        ui_box = ttk.Combobox(
            fr, state='readonly',
            values=(tr('经典'), tr('Material 3 Expressive')))
        ui_box.current(UI_NAMES.index(self.settings.get('ui', 'md3e')))
        ui_box.grid(row=1, column=1, sticky='ew', padx=(self._s(12), 0))

        ttk.Label(fr, text=tr('配色')).grid(row=2, column=0, sticky='w', pady=self._s(7))
        color_keys = ('system', 'light', 'dark')
        cur_color = self.settings.get('color', 'system')
        color_box = ttk.Combobox(
            fr, state='readonly',
            values=(tr('跟随系统'), tr('浅色'), tr('深色')))
        color_box.current(color_keys.index(cur_color) if cur_color in color_keys else 0)
        color_box.grid(row=2, column=1, sticky='ew', padx=(self._s(12), 0))

        ttk.Label(fr, text=tr('界面缩放')).grid(row=4, column=0, sticky='w', pady=self._s(7))
        scale_box = ttk.Combobox(fr, state='readonly',
                                 values=['%d%%' % round(s * 100) for s in self.SCALES])
        try:
            scale_box.current(self.SCALES.index(self._norm_scale(self.scale)))
        except ValueError:
            scale_box.current(1)
        scale_box.grid(row=4, column=1, sticky='ew', padx=(self._s(12), 0))

        restore_var = tk.BooleanVar(value=bool(self.settings.get('restore', True)))
        row5 = ttk.Frame(fr)
        row5.grid(row=5, column=0, columnspan=2, sticky='ew', pady=(self._s(10), 0))
        ttk.Label(row5, text=tr('启动时恢复上次工程')).pack(side='left')
        restore_sw = Switch(row5, width=self._s(50), height=self._s(28),
                            command=lambda: restore_var.set(restore_sw.get()))
        restore_sw.set(restore_var.get())
        restore_sw.pack(side='right')

        ttk.Label(fr, text=tr('设置会保存在程序旁的 settings.json；配色可选「跟随系统」，'
                              '随 Windows 深 / 浅色自动切换；界面缩放会同时调整字号、'
                              '按钮、行高与页签；语言切换只影响界面文字，分析报告仍用中文。'),
                  style='Muted.TLabel', wraplength=self._s(410),
                  justify='left').grid(row=6, column=0, columnspan=2, sticky='w',
                                       pady=(self._s(12), 0))

        bar = ttk.Frame(fr)
        bar.grid(row=7, column=0, columnspan=2, sticky='e', pady=(self._s(14), 0))

        def save():
            self.settings['lang'] = 'en' if lang_box.current() == 1 else 'zh'
            self.settings['ui'] = UI_NAMES[ui_box.current()]
            self.settings['color'] = color_keys[color_box.current()]
            new_scale = self._norm_scale(self.SCALES[scale_box.current()])
            scale_changed = abs(new_scale - self.scale) > 1e-6
            self.settings['scale'] = new_scale
            self.settings['restore'] = bool(restore_var.get())
            i18n.set_lang(self.settings['lang'])
            apply_palette(self.settings['ui'], self.settings['color'])
            self.scale = new_scale
            self._save_settings()
            self._apply_language()
            self._apply_theme_widgets()
            if scale_changed:
                self.root.geometry(self._win_geo())
            self._refresh_after_theme()
            win.destroy()
            self.set_status(i18n.tr('设置已保存'))

        md3e.Btn(bar, text=tr('取消'), command=win.destroy).pack(side='right', padx=(self._s(8), 0))
        md3e.Btn(bar, text=tr('保存'), style='Accent.TButton',
                   command=save).pack(side='right')

    def _refresh_after_theme(self):
        """主题/语言切换后重绘一次当前页，让动态文字与颜色跟上。"""
        try:
            self.refresh_sections()
            self.refresh_overview()
            tab = self.nb.index(self.nb.select())
            if tab == 1:
                self._render_lib()
            elif tab == 7:
                self.refresh_boot()
            elif tab == 8:
                self.refresh_efuse()
            elif tab == 9:
                self.refresh_sign()
            elif tab == 10:
                self.refresh_oem()
            self.goto_hex()
        except Exception:
            pass

    # ---------- 更新检测 ----------
    def check_update(self):
        self.set_status(i18n.tr('正在检查更新…'))

        def work():
            doc, err = None, None
            for url in UPDATE_APIS:
                try:
                    doc = json.loads(http_get_text(url, 8))
                    break
                except Exception as e:
                    err = e
            self._ui_queue.put(lambda: self._show_update(doc, err))

        threading.Thread(target=work, daemon=True).start()

    def _show_update(self, doc, err):
        if not doc:
            self.set_status(i18n.tr('检查更新失败'))
            msg.showwarning(
                APP_TITLE, '检查更新失败：%s\n\n可直接访问：\nhttps://github.com/%s/releases'
                           % (err, UPDATE_REPO), parent=self.root)
            return
        latest = (doc.get('tag_name') or '').lstrip('vV')
        if ver_tuple(latest) <= ver_tuple(APP_VER):
            self.set_status(i18n.trf('已是最新版本 %s', APP_VER))
            msg.showinfo(APP_TITLE, '当前已是最新版本：v%s' % APP_VER, parent=self.root)
            return
        body = (doc.get('body') or '').strip()
        asset = None
        for a in (doc.get('assets') or []):
            name = (a.get('name') or '').lower()
            if name.endswith('.zip') and 'win64' in name:
                asset = a
                break
        url = ((asset or {}).get('browser_download_url')
               or doc.get('html_url') or '')
        lines = ['发现新版本：v%s（当前 v%s）' % (latest, APP_VER), '']
        if body:
            lines += ['更新内容：', body if len(body) <= 900 else body[:900] + '…', '']
        lines += ['下载地址：', url, '', 'GitHub 加速镜像：']
        for m in GH_MIRRORS:
            lines.append('  ' + m + url)
        msg.showinfo('发现新版本 v%s' % latest, '\n'.join(lines), parent=self.root)
        if url and msg.askyesno(APP_TITLE, '是否用浏览器打开加速下载链接？',
                                       parent=self.root):
            open_url(GH_MIRRORS[0] + url)
        self.set_status(i18n.trf('发现新版本 v%s', latest))

    # ---------- 通用小部件 ----------
    def set_status(self, msg):
        self._status_text = msg
        self._layout_status()

    def make_text(self, parent, mono=True, height=12, wrap='none'):
        wrap_fr = ttk.Frame(parent, style='Panel.TFrame')
        wrap_fr.rowconfigure(0, weight=1)
        wrap_fr.columnconfigure(0, weight=1)
        t = tk.Text(wrap_fr, height=height, width=20, bg=C['panel'], fg=C['fg'], bd=0,
                    insertbackground=C['fg'], selectbackground=C['sel'],
                    selectforeground=C['fg'],
                    font=(self.mono if mono else self.family, self._fs(10)),
                    padx=self._s(10), pady=self._s(8), wrap=wrap, highlightthickness=0)
        t._mono = mono
        t.grid(row=0, column=0, sticky='nsew')
        vs = ttk.Scrollbar(wrap_fr, orient='vertical', command=t.yview)
        vs.grid(row=0, column=1, sticky='ns')
        t.configure(yscrollcommand=vs.set)
        if wrap == 'none':
            hs = ttk.Scrollbar(wrap_fr, orient='horizontal', command=t.xview)
            hs.grid(row=1, column=0, sticky='ew')
            t.configure(xscrollcommand=hs.set)
        self._text_widgets.append(t)
        return wrap_fr, t

    @staticmethod
    def set_text(widget, content):
        widget.configure(state='normal')
        widget.delete('1.0', 'end')
        widget.insert('1.0', content)
        widget.configure(state='disabled')

    def log(self, widget, line):
        widget.configure(state='normal')
        widget.insert('end', line + '\n')
        widget.see('end')
        widget.configure(state='disabled')

    # ---------- 概览 ----------
    def _tab_overview(self):
        fr = ttk.Frame(self.nb, padding=14)
        self.nb.add(fr, text='概览')
        fr.rowconfigure(1, weight=1)
        fr.columnconfigure(0, weight=1)

        top = ttk.Frame(fr)
        top.grid(row=0, column=0, sticky='ew', pady=(0, 10))
        md3e.Btn(top, text='解包到工作区', style='Accent.TButton',
                   command=self.do_unpack).pack(side='left')
        md3e.Btn(top, text='打开工作区文件夹', command=self.open_folder).pack(
            side='left', padx=8)
        md3e.Btn(top, text='从工作区重新打包', command=self.repack_workspace).pack(side='left')
        md3e.Btn(top, text='与原始镜像对比', command=self.refresh_diff).pack(
            side='left', padx=8)

        wrap, self.ov_text = self.make_text(fr, mono=False, height=20, wrap='word')
        wrap.grid(row=1, column=0, sticky='nsew')
        # 安全分析报告按等级着色，点击条目跳到十六进制
        for tag, color in (('high', C['err']), ('mid', C['warn']), ('info', C['cyan'])):
            self.ov_text.tag_configure(tag, foreground=color)
        self.ov_text.tag_configure('title', foreground=C['fg'], font=(self.family, 10, 'bold'))
        self.ov_text.bind('<Button-1>', self._ov_jump)
        self.ov_text.bind('<Double-1>', self._ov_jump)

    # ---------- 补丁库 ----------
    def _tab_library(self):
        fr = ttk.Frame(self.nb, padding=14)
        self.nb.add(fr, text='补丁库')
        fr.rowconfigure(3, weight=1)
        fr.columnconfigure(0, weight=1)

        top = ttk.Frame(fr)
        top.grid(row=0, column=0, sticky='ew')
        md3e.Btn(top, text='重新检测', command=self.refresh_lib).pack(side='left')
        md3e.Btn(top, text='应用选中', style='Accent.TButton',
                   command=self.apply_selected_patch).pack(side='left', padx=8)
        md3e.Btn(top, text='安全补丁', command=self.apply_safe_patches).pack(side='left')
        md3e.Btn(top, text='命中补丁', command=self.apply_all_patches).pack(
            side='left', padx=8)
        md3e.Btn(top, text='编辑库', command=self.edit_patchlib).pack(side='right')
        md3e.Btn(top, text='导入', command=self.import_patch_text).pack(
            side='right', padx=8)

        row1 = ttk.Frame(fr)
        row1.grid(row=1, column=0, sticky='ew', pady=(6, 0))
        md3e.Btn(row1, text='解锁 Fastboot', style='Accent.TButton',
                   command=lambda: self.apply_category('fastboot', '解锁 Fastboot')).pack(side='left')
        md3e.Btn(row1, text='去除启动警告', command=lambda: self.apply_category(
            'verify', '去除启动警告')).pack(side='left', padx=8)
        md3e.Btn(row1, text='解锁 Preloader', command=lambda: self.apply_category(
            'preloader', '解锁 Preloader')).pack(side='left')
        ttk.Label(row1, text='Fastboot ≠ BL',
                  style='Muted.TLabel').pack(side='left', padx=10)
        md3e.Btn(row1, text='批量处理', command=self.batch_apply_safe).pack(
            side='right')

        # 分类筛选：只显示选中分类的条目，当前分类用 Accent 样式高亮
        row2 = ttk.Frame(fr)
        row2.grid(row=2, column=0, sticky='ew', pady=(8, 0))
        ttk.Label(row2, text='分类筛选', style='Muted.TLabel').pack(side='left', padx=(0, 8))
        self.cat_btns = {}
        for cat in self.CAT_ORDER:
            b = md3e.Btn(row2, text=self.CAT_NAMES[cat],
                           command=lambda c=cat: self._on_cat_filter(c))
            b.pack(side='left', padx=(0, 6))
            self.cat_btns[cat] = b

        tree_wrap = ttk.Frame(fr)
        tree_wrap.grid(row=3, column=0, sticky='nsew', pady=(8, 4))
        cols = ('id', 'cat', 'name', 'hits', 'risk')
        self.lib_tree = ttk.Treeview(tree_wrap, columns=cols, show='headings', height=8)
        for c, t, w, a in (('id', 'ID', 96, 'w'), ('cat', '分类', 60, 'center'),
                           ('name', '作用', 300, 'w'), ('hits', '命中', 46, 'center'),
                           ('risk', '风险', 52, 'center')):
            self.lib_tree.heading(c, text=t)
            self.lib_tree.column(c, width=w, minwidth=(120 if c == 'name' else w),
                                 anchor=a, stretch=(c == 'name'))
        sbv = ttk.Scrollbar(tree_wrap, orient='vertical', command=self.lib_tree.yview)
        sbv.pack(side='right', fill='y')
        self.lib_tree.pack(side='left', fill='both', expand=True)
        self.lib_tree.configure(yscrollcommand=sbv.set)
        self.lib_tree.tag_configure('hit', foreground=C['ok'])
        self.lib_tree.tag_configure('miss', foreground=C['muted'])
        self.lib_tree.tag_configure('danger', foreground=C['warn'])
        self.lib_tree.bind('<<TreeviewSelect>>', lambda e: self._show_patch_desc())
        self.lib_tree.bind('<Double-1>', lambda e: self._show_patch_desc(True))

        self.lib_desc = ttk.Label(fr, text='选中一条补丁可在下方查看完整说明（双击弹窗）',
                                  justify='left', wraplength=760)
        self.lib_desc.grid(row=4, column=0, sticky='ew', pady=(2, 6))

        wrap, self.lib_log = self.make_text(fr, height=3, wrap='word')
        wrap.grid(row=5, column=0, sticky='nsew')

    # ---------- 十六进制 ----------
    def _tab_hex(self):
        fr = ttk.Frame(self.nb, padding=14)
        self.nb.add(fr, text='十六进制')
        fr.rowconfigure(2, weight=1)
        fr.columnconfigure(0, weight=1)

        top = ttk.Frame(fr)
        top.grid(row=0, column=0, sticky='ew')
        ttk.Label(top, text='偏移').pack(side='left')
        self.hex_off_var = tk.StringVar(value='0')
        e = ttk.Entry(top, textvariable=self.hex_off_var, width=14)
        e.pack(side='left', padx=6)
        e.bind('<Return>', lambda ev: self.goto_hex())
        ttk.Label(top, text='长度').pack(side='left', padx=(10, 0))
        self.hex_len_var = tk.StringVar(value='4096')
        ttk.Entry(top, textvariable=self.hex_len_var, width=8).pack(side='left', padx=6)
        md3e.Btn(top, text='跳转', command=self.goto_hex).pack(side='left')

        edit = ttk.Frame(fr)
        edit.grid(row=1, column=0, sticky='ew', pady=8)
        ttk.Label(edit, text='写入偏移').pack(side='left')
        self.edit_off_var = tk.StringVar(value='0')
        ttk.Entry(edit, textvariable=self.edit_off_var, width=14).pack(side='left', padx=6)
        ttk.Label(edit, text='十六进制').pack(side='left')
        self.edit_hex_var = tk.StringVar()
        ttk.Entry(edit, textvariable=self.edit_hex_var, width=36).pack(side='left', padx=6)
        md3e.Btn(edit, text='写入', style='Accent.TButton',
                   command=self.write_hex).pack(side='left')
        md3e.Btn(edit, text='应用编辑 (Ctrl+S)', style='Accent.TButton',
                   command=self.apply_hex_edits).pack(side='left', padx=6)
        md3e.Btn(edit, text='撤销', command=self.undo).pack(side='left', padx=8)
        md3e.Btn(edit, text='导出整段 hex 文本', command=self.export_hex_text).pack(
            side='right')

        ttk.Label(fr, text='下方可直接修改十六进制数字（ASCII 列只读），改完按 Ctrl+S 或点「应用编辑」；'
                           '行尾加字节即写入更长的数据，超出文件长度会自动加长。',
                  style='Muted.TLabel').grid(row=3, column=0, sticky='ew', pady=(0, 6))

        wrap, self.hex_text = self.make_text(fr, height=20)
        wrap.grid(row=4, column=0, sticky='nsew')
        fr.rowconfigure(4, weight=1)
        self.hex_text.bind('<Control-s>', lambda e: (self.apply_hex_edits(), 'break')[1])
        self.hex_text.bind('<Control-S>', lambda e: (self.apply_hex_edits(), 'break')[1])

    # ---------- 搜索 ----------
    def _tab_search(self):
        fr = ttk.Frame(self.nb, padding=14)
        self.nb.add(fr, text='搜索')
        fr.rowconfigure(2, weight=1)
        fr.columnconfigure(0, weight=1)

        top = ttk.Frame(fr)
        top.grid(row=0, column=0, sticky='ew')
        self.search_mode = ttk.Combobox(top, values=('text', 'ascii', 'utf16', 'hex'),
                                        state='readonly', width=9)
        self.search_mode.set('text')
        self.search_mode.pack(side='left')
        self.search_var = tk.StringVar()
        ent = ttk.Entry(top, textvariable=self.search_var, width=42)
        ent.pack(side='left', padx=8)
        ent.bind('<Return>', lambda e: self.do_search())
        md3e.Btn(top, text='搜索', style='Accent.TButton',
                   command=self.do_search).pack(side='left')
        md3e.Btn(top, text='分析引用', command=self.do_xref).pack(side='left', padx=8)

        cols = ('off', 'sec', 'preview')
        self.hit_tree = ttk.Treeview(fr, columns=cols, show='headings', height=8)
        for c, t, w, a in (('off', '偏移', 96, 'e'), ('sec', '段', 80, 'w'),
                           ('preview', '内容预览', 280, 'w')):
            self.hit_tree.heading(c, text=t)
            self.hit_tree.column(c, width=w, anchor=a, stretch=(c == 'preview'))
        self.hit_tree.grid(row=1, column=0, sticky='ew', pady=10)
        self.hit_tree.bind('<Double-1>', lambda e: self._hit_to_hex())

        wrap, self.search_log = self.make_text(fr, height=10, wrap='word')
        wrap.grid(row=2, column=0, sticky='nsew')

    # ---------- 引导模式 ----------
    def _tab_boot(self):
        fr = ttk.Frame(self.nb, padding=14)
        self.nb.add(fr, text='引导模式')
        fr.rowconfigure(2, weight=1)
        fr.columnconfigure(0, weight=1)

        top = ttk.Frame(fr)
        top.grid(row=0, column=0, sticky='ew')
        md3e.Btn(top, text='重新扫描', style='Accent.TButton',
                   command=self.refresh_boot).pack(side='left')
        self.boot_summary = tk.StringVar(value=i18n.tr('未载入镜像'))
        ttk.Label(top, textvariable=self.boot_summary,
                  style='Muted.TLabel').pack(side='left', padx=10)

        cols = ('item', 'how', 'off', 'st')
        self.boot_tree = ttk.Treeview(fr, columns=cols, show='headings', height=10)
        for c, t, w, a in (('item', '项目', 210, 'w'), ('how', '说明', 330, 'w'),
                           ('off', '偏移', 90, 'e'), ('st', '状态', 60, 'center')):
            self.boot_tree.heading(c, text=t)
            self.boot_tree.column(c, width=w, anchor=a, stretch=(c == 'how'))
        self.boot_tree.grid(row=1, column=0, sticky='ew', pady=10)
        self.boot_tree.bind('<Double-1>', lambda e: self._boot_to_hex())
        self.boot_items = []

        wrap, self.boot_text = self.make_text(fr, height=9, wrap='word')
        wrap.grid(row=2, column=0, sticky='nsew')

    def refresh_boot(self):
        self.boot_tree.delete(*self.boot_tree.get_children())
        self.boot_items = []
        if self.studio.data is None:
            self.boot_summary.set(i18n.tr('未载入镜像'))
            self.set_text(self.boot_text, '打开 LK 镜像后可分析按键引导方式。')
            return
        r = server.analyze_boot(bytes(self.studio.data))
        self.boot_items = r['items']
        for i, it in enumerate(r['items']):
            self.boot_tree.insert('', 'end', iid=str(i), values=(
                it['name'], it['how'],
                ('0x%X' % it['offset']) if it['present'] else '-',
                i18n.tr('有' if it['present'] else '无')))
        present = sum(1 for x in r['items'] if x['present'])
        self.boot_summary.set(i18n.trf('命中 %d / %d 项', present, len(r['items'])))
        lines = ['本机引导方式识别结果：']
        if r['has_fastboot_combo']:
            lines.append('· 已实现按键组合引导：电源键+音量上 → FastBoot，长按电源键 → Recovery，')
            lines.append('  音量上+音量下 → SD/USB 更新。')
        if r['has_menu_strings']:
            lines.append('· 镜像里存在「Select Boot Mode」菜单字符串（Recovery / Fastboot / Normal），')
            lines.append('  但全文件未找到指向这些字符串的代码引用，说明该菜单函数未编译进本机 LK，')
            lines.append('  无法用字节补丁直接“打开”——需要注入代码或改源码重编。')
            lines.append('  双击对应行可跳到字符串位置查看。')
        lines.append('')
        lines.append('说明：真正的“音量键选择 + 电源键确认”菜单属于代码逻辑，不是签名替换能实现的；')
        lines.append('本工具负责定位现有组合键与菜单文案，改文案可在“文本 / 提示”页完成。')
        self.set_text(self.boot_text, '\n'.join(lines))

    def _boot_to_hex(self):
        sel = self.boot_tree.selection()
        if not sel or self.studio.data is None:
            return
        it = self.boot_items[int(sel[0])]
        if not it['present']:
            return
        self.hex_off_var.set('%X' % it['offset'])
        self.edit_off_var.set('%X' % it['offset'])
        self.nb.select(2)
        self.goto_hex()

    # ---------- 熔丝 / 安全位 ----------
    def _tab_efuse(self):
        fr = ttk.Frame(self.nb, padding=14)
        self.nb.add(fr, text='熔丝')
        fr.rowconfigure(3, weight=1)
        fr.columnconfigure(0, weight=1)

        top = ttk.Frame(fr)
        top.grid(row=0, column=0, sticky='ew')
        md3e.Btn(top, text='重新扫描', style='Accent.TButton',
                   command=self.refresh_efuse).pack(side='left')
        md3e.Btn(top, text='Preloader 刷写自检',
                   command=self.preloader_flash_check).pack(side='left', padx=8)
        self.ef_summary = tk.StringVar(value=i18n.tr('未载入镜像'))
        ttk.Label(top, textvariable=self.ef_summary,
                  style='Muted.TLabel').pack(side='left', padx=10)
        self.ef_switch = Switch(top, command=self.toggle_secctrl)
        self.ef_switch.pack(side='right')
        ttk.Label(top, text='一键修改：清零 AND_SECCTRL_v', style='Muted.TLabel').pack(
            side='right', padx=(0, 8))

        edit = ttk.Frame(fr)
        edit.grid(row=1, column=0, sticky='ew', pady=(8, 0))
        ttk.Label(edit, text='偏移').pack(side='left')
        self.ef_off_var = tk.StringVar(value='0')
        ttk.Entry(edit, textvariable=self.ef_off_var, width=14).pack(side='left', padx=6)
        ttk.Label(edit, text='新字节').pack(side='left')
        self.ef_hex_var = tk.StringVar()
        ttk.Entry(edit, textvariable=self.ef_hex_var, width=34).pack(side='left', padx=6)
        md3e.Btn(edit, text='写入', style='Accent.TButton',
                   command=self.write_efuse).pack(side='left')
        md3e.Btn(edit, text='撤销上一步', command=self.undo).pack(side='left', padx=8)
        ttk.Label(edit, text='双击行可预填该位当前字节', style='Muted.TLabel').pack(
            side='left', padx=6)

        cols = ('item', 'risk', 'off', 'st', 'note')
        self.ef_tree = ttk.Treeview(fr, columns=cols, show='headings', height=9)
        for c, t, w, a in (('item', '项目', 180, 'w'), ('risk', '等级', 56, 'center'),
                           ('off', '偏移', 84, 'e'), ('st', '状态', 50, 'center'),
                           ('note', '说明', 330, 'w')):
            self.ef_tree.heading(c, text=t)
            self.ef_tree.column(c, width=w, anchor=a, stretch=(c == 'note'))
        self.ef_tree.grid(row=2, column=0, sticky='ew', pady=10)
        self.ef_tree.bind('<Double-1>', lambda e: self._ef_to_hex())
        self.ef_items = []

        wrap, self.ef_text = self.make_text(fr, height=9, wrap='word')
        wrap.grid(row=3, column=0, sticky='nsew')

    def refresh_efuse(self):
        self.ef_tree.delete(*self.ef_tree.get_children())
        self.ef_items = []
        if self.studio.data is None:
            self.ef_summary.set(i18n.tr('未载入镜像'))
            if hasattr(self, 'ef_switch'):
                self.ef_switch.set(False)
            self.set_text(self.ef_text, '打开 LK / Preloader 后可分析熔丝与安全位。')
            return
        r = server.analyze_efuse(bytes(self.studio.data))
        self.ef_items = r['items']
        base, sec_vals = self._secctrl_info()
        if hasattr(self, 'ef_switch'):
            self.ef_switch.set(base is not None and not any(sec_vals))
        names = {'high': i18n.tr('高'), 'mid': i18n.tr('中'), 'info': i18n.tr('信息')}
        for i, it in enumerate(r['items']):
            self.ef_tree.insert('', 'end', iid=str(i), values=(
                it['name'], names.get(it['level'], it['level']),
                ('0x%X' % it['offset']) if it['present'] else '-',
                i18n.tr('有' if it['present'] else '无'), it['note']))
        present = sum(1 for x in r['items'] if x['present'])
        self.ef_summary.set(i18n.trf('命中 %d / %d 项', present, len(r['items'])))
        L = ['熔丝 / 安全位扫描结果：', '']
        if r['has_sbc']:
            L.append('· 找到 SBC（Secure Boot Check）日志点，说明该 LK 会读 efuse 的 sbc_en 决定是否校验签名。')
        if r['has_efuse_blow']:
            L.append('· 找到 efuse blow（熔断）失败处理，说明本机存在可熔断的安全位。')
        if r['has_secctrl']:
            L.append('· 找到 AND_SECCTRL_v，可用补丁库的「清零 Preloader 安全控制标志」做数据级改写。')
        L += ['',
              '能做的：',
              '  · 数据级：清零 AND_SECCTRL_v 四个安全标志（补丁库 → Preloader）；',
              '  · 分析级：定位 sbc_en / seccfg / lock_state / DFD / JTAG 的位置，双击跳十六进制。',
              '',
              '不能做的（说清楚免得白折腾）：',
              '  · eFuse 是硬件一次性熔丝，烧断后物理不可逆，软件只能“绕过检查”，不能“恢复熔丝”；',
              '  · 这些安全判断的代码分支没有符号表和可解析的字符串引用（MTK 日志是索引式），',
              '    无法生成可靠的字节补丁；强行改分支极易变砖。',
              '  · 真要解除 SBC/DFD 等，需要 LK 源码重编，或用 mtkclient 的 DA 层方案。']
        self.set_text(self.ef_text, '\n'.join(L))

    def preloader_flash_check(self):
        if self.studio.data is None:
            msg.showinfo(APP_TITLE, '请先打开 preloader.bin', parent=self.root)
            return
        if self.studio.kind != 'preloader':
            msg.showinfo(APP_TITLE, '当前打开的不是 preloader.bin，\n刷写自检只适用于 preloader（MMM 格式）。',
                                parent=self.root)
            return
        items = server.preloader_flash_check(bytes(self.studio.data), self.studio.orig)
        tags = {'ok': '[正常] ', 'warn': '[注意] ', 'err': '[错误] ', 'info': '[提示] '}
        text = '\n\n'.join(tags.get(lv, '') + msg for lv, msg in items)
        msg.showinfo('Preloader 刷写自检', text, parent=self.root)

    def _ef_to_hex(self):
        sel = self.ef_tree.selection()
        if not sel or self.studio.data is None:
            return
        it = self.ef_items[int(sel[0])]
        if not it['present']:
            return
        off = it['offset']
        cur = bytes(self.studio.data[off:off + 8])
        self.ef_off_var.set('%X' % off)
        self.ef_hex_var.set(' '.join('%02x' % b for b in cur))
        self.hex_off_var.set('%X' % off)
        self.edit_off_var.set('%X' % off)
        self.nb.select(2)
        self.goto_hex()

    def write_efuse(self):
        if self.studio.data is None:
            msg.showinfo(APP_TITLE, '请先打开镜像', parent=self.root)
            return
        try:
            off = parse_off(self.ef_off_var.get())
            blob = bytes.fromhex(re.sub(r'[^0-9A-Fa-f]', '', self.ef_hex_var.get()))
        except Exception:
            msg.showerror(APP_TITLE, '偏移用十六进制，新字节写 00 FF 这类十六进制对',
                                 parent=self.root)
            return
        if not blob:
            msg.showinfo(APP_TITLE, '请填写要写入的新字节', parent=self.root)
            return
        try:
            changed = self.studio.patch([{'offset': off, 'hex': blob.hex()}],
                                        label='efuse', grow=True)
        except Exception as e:
            msg.showerror(APP_TITLE, '写入失败：%s' % e, parent=self.root)
            return
        if not changed:
            self.set_status(i18n.tr('该位置已经是这个值，无需写入'))
            return
        self.sync_memory_to_workspace()
        self.refresh_all()
        self.log(self.ef_text, '[已写入] 0x%X 起 %d 字节：%s'
                 % (off, len(blob), ' '.join('%02x' % b for b in blob)))
        self.set_status(i18n.trf('已写入 0x%X 起 %d 字节（可点「撤销上一步」还原）',
                                 off, len(blob)))

    def _secctrl_info(self):
        """返回 (标志起始偏移, 4 个 u32 当前值)；没有 AND_SECCTRL_v 时返回 (None, [])。"""
        if self.studio.data is None:
            return None, []
        data = bytes(self.studio.data)
        off = data.find(b'AND_SECCTRL_v')
        if off < 0 or off + 0x20 > len(data):
            return None, []
        return off + 0x10, list(struct.unpack_from('<IIII', data, off + 0x10))

    def toggle_secctrl(self):
        """一键修改开关：开=清零四个安全标志，关=恢复原始值。"""
        if self.studio.data is None:
            self.ef_switch.set(False)
            msg.showinfo(APP_TITLE, '请先打开 preloader.bin 或 LK 镜像',
                                parent=self.root)
            return
        base, vals = self._secctrl_info()
        if base is None:
            self.ef_switch.set(False)
            msg.showinfo(
                APP_TITLE,
                '当前镜像里没有 AND_SECCTRL_v 结构（一般只存在于 preloader）。\n'
                '可以继续用下面的「偏移 / 新字节」手动改。', parent=self.root)
            return
        if self.ef_switch.get():
            if any(vals):
                ok = msg.askyesno(
                    APP_TITLE,
                    '把 AND_SECCTRL_v 的四个安全标志清零？\n\n偏移 0x%X\n原值 %s\n\n'
                    '写入后可用「撤销上一步」还原。'
                    % (base, ' '.join('%08X' % v for v in vals)), parent=self.root)
                if not ok:
                    self.ef_switch.set(False)
                    return
            self._write_secctrl(base, b'\x00' * 16, '清零 AND_SECCTRL_v 安全标志')
        else:
            orig = self.studio.orig
            if not orig or base + 16 > len(orig):
                self.ef_switch.set(True)
                msg.showinfo(APP_TITLE,
                                    '没有原始镜像备份，无法自动恢复。\n请用「撤销上一步」。',
                                    parent=self.root)
                return
            self._write_secctrl(base, bytes(orig[base:base + 16]),
                                '恢复 AND_SECCTRL_v 原始值')

    def _write_secctrl(self, off, blob, label):
        try:
            changed = self.studio.patch([{'offset': off, 'hex': blob.hex()}],
                                        label='secctrl', grow=True)
        except Exception as e:
            msg.showerror(APP_TITLE, '写入失败：%s' % e, parent=self.root)
            self.refresh_efuse()
            return
        if not changed:
            self.set_status(i18n.tr('安全标志已经是目标值，未做改动'))
            self.refresh_efuse()
            return
        self.sync_memory_to_workspace()
        self.refresh_all()
        self.log(self.ef_text, '[一键修改] %s：0x%X 起 16 字节 → %s'
                 % (label, off, ' '.join('%02x' % b for b in blob)))
        self.set_status(i18n.trf('%s 完成（可撤销）', label))

    # ---------- 签名 / 证书 ----------
    def _tab_sign(self):
        fr = ttk.Frame(self.nb, padding=14)
        self.nb.add(fr, text='签名')
        fr.rowconfigure(4, weight=1)
        fr.columnconfigure(0, weight=1)

        top = ttk.Frame(fr)
        top.grid(row=0, column=0, sticky='ew')
        md3e.Btn(top, text='检查签名', style='Accent.TButton',
                   command=self.refresh_sign).pack(side='left')
        md3e.Btn(top, text='智能重签', command=lambda: self.resign_current(False)).pack(
            side='left', padx=8)
        md3e.Btn(top, text='强制重签全部',
                   command=lambda: self.resign_current(True)).pack(side='left')
        md3e.Btn(top, text='撤销上一步', command=self.undo).pack(side='left', padx=8)
        md3e.Btn(top, text='清零 ROMINFO',
                   command=self.zero_rominfo).pack(side='left')
        md3e.Btn(top, text='自定义密钥…', command=self.pick_keys).pack(side='right')

        self.sign_summary = tk.StringVar(value=i18n.tr('未载入镜像'))
        ttk.Label(fr, textvariable=self.sign_summary, style='Muted.TLabel',
                  justify='left', wraplength=820).grid(row=1, column=0, sticky='ew',
                                                       pady=(6, 8))

        cols = ('obj', 'state', 'note')
        self.sign_tree = ttk.Treeview(fr, columns=cols, show='headings', height=8)
        for c, t, w, a in (('obj', '对象', 220, 'w'), ('state', '结果', 90, 'center'),
                           ('note', '说明', 460, 'w')):
            self.sign_tree.heading(c, text=t)
            self.sign_tree.column(c, width=w, anchor=a, stretch=(c == 'note'))
        self.sign_tree.grid(row=2, column=0, sticky='ew')
        self.sign_tree.tag_configure('ok', foreground=C['ok'])
        self.sign_tree.tag_configure('bad', foreground=C['err'])
        self.sign_tree.tag_configure('warn', foreground=C['warn'])

        ttk.Label(fr, text='重签使用内置 MTK 测试密钥（keys/）；设备若用私有密钥，'
                           '「检查」会显示不匹配，重签后的镜像也不会被该设备接受。',
                  style='Muted.TLabel', wraplength=820, justify='left').grid(
            row=3, column=0, sticky='w', pady=(6, 0))

        wrap, self.sign_text = self.make_text(fr, height=9, wrap='word')
        wrap.grid(row=4, column=0, sticky='nsew', pady=(8, 0))
        self.sign_items = []

    def _sign_keys(self):
        try:
            return mtk_sign.load_keys(self.keys_dir)
        except Exception:
            return {}

    def refresh_sign(self):
        self.sign_tree.delete(*self.sign_tree.get_children())
        self.sign_items = []
        if self.studio.data is None:
            self.sign_summary.set(i18n.tr('未载入镜像'))
            self.set_text(self.sign_text, '打开 LK 镜像或 preloader.bin 后可检查证书链与签名。')
            return
        data = bytes(self.studio.data)
        keys = self._sign_keys()
        self.progress_start(i18n.tr('正在检查签名…'), total=2)
        try:
            if self.studio.kind == 'preloader' or data[:3] == b'MMM':
                rep = mtk_sign.analyze_preloader(data, keys)
            else:
                rep = mtk_sign.analyze_lk(data, keys)
        except Exception as e:
            self.progress_done()
            self.sign_summary.set('无法分析此镜像')
            self.set_text(self.sign_text,
                          '分析失败：%s\n\n可能是 ELF 版 LK 或未签名的变体。' % e)
            return
        self.progress_set(2, 2, i18n.tr('正在渲染签名报告…'))
        if rep.get('format') == 'preloader':
            self._sign_render_preloader(rep)
        else:
            self._sign_render_lk(rep)
        self.progress_done()

    def _sign_row(self, obj, state, note, tag):
        iid = str(len(self.sign_items))
        self.sign_items.append({'obj': obj, 'state': state, 'note': note})
        self.sign_tree.insert('', 'end', iid=iid, tags=(tag,), values=(obj, state, note))

    def _sign_render_lk(self, rep):
        parts = rep['parts']
        total_sig = ok_sig = test_img = test_root = bad_parts = 0
        for p in parts:
            data_ok, hdr_ok = p['data_ok'], p['hdr_ok']
            good = (data_ok is not False) and (hdr_ok is not False) and bool(p['cert2_sig_ok'])
            if not good:
                bad_parts += 1
            self._sign_row(p['name'], '正常' if good else '异常',
                           '数据 hash %s，段头 hash %s，证书 %d 个'
                           % ('一致' if data_ok else ('不一致' if data_ok is False else '未找到'),
                              '一致' if hdr_ok else ('不一致' if hdr_ok is False else '未找到'),
                              len(p['certs'])),
                           'ok' if good else 'bad')
            for idx, c in enumerate(p['certs']):
                label = 'cert1（根证书）' if idx == 0 else 'cert2（镜像证书）'
                if c['sig_ok'] is not None:
                    total_sig += 1
                    ok_sig += 1 if c['sig_ok'] else 0
                if c['is_test'] is True:
                    if idx == 0:
                        test_root += 1
                    else:
                        test_img += 1
                st = '签名有效' if c['sig_ok'] else ('签名无效' if c['sig_ok'] is False else '未验证')
                self._sign_row('  %s / %s' % (p['name'], label), st,
                               '公钥指纹 %s%s' % (c['fp'] or '-',
                                                  '，MTK 测试密钥' if c['is_test'] else ''),
                               'ok' if c['sig_ok'] else 'bad')

        lay = rep['layout']
        lines = ['镜像格式：MTK LK 容器（%d 段，header=0x200，对齐=%s）'
                 % (len(lay['sections']), lay['fallback_align']),
                 '分区数：%d，尾部数据：%d 字节' % (len(parts), lay['trailer']),
                 '']
        for p in parts:
            lines.append('[%s]  数据 %s（0x%X 字节，对齐 %d）'
                         % (p['name'], hsize(p['data_size']), p['data_size'], p['align']))
            lines.append('  数据 hash：%s…  %s'
                         % (p['data_hash'].hex()[:32],
                            '一致' if p['data_ok'] else
                            ('不一致' if p['data_ok'] is False else '未找到')))
            lines.append('  段头 hash：%s…  %s'
                         % (p['hdr_hash'].hex()[:32],
                            '一致' if p['hdr_ok'] else
                            ('不一致' if p['hdr_ok'] is False else '未找到')))
            if p['cert1_fp']:
                lines.append('  cert1 指纹：%s  %s'
                             % (p['cert1_fp'],
                                'MTK 测试根密钥' if p['cert1_is_test'] else '设备自有根密钥'))
            if p['cert2_fp']:
                lines.append('  cert2 指纹：%s  %s'
                             % (p['cert2_fp'],
                                'MTK 测试镜像密钥' if p['cert2_is_test'] else '设备自有镜像密钥'))
            for c in p['certs']:
                if c['sig_ok'] is False:
                    lines.append('  ! 证书签名校验失败，证书内容可能被改过')
            lines.append('')
        lines += ['说明：',
                  '· 智能重签只处理 hash 已变化的分区，未改动的分区保留原签名；',
                  '· 强制重签会重签所有分区的 cert2；',
                  '· 重签不会替换证书链，设备不是 MTK 测试密钥签的，重签后仍然验不过。']
        self.set_text(self.sign_text, '\n'.join(lines))
        self.sign_summary.set('%d 个分区（%d 个异常），证书签名 %d/%d 通过；'
                              'MTK 测试密钥：根 %d，镜像 %d'
                              % (len(parts), bad_parts, ok_sig, total_sig,
                                 test_root, test_img))

    def _sign_render_preloader(self, rep):
        if not rep.get('ok'):
            self.sign_summary.set('未找到签名结构')
            self.set_text(self.sign_text, rep.get('error', '未知错误'))
            return
        rows = [
            ('GFH 头', '正常', '偏移 0x%X，容器 %s，sig_type=%d'
             % (rep['gfh'], rep['container'], rep['sig_type']), 'ok'),
            ('内容哈希', '一致' if rep['hash_ok'] else '不一致',
             '存储 %s…，计算 %s…' % (rep['content_hash'].hex()[:16],
                                    rep['computed_hash'].hex()[:16]),
             'ok' if rep['hash_ok'] else 'bad'),
            ('Block1（根证书）', '签名有效' if rep['sig1_ok'] else '签名无效',
             '根公钥指纹 %s%s' % (rep['root_mod_fp'],
                                 '，MTK 测试密钥' if rep['root_is_test'] else ''),
             'ok' if rep['sig1_ok'] else 'bad'),
            ('Block2（镜像签名）', '签名有效' if rep['sig2_ok'] else '签名无效',
             '镜像公钥指纹 %s%s' % (rep['img_mod_fp'],
                                  '，MTK 测试密钥' if rep['img_is_test'] else ''),
             'ok' if rep['sig2_ok'] else 'bad'),
            ('AND_ROMINFO_v', '存在' if rep['rominfo_present'] else '已清零/不存在',
             ('偏移 0x%X' % rep['rominfo_offset']) if rep['rominfo_present']
             else '可用上方按钮清零', 'ok' if rep['rominfo_present'] else 'warn'),
        ]
        for obj, st, note, tag in rows:
            self._sign_row(obj, st, note, tag)
        lines = ['镜像格式：MTK Preloader（%s）' % rep['container'],
                 'GFH 偏移：0x%X    内容起始：0x%X    签名区：0x%X'
                 % (rep['gfh'], rep['content_start'], rep['sig_region_start']),
                 'file_len=0x%X    content_offset=0x%X    sig_len=0x%X'
                 % (rep['file_len'], rep['content_offset'], rep['sig_len']),
                 '',
                 '内容哈希（SHA256）：',
                 '  存储 %s' % rep['content_hash'].hex(),
                 '  计算 %s' % rep['computed_hash'].hex(),
                 '  %s' % ('一致' if rep['hash_ok'] else '不一致 —— 镜像被改过，需要重签'),
                 '',
                 'Block1：根公钥指纹 %s（%s）'
                 % (rep['root_mod_fp'], 'MTK 测试密钥' if rep['root_is_test'] else '设备自有密钥'),
                 'Block2：镜像公钥指纹 %s（%s）'
                 % (rep['img_mod_fp'], 'MTK 测试密钥' if rep['img_is_test'] else '设备自有密钥'),
                 'Block1 签名：%s    Block2 签名：%s'
                 % ('有效' if rep['sig1_ok'] else '无效',
                    '有效' if rep['sig2_ok'] else '无效'),
                 '',
                 '重签只更新 Block2 的内容哈希与签名，Block1（根密钥绑定）保持原样；',
                 '清零 AND_ROMINFO_v 后必须重签，否则内容哈希对不上。']
        self.set_text(self.sign_text, '\n'.join(lines))
        self.sign_summary.set('%s preloader：哈希%s，Block1 %s，Block2 %s，AND_ROMINFO_v %s'
                              % (rep['container'],
                                 '一致' if rep['hash_ok'] else '不一致',
                                 '有效' if rep['sig1_ok'] else '无效',
                                 '有效' if rep['sig2_ok'] else '无效',
                                 '存在' if rep['rominfo_present'] else '已清零'))

    def resign_current(self, force=False):
        if self.studio.data is None:
            msg.showinfo(APP_TITLE, '请先打开镜像', parent=self.root)
            return
        data = bytes(self.studio.data)
        keys = self._sign_keys()
        kind = self.studio.kind
        if kind == 'preloader':
            r = mtk_sign.analyze_preloader(data, keys)
            if not r.get('ok'):
                msg.showerror(APP_TITLE,
                                     '这个 preloader 没有可识别的 GFH / SLA 签名结构，无法重签。',
                                     parent=self.root)
                return
            tip = '将更新内容哈希并重签 Block2（根证书 Block1 不动）。'
        else:
            tip = ('将重签所有分区的 cert2（包括 hash 未变化的）。'
                   if force else '只重签 hash 已变化的分区，未改动的保留原签名。')
        if not msg.askyesno(APP_TITLE, tip + '\n\n使用密钥目录：\n%s\n\n继续？'
                                   % (self.keys_dir or mtk_sign.KEYS_DIR), parent=self.root):
            return
        self.set_status(i18n.tr('正在重签…'))
        self.root.update_idletasks()
        self.progress_start(i18n.tr('正在重签…'), total=2)
        self.progress_show_now()
        try:
            if kind == 'preloader':
                new, logs, changed = mtk_sign.resign_preloader(data, keys)
            else:
                new, logs, changed = mtk_sign.resign_lk(data, keys, force=force)
        except Exception as e:
            self.progress_done()
            msg.showerror(APP_TITLE, '重签失败：%s' % e, parent=self.root)
            self.set_status(i18n.tr('重签失败'))
            return
        self.progress_set(2, 2, '正在写回镜像…')
        if not changed and not force:
            self.progress_done()
            msg.showinfo(APP_TITLE, '所有分区的 hash 都正确，无需重签。\n\n'
                                           + '\n'.join(logs), parent=self.root)
            self.set_status(i18n.tr('无需重签'))
            return
        self.studio.replace_all(new, 'resign')
        self.sync_memory_to_workspace()
        self.progress_done()
        self.refresh_all()
        self.refresh_sign()
        self.log(self.sign_text, '[重签结果]')
        for line in logs:
            self.log(self.sign_text, '  ' + line)
        self.set_status(i18n.trf('重签完成：%s', logs[0] if logs else i18n.tr('已写入')))
        msg.showinfo(APP_TITLE, '\n'.join(logs), parent=self.root)

    def zero_rominfo(self):
        if self.studio.data is None:
            msg.showinfo(APP_TITLE, '请先打开镜像', parent=self.root)
            return
        new, off = mtk_sign.zero_rominfo(bytes(self.studio.data))
        if off is None:
            msg.showinfo(APP_TITLE,
                                '没找到 AND_ROMINFO_v，当前镜像可能已清零或不是 UFS_BOOT 格式。',
                                parent=self.root)
            return
        if not msg.askyesno(
                APP_TITLE,
                '将把偏移 0x%X 起的 16 字节 AND_ROMINFO_v 魔数清零，\n'
                '让 DA 回退到宽松模式。\n\n清零后必须重签 preloader，是否继续？' % off,
                parent=self.root):
            return
        self.studio.patch([{'offset': off, 'hex': '00' * 16}], label='zero-rominfo')
        self.sync_memory_to_workspace()
        self.refresh_all()
        self.refresh_sign()
        if msg.askyesno(APP_TITLE, '已清零 AND_ROMINFO_v。\n\n现在立即重签 preloader？',
                               parent=self.root):
            self.resign_current(False)
        else:
            self.set_status(i18n.tr('已清零 AND_ROMINFO_v（未重签，刷机会校验失败）'))

    def pick_keys(self):
        d = filedialog.askdirectory(
            title='选择密钥目录（含 img_prvk.pem / img_pubk.pem）', parent=self.root)
        if not d:
            return
        keys = mtk_sign.load_keys(d)
        if not keys.get('img'):
            msg.showerror(APP_TITLE, '该目录没有可用的 img_prvk.pem（RSA 私钥）。',
                                 parent=self.root)
            return
        self.keys_dir = d
        self.refresh_sign()
        self.set_status(i18n.trf('已切换签名密钥目录：%s', d))

    # ---------- 反汇编 ----------
    def _tab_disasm(self):
        fr = ttk.Frame(self.nb, padding=14)
        self.nb.add(fr, text='反汇编')
        fr.rowconfigure(1, weight=1)
        fr.columnconfigure(0, weight=1)

        top = ttk.Frame(fr)
        top.grid(row=0, column=0, sticky='ew', pady=(0, 10))
        ttk.Label(top, text='偏移').pack(side='left')
        self.dis_off_var = tk.StringVar(value='0')
        ent = ttk.Entry(top, textvariable=self.dis_off_var, width=14)
        ent.pack(side='left', padx=6)
        ent.bind('<Return>', lambda e: self.do_disasm())
        self.dis_mode = ttk.Combobox(top, values=('thumb', 'arm'), state='readonly', width=8)
        self.dis_mode.set('thumb')
        self.dis_mode.pack(side='left', padx=(10, 0))
        ttk.Label(top, text='条数').pack(side='left', padx=(10, 0))
        self.dis_count = tk.StringVar(value='200')
        ttk.Entry(top, textvariable=self.dis_count, width=7).pack(side='left', padx=6)
        md3e.Btn(top, text='反汇编', style='Accent.TButton',
                   command=self.do_disasm).pack(side='left')
        if not server.have_capstone():
            ttk.Label(top, text='未检测到 capstone', style='Muted.TLabel').pack(side='left', padx=10)

        wrap, self.dis_text = self.make_text(fr, height=22, wrap='word')
        wrap.grid(row=1, column=0, sticky='nsew')

    # ---------- 差异 ----------
    def _tab_diff(self):
        fr = ttk.Frame(self.nb, padding=14)
        self.nb.add(fr, text='差异对比')
        fr.rowconfigure(1, weight=1)
        fr.columnconfigure(0, weight=1)
        top = ttk.Frame(fr)
        top.grid(row=0, column=0, sticky='ew', pady=(0, 10))
        md3e.Btn(top, text='刷新对比', command=self.refresh_diff).pack(side='left')
        ttk.Label(top, text='对比对象：当前内存镜像 vs 载入时的原始镜像',
                  style='Muted.TLabel').pack(side='left', padx=10)
        wrap, self.diff_text = self.make_text(fr, height=22, wrap='word')
        wrap.grid(row=1, column=0, sticky='nsew')

    # ---------- 文本 / 提示 ----------
    def _tab_strings(self):
        fr = ttk.Frame(self.nb, padding=14)
        self.nb.add(fr, text='文本')
        fr.rowconfigure(2, weight=1)
        fr.columnconfigure(0, weight=1)
        self.str_items = []

        top = ttk.Frame(fr)
        top.grid(row=0, column=0, sticky='ew')
        ttk.Label(top, text='过滤').pack(side='left')
        self.str_filter = tk.StringVar(value='')
        ent = ttk.Entry(top, textvariable=self.str_filter, width=30)
        ent.pack(side='left', padx=6)
        ent.bind('<Return>', lambda e: self.refresh_strings())
        self.str_enc = ttk.Combobox(top, values=('全部', 'utf8', 'utf16'),
                                    state='readonly', width=10)
        self.str_enc.set('全部')
        self.str_enc.pack(side='left', padx=(4, 0))
        md3e.Btn(top, text='扫描 / 过滤', style='Accent.TButton',
                   command=self.refresh_strings).pack(side='left', padx=8)
        ttk.Label(top, text='双击定位到十六进制', style='Muted.TLabel').pack(side='left')
        self.str_hint = ttk.Label(top, text='', style='Muted.TLabel')
        self.str_hint.pack(side='right')

        cols = ('off', 'enc', 'len', 'text')
        self.str_tree = ttk.Treeview(fr, columns=cols, show='headings', height=12)
        for c, t, w, a in (('off', '偏移', 100, 'e'), ('enc', '编码', 58, 'center'),
                           ('len', '长度', 52, 'e'), ('text', '字符串内容', 260, 'w')):
            self.str_tree.heading(c, text=t)
            self.str_tree.column(c, width=w, anchor=a, stretch=(c == 'text'))
        self.str_tree.grid(row=2, column=0, sticky='nsew', pady=(8, 8))
        self.str_tree.bind('<<TreeviewSelect>>', lambda e: self._pick_string())
        self.str_tree.bind('<Double-1>', lambda e: self._string_to_hex())
        sb = ttk.Scrollbar(fr, orient='vertical', command=self.str_tree.yview)
        sb.grid(row=2, column=1, sticky='ns', pady=(8, 8))
        self.str_tree.configure(yscrollcommand=sb.set)

        edit = ttk.Frame(fr)
        edit.grid(row=3, column=0, sticky='ew')
        self.str_old_lbl = ttk.Label(edit, text='选中一条字符串后可在这里改写（等长或更短）',
                                     style='Muted.TLabel')
        self.str_old_lbl.pack(anchor='w')
        row = ttk.Frame(fr)
        row.grid(row=4, column=0, sticky='ew', pady=(6, 0))
        self.str_new = tk.StringVar()
        e2 = ttk.Entry(row, textvariable=self.str_new)
        e2.pack(side='left', fill='x', expand=True)
        e2.bind('<Return>', lambda ev: self.write_string())
        md3e.Btn(row, text='写入', style='Accent.TButton',
                   command=self.write_string).pack(side='left', padx=8)

    def refresh_strings(self):
        if self.studio.data is None:
            msg.showinfo(APP_TITLE, '请先打开镜像', parent=self.root)
            return
        self._str_token = getattr(self, '_str_token', 0) + 1
        token = self._str_token
        data = bytes(self.studio.data)
        kw = self.str_filter.get().strip().lower()
        enc = self.str_enc.get()
        enc_all = self.str_enc.current() == 0      # 下拉第一项是「全部」（会随语言翻译）
        self.set_status(i18n.tr('正在后台扫描字符串…'))
        self.str_hint.configure(text=i18n.tr('扫描中…'))
        self.progress_start(i18n.tr('正在扫描字符串…'))

        def work():
            allstr = scan_strings(data, 4, 200000)
            items = [s for s in allstr
                     if (enc_all or s['enc'] == enc)
                     and (not kw or kw in s['text'].lower())]
            self._ui_queue.put(lambda: self._finish_strings(token, items))

        threading.Thread(target=work, daemon=True).start()

    def _finish_strings(self, token, items):
        if token != getattr(self, '_str_token', 0):
            return
        self.progress_done()
        self.str_items = items[:3000]
        self.str_tree.delete(*self.str_tree.get_children())
        for i, s in enumerate(self.str_items):
            self.str_tree.insert('', 'end', iid=str(i), values=(
                '0x%X' % s['offset'], s['enc'], len(s['text']), s['text'][:120]))
        self.str_hint.configure(text='共 %d 条，显示 %d 条' % (len(items), len(self.str_items)))
        self.set_status(i18n.trf('字符串扫描完成：%d 条匹配', len(items)))

    def _pick_string(self):
        sel = self.str_tree.selection()
        if not sel:
            return
        s = self.str_items[int(sel[0])]
        self.str_old_lbl.configure(
            text='0x%X  [%s]  %s' % (s['offset'], s['enc'], s['text'][:160]))
        self.str_new.set(s['text'])

    def _string_to_hex(self):
        sel = self.str_tree.selection()
        if not sel:
            return
        s = self.str_items[int(sel[0])]
        self.hex_off_var.set('%X' % s['offset'])
        self.edit_off_var.set('%X' % s['offset'])
        self.nb.select(2)
        self.goto_hex()

    def write_string(self):
        if self.studio.data is None:
            msg.showinfo(APP_TITLE, '请先打开镜像', parent=self.root)
            return
        sel = self.str_tree.selection()
        if not sel:
            msg.showinfo(APP_TITLE, '请先选中一条字符串', parent=self.root)
            return
        s = self.str_items[int(sel[0])]
        new = self.str_new.get()
        if s['enc'] == 'utf16':
            raw = new.encode('utf-16-le')
            cap = len(s['text']) * 2
        else:
            raw = new.encode('utf-8')
            cap = len(s['text'])
        if len(raw) > cap:
            extra = len(raw) - cap
            tail = bytes(self.studio.data[s['offset'] + cap:s['offset'] + cap + extra])
            if len(tail) < extra:
                tail += b'\x00' * (extra - len(tail))
            if any(tail):
                if not msg.askyesno(
                        APP_TITLE,
                        '新文本比原来长 %d 字节（%d → %d）。\n'
                        '会覆盖其后的非空白数据，可能影响其它字符串或导致无法开机。\n\n确定继续？'
                        % (extra, cap, len(raw)), parent=self.root):
                    return
            else:
                self.set_status(i18n.trf('新文本加长 %d 字节，占用后续空白填充', extra))
        elif len(raw) < cap:
            raw = raw + b'\x00' * (cap - len(raw))
        try:
            self.studio.patch([{'offset': s['offset'], 'hex': raw.hex()}],
                              label='string', grow=True)
        except Exception as e:
            msg.showerror(APP_TITLE, '写入失败：\n%s' % e, parent=self.root)
            return
        self.sync_memory_to_workspace()
        self.refresh_all()
        self.set_status(i18n.trf('已改写字符串 @0x%X：%s', s['offset'], new[:60]))

    # ---------- 文件操作 ----------
    def open_image(self, path=None):
        if not path:
            paths = filedialog.askopenfilenames(
                title='选择 LK / Preloader 镜像（可多选，支持批量）',
                filetypes=[('镜像文件', '*.img *.bin *.elf *.lk'), ('所有文件', '*.*')])
            if not paths:
                return
        else:
            paths = [path]
        self.open_paths(list(paths))

    def open_paths(self, paths):
        """拖入/多选：每个文件独立解析成一个文档，互不冲突。"""
        if not paths:
            return
        for p in paths:
            if os.path.isdir(p):
                continue
            self._loading += 1
            self.progress_start(i18n.trf('正在解析 %s …', os.path.basename(p)))
            threading.Thread(target=self._load_worker, args=(p,), daemon=True).start()

    def _load_worker(self, path):
        try:
            with open(path, 'rb') as f:
                data = f.read()
            st = server.Studio()
            st.load(data, os.path.basename(path))
            ws = Workspace(self.home)
            ws.dir = ws.path_for(os.path.basename(path), data)
            fresh = not ws.has_manifest()
            if fresh:
                ws.unpack(st, os.path.basename(path), progress=self._progress_async)
        except Exception as e:
            err = str(e)
            self._ui_queue.put(lambda: self._load_error(path, err))
            return
        self._ui_queue.put(lambda: self._finish_load(path, st, ws, fresh))

    def _load_error(self, path, err):
        self._load_finished()
        msg.showerror(APP_TITLE, '载入失败：\n%s\n\n%s' % (path, err), parent=self.root)

    def _load_finished(self):
        self._loading = max(0, self._loading - 1)
        if not self._loading:
            self.progress_done()

    def _finish_load(self, path, st, ws, fresh):
        restoring = bool(self._restoring)
        self._load_finished()
        if not fresh and not restoring:
            reuse = msg.askyesno(
                APP_TITLE,
                '工作区已存在：\n%s\n\n是否用当前镜像重新解包并覆盖段文件？\n'
                '（选“否”则沿用磁盘上已有的文件，稍后可从工作区重新打包）' % ws.dir,
                parent=self.root)
            if reuse:
                name = os.path.basename(path)
                self.progress_start(i18n.tr('正在重新解包到工作区…'))

                def work():
                    try:
                        ws.unpack(st, name, progress=self._progress_async)
                        self._ui_queue.put(
                            lambda: self._reunpack_done(ws.dir))
                    except Exception as e:
                        err = str(e)
                        self._ui_queue.put(lambda: self._reunpack_failed(err))

                threading.Thread(target=work, daemon=True).start()
        if restoring:
            self._restoring = max(0, self._restoring - 1)
        doc = Doc(st, ws, os.path.basename(path), path)
        self.docs.append(doc)
        self._switch_doc(len(self.docs) - 1)
        self.set_status(i18n.trf('已载入 %s', doc.label()))

    def _reunpack_done(self, wdir):
        self.progress_done()
        self.set_status(i18n.trf('工作区已重新解包：%s', wdir))

    def _reunpack_failed(self, err):
        self.progress_done()
        msg.showerror(APP_TITLE, '解包到工作区失败：\n%s' % err, parent=self.root)

    def _switch_doc(self, idx):
        if not (0 <= idx < len(self.docs)):
            return
        self.doc = self.docs[idx]
        self.studio = self.doc.studio
        self.ws = self.doc.ws
        self.doc_box.configure(values=['%d. %s' % (i + 1, d.label())
                                       for i, d in enumerate(self.docs)])
        self.doc_box.current(idx)
        self.str_items = []
        try:
            self.str_tree.delete(*self.str_tree.get_children())
        except Exception:
            pass
        self.str_filter.set('')
        self.hex_off_var.set('0')
        self.lib_cat = None             # 切换文档后按镜像类型重选补丁库分类
        self.refresh_all()
        if self.doc.ws.has_manifest() and not self.doc.studio.sections:
            self._auto_load_manifest_layout(self.doc.ws.dir)

    def close_doc(self):
        idx = self.doc_box.current()
        if not self.docs or idx < 0:
            return
        gone = self.docs.pop(idx)
        gone_dir = gone.ws.dir
        if gone_dir and os.path.isdir(gone_dir):
            shutil.rmtree(gone_dir, ignore_errors=True)
            self.set_status(i18n.trf('已关闭 %s 并删除工作区 %s', gone.label(), gone_dir))
        self._save_session()
        if not self.docs:
            self.doc = None
            self.studio = server.Studio()
            self.ws = Workspace(self.home)
            self.doc_box.configure(values=[])
            self.doc_box.set('')
            self.refresh_all()
            self.root.title('%s v%s' % (APP_TITLE, APP_VER))
            self.set_status(i18n.tr('已关闭全部文档'))
            return
        self._switch_doc(min(idx, len(self.docs) - 1))

    def _enable_drop(self):
        """Windows 下接收拖拽文件（WM_DROPFILES）。

        Tk 顶层窗口有多层 HWND，winfo_id() 返回的层级随版本变化；
        这里把 Tk 子窗口、GetParent、GA_ROOT 全部注册并子类化，哪一层收到都能处理。
        """
        if os.name != 'nt':
            return
        try:
            import ctypes
            from ctypes import wintypes
            user32 = ctypes.windll.user32
            shell32 = ctypes.windll.shell32
            user32.GetParent.restype = wintypes.HWND
            user32.GetParent.argtypes = [wintypes.HWND]
            user32.GetAncestor.restype = wintypes.HWND
            user32.GetAncestor.argtypes = [wintypes.HWND, ctypes.c_uint]
            shell32.DragAcceptFiles.argtypes = [wintypes.HWND, wintypes.BOOL]
            shell32.DragQueryFileW.argtypes = [ctypes.c_void_p, ctypes.c_uint,
                                               ctypes.c_wchar_p, ctypes.c_uint]
            shell32.DragQueryFileW.restype = ctypes.c_uint
            shell32.DragFinish.argtypes = [ctypes.c_void_p]
            WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_longlong, ctypes.c_void_p, ctypes.c_uint,
                                         ctypes.c_void_p, ctypes.c_void_p)
            user32.GetWindowLongPtrW.restype = ctypes.c_void_p
            user32.GetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int]
            user32.SetWindowLongPtrW.restype = ctypes.c_void_p
            user32.SetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
            user32.CallWindowProcW.restype = ctypes.c_longlong
            user32.CallWindowProcW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint,
                                               ctypes.c_void_p, ctypes.c_void_p]

            child = int(self.root.winfo_id())
            hwnds = []
            for h in (child, int(user32.GetParent(child) or 0),
                      int(user32.GetAncestor(child, 2) or 0)):   # GA_ROOT = 2
                if h and h not in hwnds:
                    hwnds.append(h)

            self._drop_olds = {}
            self._drop_procs = []

            def _proc(h, msg, wp, lp):
                try:
                    if msg == 0x0233:  # WM_DROPFILES
                        total = shell32.DragQueryFileW(ctypes.c_void_p(wp), 0xFFFFFFFF, None, 0)
                        paths = []
                        for i in range(int(total)):
                            ln = shell32.DragQueryFileW(ctypes.c_void_p(wp), i, None, 0)
                            buf = ctypes.create_unicode_buffer(int(ln) + 1)
                            shell32.DragQueryFileW(ctypes.c_void_p(wp), i, buf, int(ln) + 1)
                            if buf.value:
                                paths.append(buf.value)
                        shell32.DragFinish(ctypes.c_void_p(wp))
                        if paths:
                            q = getattr(self, '_ui_queue', None)
                            if q is not None:
                                q.put(lambda: self.open_paths(paths))
                            else:
                                self.open_paths(paths)
                        return 0
                    old = self._drop_olds.get(int(h or 0))
                    if old:
                        return user32.CallWindowProcW(ctypes.c_void_p(old), h, msg, wp, lp)
                except Exception:
                    pass
                return 0

            for h in hwnds:
                try:
                    shell32.DragAcceptFiles(wintypes.HWND(h), True)
                    old = user32.GetWindowLongPtrW(ctypes.c_void_p(h), -4)
                    proc = WNDPROC(_proc)
                    user32.SetWindowLongPtrW(ctypes.c_void_p(h), -4,
                                             ctypes.cast(proc, ctypes.c_void_p))
                    self._drop_olds[h] = old
                    self._drop_procs.append(proc)
                except Exception:
                    pass
        except Exception:
            pass
        except Exception:
            pass

    def on_close(self):
        """关闭窗口时询问是否清理本次解包的工作目录。"""
        dirs = []
        for d in self.docs:
            p = d.ws.dir
            if p and os.path.isdir(p) and p not in dirs:
                dirs.append(p)
        if dirs:
            msg = ('是否顺便清理本次解包的工作目录？\n\n'
                   '将删除 %d 个目录（含 original.img / repacked.img）：\n%s\n\n'
                   '选“否”则保留，下次打开可继续使用。'
                   % (len(dirs),
                      '\n'.join(dirs[:6]) + ('\n…' if len(dirs) > 6 else '')))
            try:
                clean = msg.askyesno(APP_TITLE, msg, parent=self.root)
            except Exception:
                clean = False
            if clean:
                for p in dirs:
                    shutil.rmtree(p, ignore_errors=True)
                try:
                    os.remove(self.session_file)
                except Exception:
                    pass
            else:
                self._save_session()
        else:
            self._save_session()
        try:
            self.root.destroy()
        except Exception:
            pass

    def _auto_load_manifest_layout(self, d):
        """沿用旧工作区时，用 manifest 校准段表（保持偏移/段序一致）。"""
        try:
            with open(os.path.join(d, 'manifest.json'), encoding='utf-8') as f:
                man = json.load(f)
            lay = man.get('layout') or {}
            if not lay.get('is_elf'):
                self.studio.reparse(lay.get('header_size'), lay.get('size_mode'), lay.get('align'))
                self.refresh_sections()
        except Exception:
            pass

    def do_unpack(self):
        if self.studio.data is None:
            msg.showinfo(APP_TITLE, '请先打开镜像', parent=self.root)
            return
        n = len(self.studio.sections)
        self.progress_start(i18n.tr('正在解包到工作区…'), total=max(1, n))
        try:
            self.ws.unpack(self.studio, self.studio.name, progress=self.progress_set)
        except Exception as e:
            self.progress_done()
            msg.showerror(APP_TITLE, '解包失败：\n%s' % e, parent=self.root)
            return
        self.progress_done()
        self.set_status(i18n.trf('已解包 %d 个段到 %s', len(self.studio.sections), self.ws.dir))
        self.refresh_overview()

    def open_folder(self):
        d = self.ws.dir
        if not d or not os.path.isdir(d):
            msg.showinfo(APP_TITLE, '还没有工作区，请先解包', parent=self.root)
            return
        try:
            if os.name == 'nt':
                os.startfile(d)
            else:
                import subprocess          # 仅非 Windows 打开目录时用，避免启动时加载
                subprocess.Popen(['xdg-open', d])
        except Exception as e:
            msg.showinfo(APP_TITLE, '打开文件夹失败：%s\n%s' % (d, e), parent=self.root)

    def sync_memory_to_workspace(self):
        """内存改动后立即回写工作区，保持磁盘与内存一致。"""
        if not self.ws.dir:
            return
        try:
            self.ws.unpack(self.studio, self.studio.name, keep_original=True, with_text=False)
        except Exception as e:
            self.set_status(i18n.trf('回写工作区失败：%s', e))

    def repack_workspace(self):
        if not self.ws.has_manifest():
            msg.showinfo(APP_TITLE, '还没有可用的工作区，请先解包', parent=self.root)
            return
        self.progress_start(i18n.tr('正在从工作区打包…'))
        try:
            blob, notes = self.ws.pack(progress=self.progress_set)
        except Exception as e:
            self.progress_done()
            msg.showerror(APP_TITLE, '重新打包失败：\n%s' % e, parent=self.root)
            return
        self.progress_done()
        base = re.sub(r'-repacked$', '', os.path.splitext(self.studio.name)[0])
        try:
            self.studio.load(blob, base + '-repacked.img')
        except Exception as e:
            msg.showerror(APP_TITLE, '打包结果无法解析为 LK 镜像：\n%s' % e, parent=self.root)
            return
        orig = os.path.join(self.ws.dir, 'original.img')
        if os.path.isfile(orig):
            with open(orig, 'rb') as f:
                self.studio.orig = f.read()   # 差异对比始终以原始镜像为基准
        out = os.path.join(self.ws.dir, 'repacked.img')
        with open(out, 'wb') as f:
            f.write(blob)
        self.refresh_all()

        verdict = ''
        if os.path.isfile(orig):
            with open(orig, 'rb') as f:
                old = f.read()
            if old == blob:
                verdict = '与原始镜像逐字节一致 ✓'
            else:
                n = sum(1 for a, b in zip(old, blob) if a != b) + abs(len(old) - len(blob))
                verdict = '与原始镜像不同：%d 字节差异' % n
        self.set_status(i18n.trf('已重新打包 → %s（%s）', out, verdict))
        msg.showinfo(APP_TITLE,
                            '已从工作区重新打包：\n%s\n\n大小：%s\nMD5：%s\n%s'
                            % (out, hsize(len(blob)), server.md5(blob), verdict),
                            parent=self.root)
        self.refresh_diff()

    def export_image(self):
        if self.studio.data is None:
            msg.showinfo(APP_TITLE, '请先打开镜像', parent=self.root)
            return
        base = os.path.splitext(os.path.basename(self.studio.name or 'lk'))[0]
        path = filedialog.asksaveasfilename(
            title='导出镜像', defaultextension='.img', initialfile=base + '-patched.img',
            filetypes=[('镜像文件', '*.img'), ('所有文件', '*.*')])
        if not path:
            return
        data = bytes(self.studio.data)
        total = max(1, len(data))
        self.progress_start(i18n.tr('正在导出镜像…'), total=total)
        try:
            with open(path, 'wb') as f:
                step = 4 * 1024 * 1024
                for i in range(0, len(data), step):
                    f.write(data[i:i + step])
                    done = min(i + step, len(data))
                    self.progress_set(done, total,
                                      i18n.trf('正在导出 %s / %s',
                                               hsize(done), hsize(len(data))))
        except Exception as e:
            self.progress_done()
            msg.showerror(APP_TITLE, '导出失败：\n%s' % e, parent=self.root)
            return
        self.progress_done()
        self.set_status(i18n.trf('已导出 %s（%s）', path, hsize(len(data))))

    def export_hex_text(self):
        """给高级用户：把当前段导出成完整十六进制文本（.hex.txt）。"""
        sel = self.sec_tree.selection()
        if not sel or self.studio.data is None:
            msg.showinfo(APP_TITLE, '请先在左侧选择一个段', parent=self.root)
            return
        s = self.studio.sections[int(sel[0])]
        if not self.ws.dir:
            msg.showinfo(APP_TITLE, '请先解包到工作区', parent=self.root)
            return
        base = '%02d_%s' % (s['index'], safe_name(s['name'], 'sec%d' % s['index']))
        path = os.path.join(self.ws.dir, base + '.hex.txt')
        pay = bytes(self.studio.data[s['payload_off']:s['payload_off'] + s['size']])
        try:
            with open(path, 'w', encoding='utf-8') as f:
                f.write(hexdump_text(pay, '%s 大小=0x%X' % (base + '.bin', len(pay))))
        except Exception as e:
            msg.showerror(APP_TITLE, '导出失败：\n%s' % e, parent=self.root)
            return
        self.set_status(i18n.trf('已导出 hex 文本：%s（比 .bin 新时会优先使用）', path))

    def extract_section(self):
        sel = self.sec_tree.selection()
        if not sel or self.studio.data is None:
            return
        s = self.studio.sections[int(sel[0])]
        path = filedialog.asksaveasfilename(
            title='导出段载荷', initialfile='%02d_%s.bin' % (s['index'], safe_name(s['name'])),
            defaultextension='.bin')
        if not path:
            return
        with open(path, 'wb') as f:
            f.write(bytes(self.studio.data[s['payload_off']:s['payload_off'] + s['size']]))
        self.set_status(i18n.trf('已导出段 %s → %s', s['name'], path))

    def replace_section(self):
        sel = self.sec_tree.selection()
        if not sel or self.studio.data is None:
            msg.showinfo(APP_TITLE, '请先在左侧选择要替换的段', parent=self.root)
            return
        idx = int(sel[0])
        if self.studio.kind == 'preloader':
            msg.showinfo(APP_TITLE, 'preloader 模式不支持整段替换（可直接改字节后导出）',
                                parent=self.root)
            return
        if self.studio.layout.get('is_elf'):
            msg.showinfo(APP_TITLE, 'ELF 模式不支持整段替换（可改段文件后重新打包）',
                                parent=self.root)
            return
        path = filedialog.askopenfilename(title='选择新的段载荷')
        if not path:
            return
        with open(path, 'rb') as f:
            payload = f.read()
        try:
            self.studio.replace_section(idx, payload)
        except Exception as e:
            msg.showerror(APP_TITLE, '替换失败：\n%s' % e, parent=self.root)
            return
        self.sync_memory_to_workspace()
        self.refresh_all()
        self.set_status(i18n.trf('已替换段 %d，并回写工作区', idx))

    # ---------- 数据刷新 ----------
    def refresh_all(self):
        self.refresh_sections()
        self.refresh_overview()
        self.goto_hex()
        try:
            tab = self.nb.index(self.nb.select())
        except Exception:
            tab = 0
        try:
            self.tabbar.select(tab)
        except Exception:
            pass
        if tab == 1:
            self.refresh_lib()
        elif tab == 5:
            self.refresh_diff()
        elif tab == 7:
            self.refresh_boot()
        elif tab == 8:
            self.refresh_efuse()
        elif tab == 9:
            self.refresh_sign()
        elif tab == 10:
            self.refresh_oem()
        loaded = self.studio.data is not None
        base = '%s v%s' % (APP_TITLE, APP_VER)
        self.root.title('%s —— %s' % (base, self.studio.name) if loaded else base)
        self._ws_text = (i18n.tr('工作区：') + self.ws.dir) if self.ws.dir else ''
        self._layout_status()

    def _on_tab_change(self, _evt=None):
        try:
            tab = self.nb.index(self.nb.select())
            self.tabbar.select(tab)
        except Exception:
            return
        if tab == 1:
            self.refresh_lib()
        elif tab == 5:
            self.refresh_diff()
        elif tab == 7:
            self.refresh_boot()
        elif tab == 8:
            self.refresh_efuse()
        elif tab == 9:
            self.refresh_sign()
        elif tab == 10:
            self.refresh_oem()

    def refresh_sections(self):
        self.sec_tree.delete(*self.sec_tree.get_children())
        if self.studio.data is None:
            self.sec_info.configure(text=i18n.tr('未载入镜像'))
            return
        for s in self.studio.sections:
            self.sec_tree.insert('', 'end', iid=str(s['index']), values=(
                s['index'], i18n.tr(s['name']), '0x%X' % s['offset'], hsize(s['size']),
                s['md5'][:10]))
        self.sec_info.configure(text=i18n.trf('共 %d 段', len(self.studio.sections)))

    def _show_section(self):
        sel = self.sec_tree.selection()
        if not sel:
            return
        s = self.studio.sections[int(sel[0])]
        lines = ['名称：%s' % s['name'],
                 '文件偏移：0x%X' % s['offset'],
                 '段头大小：0x%X' % s.get('header_size', 0),
                 '载荷偏移：0x%X' % s['payload_off'],
                 '载荷大小：0x%X (%s)' % (s['size'], hsize(s['size'])),
                 'MD5：%s' % s['md5']]
        if s.get('sub_size') is not None:
            lines.append('子镜像大小：0x%X' % s['sub_size'])
        self.sec_info.configure(text='\n'.join(lines))

    def refresh_overview(self):
        if self.studio.data is None:
            self.set_text(self.ov_text, '尚未载入镜像。\n\n点击右上角「打开镜像」，'
                                        '或按 Ctrl+O 选择镜像（LK 容器 / ELF / '
                                        'preloader .bin）。')
            return
        m = self.studio.meta()
        if m.get('kind') == 'preloader':
            self._overview_preloader(m)
            return
        lay = m['layout']
        lines = [
            '镜像：%s' % m['name'],
            '大小：%s（%d 字节）' % (hsize(m['size']), m['size']),
            '当前 MD5：%s' % m['md5'],
            '原始 MD5：%s' % m['orig_md5'],
            '已改动字节：%d' % m['changed'],
            '',
            '容器布局：%s' % ('ELF' if lay.get('is_elf') else 'MTK LK 容器'),
        ]
        if not lay.get('is_elf'):
            lines += ['  段头大小：0x%X' % lay['header_size'],
                      '  长度字段语义：%s' % ('仅载荷' if lay['size_mode'] == 'payload' else '含段头'),
                      '  对齐：%d' % lay['align']]
        lines += ['  段数量：%d' % len(m['sections']),
                  '  尾部数据：%d 字节' % m['trailer'],
                  '  基址：0x%08X' % m['base_va'],
                  '  反汇编：%s' % ('可用' if m['have_capstone'] else '不可用'),
                  '',
                  '工作区：%s' % (self.ws.dir or '（未创建）'),
                  '',
                  '工作区里的 00_xxx.bin 就是各段载荷，可直接用任意十六进制工具修改；',
                  '改完回到这里点「从工作区重新打包」即可生成新镜像。']
        self.set_text(self.ov_text, '\n'.join(lines))

    def _overview_preloader(self, m):
        """preloader（MMM）概览：解析字段 + 安全字符串分析报告。"""
        p = m.get('preloader') or {}
        t = self.ov_text
        t.configure(state='normal')
        t.delete('1.0', 'end')

        def put(line, tag=None):
            t.insert('end', line + '\n', tag or ())

        entry = p.get('entry')
        put('镜像：%s' % m['name'])
        put('大小：%s（%d 字节）' % (hsize(m['size']), m['size']))
        put('当前 MD5：%s' % m['md5'])
        put('原始 MD5：%s' % m['orig_md5'])
        put('已改动字节：%d' % m['changed'])
        put('')
        put('镜像格式：MTK Preloader（%s）' % (p.get('container') or 'MMM'), 'title')
        put('  头部：magic=%r  头长度=0x%X  名字=%s  版本=0x%X'
            % (p.get('magic'), p.get('hdr_size', 0), p.get('name', ''), p.get('version', 0)))
        put('  平台名：%s' % (p.get('platform') or '（未找到 AND_ROMINFO_v）'))
        if entry is not None:
            put('  入口地址：0x%08X（Thumb，实际入口 0x%08X）' % (entry, entry & ~1))
        else:
            put('  入口地址：未找到启动桩（ldr r12,[pc] / bx r12）')
        put('  代码区偏移：0x%X    数据/字符串区偏移：0x%X'
            % (p.get('code_start', 0), p.get('data_start', 0)))
        put('  SECCTRL 标志：%s' % (', '.join('0x%X' % v for v in p.get('secctrl', [])) or '（未找到）'))
        put('  SECRO 哈希：%s' % (p.get('secro_hash') or '（未找到 AND_SECRO_v）'))
        put('')
        findings = p.get('findings') or []
        put('安全相关字符串分析（%d 条，点击或双击条目跳转到十六进制）：' % len(findings), 'title')
        for f in findings:
            put('0x%08X  %s  —— %s' % (f['offset'], f['text'], f['note']), f['level'])
        if not findings:
            put('（未命中已知安全字符串）')
        put('')
        put('preloader 模式不做容器重排：修改字节后可直接导出镜像。')
        put('工作区：%s' % (self.ws.dir or '（未创建）'))
        t.configure(state='disabled')
        t.see('1.0')

    def _ov_jump(self, evt=None):
        """点击概览里的分析条目，跳到对应的十六进制偏移。"""
        if evt is None or self.studio.data is None:
            return
        try:
            idx = self.ov_text.index('@%d,%d' % (evt.x, evt.y))
        except Exception:
            return
        tags = self.ov_text.tag_names(idx)
        for lv in ('high', 'mid', 'info'):
            if lv not in tags:
                continue
            line = self.ov_text.get('%s linestart' % idx, '%s lineend' % idx)
            mm = re.search(r'0x([0-9A-Fa-f]+)', line)
            if mm:
                off = int(mm.group(1), 16)
                self.hex_off_var.set('%X' % max(0, off - 32))
                self.edit_off_var.set('%X' % off)
                self.nb.select(2)
                self.goto_hex()
                self.set_status(i18n.trf('已跳转到 0x%X（%s）', off, line.strip()[:60]))
            return

    # ---------- 补丁库 ----------
    def _sig_home_path(self):
        return os.path.join(self.home, 'signatures.json')

    def _load_signatures(self):
        for p in (self._sig_home_path(), server.SIGFILE):
            if not os.path.isfile(p):
                continue
            try:
                with open(p, encoding='utf-8') as f:
                    doc = json.load(f)
                items = doc.get('items', []) if isinstance(doc, dict) else doc
                if isinstance(items, list) and items:
                    return items
            except Exception:
                continue
        return []

    def _save_signatures(self, items):
        path = self._sig_home_path()
        with open(path, 'w', encoding='utf-8') as f:
            json.dump({'items': items}, f, ensure_ascii=False, indent=2)
        return path

    def edit_patchlib(self):
        win = tk.Toplevel(self.root)
        win.title('编辑补丁库（JSON）')
        win.geometry('%dx%d' % (self._s(900), self._s(640)))
        win.configure(bg=C['bg'])
        top = ttk.Frame(win, padding=self._s(10))
        top.pack(fill='x')
        ttk.Label(top, text='直接编辑 JSON：id / name / sig / rep / desc / scope / risk',
                  style='Muted.TLabel').pack(side='left')
        body = ttk.Frame(win, padding=(10, 0, 10, 10))
        body.pack(fill='both', expand=True)
        wrap, txt = self.make_text(body, height=26)
        wrap.pack(fill='both', expand=True)
        txt.configure(state='normal')
        txt.insert('1.0', json.dumps({'items': self._load_signatures()},
                                     ensure_ascii=False, indent=2))

        def save():
            try:
                doc = json.loads(txt.get('1.0', 'end'))
                items = doc.get('items') if isinstance(doc, dict) else doc
                if not isinstance(items, list) or not items:
                    raise ValueError('items 不能为空')
                for it in items:
                    for k in ('id', 'name', 'sig', 'rep'):
                        if k not in it:
                            raise ValueError('缺少字段 %s' % k)
                    server.parse_sig(it['sig'])
                    bytes.fromhex(str(it['rep']).replace(' ', ''))
            except Exception as e:
                msg.showerror(APP_TITLE, '补丁库格式错误：\n%s' % e, parent=win)
                return
            try:
                path = self._save_signatures(items)
            except Exception as e:
                msg.showerror(APP_TITLE, '保存失败：\n%s' % e, parent=win)
                return
            self.lib_cache.clear()
            self.lib_scan_key = None
            self.refresh_lib()
            self.set_status(i18n.trf('补丁库已保存：%s（%d 条）', path, len(items)))
            win.destroy()

        bar = ttk.Frame(win, padding=(10, 0, 10, 10))
        bar.pack(fill='x')
        md3e.Btn(bar, text='保存并重新检测', style='Accent.TButton',
                   command=save).pack(side='right')
        md3e.Btn(bar, text='取消', command=win.destroy).pack(side='right', padx=8)

    def import_patch_text(self):
        path = filedialog.askopenfilename(
            title='导入补丁（JSON 或文本）',
            filetypes=[('补丁文件', '*.json *.txt'), ('所有文件', '*.*')])
        if not path:
            return
        items = list(self._load_signatures())
        by_id = {it['id']: it for it in items}
        added = 0
        try:
            with open(path, encoding='utf-8', errors='replace') as f:
                raw = f.read()
            if path.lower().endswith('.json'):
                doc = json.loads(raw)
                new_items = doc.get('items') if isinstance(doc, dict) else doc
                for it in new_items:
                    by_id[it['id']] = it
                    added += 1
            else:
                for line in raw.splitlines():
                    line = line.strip()
                    if not line or line.startswith('#'):
                        continue
                    desc = ''
                    if '#' in line:
                        line, desc = line.split('#', 1)
                    sep = '->' if '->' in line else ('=>' if '=>' in line else None)
                    if not sep:
                        continue
                    sig, rep = line.split(sep, 1)
                    sig, rep = sig.strip(), rep.strip()
                    server.parse_sig(sig)
                    bytes.fromhex(rep.replace(' ', ''))
                    pid = 'txt_%s' % re.sub(r'\W+', '', sig.replace(' ', ''))[:16]
                    base = pid
                    k = 2
                    while pid in by_id:
                        pid = '%s_%d' % (base, k)
                        k += 1
                    by_id[pid] = {'id': pid, 'name': (desc.strip() or '导入补丁 ' + pid),
                                  'desc': desc.strip(), 'sig': sig, 'rep': rep,
                                  'scope': 'all', 'risk': 'safe'}
                    added += 1
        except Exception as e:
            msg.showerror(APP_TITLE, '导入失败：\n%s' % e, parent=self.root)
            return
        out = list(by_id.values())
        try:
            self._save_signatures(out)
        except Exception as e:
            msg.showerror(APP_TITLE, '保存失败：\n%s' % e, parent=self.root)
            return
        self.lib_cache.clear()
        self.lib_scan_key = None
        self.refresh_lib()
        self.set_status(i18n.trf('已导入 %d 条补丁，补丁库共 %d 条', added, len(out)))

    def _detect_library(self, data, sigs, progress=None):
        out = []
        total = max(1, len(sigs))
        for i, item in enumerate(sigs):
            try:
                sig = server.parse_sig(item['sig'])
            except Exception:
                continue
            hits = server.find_sig(data, sig) if data else []
            cat = item.get('cat') or item.get('category') or 'verify'
            if cat not in self.CAT_ITEMS:
                cat = 'verify'
            out.append({'id': item['id'], 'name': item['name'], 'desc': item.get('desc', ''),
                        'name_en': item.get('name_en', ''), 'desc_en': item.get('desc_en', ''),
                        'sig': item['sig'], 'rep': item['rep'], 'risk': item.get('risk', 'safe'),
                        'scope': item.get('scope', 'all'),
                        'category': cat, 'hits': hits,
                        'count': len(hits)})
            if progress and (i % 5 == 0 or i == total - 1):
                try:
                    progress(i + 1, total,
                             i18n.trf('扫描特征码 %d/%d：%s', i + 1, total,
                                      self._lib_name(item)))
                except Exception:
                    pass
        return out

    @staticmethod
    def _lib_name(it):
        """按当前语言取补丁名（没有英文时回退中文原文）。"""
        if i18n.LANG == 'en':
            return it.get('name_en') or it['name']
        return it['name']

    @staticmethod
    def _lib_desc(it):
        if i18n.LANG == 'en':
            return it.get('desc_en') or it.get('desc', '')
        return it.get('desc', '')

    # 分类显示名（all 只用于筛选按钮）
    CAT_NAMES = {'all': '全部', 'fastboot': 'FastBoot', 'verify': '启动校验',
                 'dmverity': 'DM-Verity', 'props': '系统属性', 'preloader': 'Preloader'}
    CAT_ORDER = ('all', 'fastboot', 'verify', 'dmverity', 'props', 'preloader')
    CAT_ITEMS = ('fastboot', 'verify', 'dmverity', 'props', 'preloader')

    def _on_cat_filter(self, cat):
        self.lib_cat = cat
        self._render_lib()

    def _sync_cat_buttons(self):
        for cat, btn in self.cat_btns.items():
            try:
                btn.configure(style='Accent.TButton' if cat == self.lib_cat else 'TButton')
            except Exception:
                pass

    def _lib_cache_key(self):
        """缓存键 = 文档 + 当前内容哈希；内容变了才需要重新扫描。"""
        if self.studio.data is None:
            return None
        return (id(self.studio), hashlib.md5(bytes(self.studio.data)).hexdigest())

    def refresh_lib(self):
        """有缓存直接渲染；没有则后台扫描，避免每次点页签都卡一下。"""
        if self.studio.data is None:
            self.lib = []
            self.lib_scan_key = None
            self._render_lib()
            return
        key = self._lib_cache_key()
        if key in self.lib_cache:
            self.lib = self.lib_cache[key]
            self.lib_scan_key = None
            self._render_lib()
            return
        if self.lib_scan_key == key:
            return
        self.lib_scan_key = key
        self.lib = []
        data = bytes(self.studio.data)
        sigs = self._load_signatures()
        self.lib_tree.delete(*self.lib_tree.get_children())
        self.lib_desc.configure(text=i18n.tr('正在检测特征码…'))
        self.set_text(self.lib_log, i18n.trf(
            '正在后台扫描 %d 条特征码（镜像 %s），完成后自动刷新…',
            len(sigs), hsize(len(data))))
        self.progress_start(i18n.tr('正在检测补丁特征码…'), total=max(1, len(sigs)))

        def work():
            try:
                lib = self._detect_library(data, sigs, progress=self._progress_async)
            except Exception:
                lib = []
            self._ui_queue.put(lambda: self._finish_lib(key, lib))

        threading.Thread(target=work, daemon=True).start()

    def _finish_lib(self, key, lib):
        self.lib_scan_key = None
        self.progress_done()
        if key != self._lib_cache_key():
            return
        self.lib_cache[key] = lib
        while len(self.lib_cache) > 6:
            self.lib_cache.pop(next(iter(self.lib_cache)))
        self.lib = lib
        self._render_lib()

    def _render_lib(self):
        kind = getattr(self.studio, 'kind', 'lk')
        if self.lib_cat not in self.CAT_NAMES:
            self.lib_cat = 'preloader' if kind == 'preloader' else 'all'
        self._sync_cat_buttons()
        self.lib_tree.delete(*self.lib_tree.get_children())
        self.lib_desc.configure(
            text=i18n.tr('选中一条补丁可在下方查看完整说明（双击弹窗）'))
        shown = [it for it in self.lib
                 if self.lib_cat == 'all' or it['category'] == self.lib_cat]
        for it in shown:
            tag = 'hit' if it['count'] else 'miss'
            if it['risk'] != 'safe':
                tag = 'danger' if it['count'] else 'miss'
            self.lib_tree.insert('', 'end', iid=it['id'], tags=(tag,),
                                 values=(it['id'],
                                         i18n.tr(self.CAT_NAMES.get(it['category'],
                                                                    it['category'])),
                                         self._lib_name(it), it['count'],
                                         i18n.tr('安全' if it['risk'] == 'safe' else '高风险')))
        if not self.lib:
            self.set_text(self.lib_log, i18n.tr('正在后台检测特征码…') if self.lib_scan_key
                          else i18n.tr('未载入镜像，或补丁库为空。'))
            return
        hit_n = sum(1 for i in self.lib if i['count'])
        self.set_text(self.lib_log, i18n.trf(
            '补丁库共 %d 条，当前分类（%s）显示 %d 条，当前镜像命中 %d 条。\n'
            '「应用选中」写入当前条目；「解锁 Fastboot 访问」只让 fastboot 模式可用，'
            '不等于解锁 BL。\n修改会自动回写到工作区的 .bin / .txt。',
            len(self.lib), i18n.tr(self.CAT_NAMES.get(self.lib_cat, self.lib_cat)),
            len(shown), hit_n))

    def _show_patch_desc(self, popup=False):
        sel = self.lib_tree.selection()
        if not sel:
            return
        it = next((i for i in self.lib if i['id'] == sel[0]), None)
        if not it:
            return
        cat = i18n.tr(self.CAT_NAMES.get(it['category'], '启动校验'))
        try:
            wrap = max(400, self.lib_tree.winfo_width() - 24)
        except Exception:
            wrap = 760
        self.lib_desc.configure(
            wraplength=wrap,
            text=i18n.trf('[%s] %s  命中 %d 处\n%s',
                          cat, self._lib_name(it), it['count'], self._lib_desc(it)))
        if popup:
            msg.showinfo(self._lib_name(it),
                                self._lib_desc(it) or i18n.tr('（无说明）'),
                                parent=self.root)

    def batch_apply_safe(self):
        if not self.docs:
            msg.showinfo(APP_TITLE, i18n.tr('还没有打开任何镜像'), parent=self.root)
            return
        if not msg.askyesno(
                APP_TITLE, i18n.trf('对已打开的 %d 个镜像批量应用安全补丁并导出 repacked.img？',
                                    len(self.docs)), parent=self.root):
            return
        sigs = self._load_signatures()
        done, failed = 0, []
        self.set_status(i18n.tr('批量处理中…'))
        self.root.update_idletasks()
        for d in self.docs:
            st = d.studio
            try:
                data = bytes(st.data) if st.data is not None else b''
                for item in sigs:
                    if item.get('risk', 'safe') != 'safe':
                        continue
                    try:
                        hits = server.find_sig(data, server.parse_sig(item['sig']))
                    except Exception:
                        continue
                    if not hits:
                        continue
                    if item.get('scope') == 'first':
                        hits = hits[:1]
                    try:
                        rep, _clip = self._align_rep(item)
                        st.patch([{'offset': h, 'hex': rep.hex()} for h in hits],
                                 label=item['id'])
                    except Exception:
                        pass
                d.ws.unpack(st, st.name, keep_original=True, with_text=False)
                blob, _ = d.ws.pack()
                with open(os.path.join(d.ws.dir, 'repacked.img'), 'wb') as f:
                    f.write(blob)
                done += 1
            except Exception as e:
                failed.append('%s: %s' % (d.name, e))
        self.refresh_all()
        msg = i18n.trf('批量完成：%d 个镜像已应用并导出 repacked.img', done)
        if failed:
            msg += i18n.tr('\n\n失败：\n') + '\n'.join(failed[:6])
        msg.showinfo(APP_TITLE, msg, parent=self.root)
        self.set_status(msg.splitlines()[0])

    def apply_category(self, cat, label):
        label = i18n.tr(label)
        if self.studio.data is None:
            msg.showinfo(APP_TITLE, '请先打开镜像', parent=self.root)
            return
        targets = [i for i in self.lib if i['count'] and i.get('category') == cat]
        if not targets:
            msg.showinfo(APP_TITLE,
                                i18n.trf('当前镜像没有命中的「%s」补丁。\n'
                                         '不同机型的函数序言不同，可在补丁库里导入对应机型的特征码。',
                                         label), parent=self.root)
            return
        n = self._apply_items(targets)
        self.set_status(i18n.trf('%s：应用 %d 条补丁，共 %d 处修改',
                                 label, len(targets), n))

    @staticmethod
    def _align_rep(it):
        """把替换字节对齐到特征码长度，返回 (rep, 被截断的字节数)。

        sig 里的 ?? 通配位也计入覆盖范围：rep 比 sig 长时多出来的字节会改到函数
        边界外的指令，这里直接截断并告警。rep 比 sig 短是合法的——其余字节保持原值。
        """
        rep = bytes.fromhex(str(it['rep']).replace(' ', ''))
        try:
            sig_len = len(server.parse_sig(it['sig']))
        except Exception:
            sig_len = 0
        if sig_len and len(rep) > sig_len:
            return rep[:sig_len], len(rep) - sig_len
        return rep, 0

    def _apply_items(self, items):
        total = 0
        failed = []
        self.progress_start(i18n.tr('正在应用补丁…'), total=max(1, len(items)))
        for i, it in enumerate(items):
            name = self._lib_name(it)
            self.progress_set(i + 1, len(items),
                              i18n.trf('应用补丁 %d/%d：%s', i + 1, len(items), name))
            try:
                rep, clipped = self._align_rep(it)
                if clipped:
                    sig_len = len(server.parse_sig(it['sig']))
                    line = i18n.trf('[注意] %s：替换长度 %d 超过特征码 %d，已截断',
                                    name, sig_len + clipped, sig_len)
                    failed.append(line)
                    self.log(self.lib_log, line)
                hits = it['hits'][:1] if it['scope'] == 'first' else it['hits']
                changed = self.studio.patch(
                    [{'offset': h, 'hex': rep.hex()} for h in hits], label='lib:' + it['id'])
            except Exception as e:
                line = i18n.trf('[失败] %s：%s', name, e)
                failed.append(line)
                self.log(self.lib_log, line)
                continue
            total += len(changed)
            # 应用后复检：命中位置必须真的写成 rep；全部命中模式下特征码也不应再命中
            data = bytes(self.studio.data) if self.studio.data is not None else b''
            bad = [h for h in hits if data[h:h + len(rep)] != rep]
            left = 0 if it['scope'] == 'first' else len(
                server.find_sig(data, server.parse_sig(it['sig'])))
            if bad or left:
                line = i18n.trf('[未生效] %s：复检仍有 %d 处未变成目标字节',
                                name, len(bad) or left)
                failed.append(line)
                self.log(self.lib_log, line)
            else:
                self.log(self.lib_log,
                         i18n.trf('[已应用] %s：%d 处（复检通过）', name, len(changed)))
        self.progress_done()
        if total:
            self.sync_memory_to_workspace()
            self.refresh_all()
        if failed:
            msg.showwarning(
                APP_TITLE,
                i18n.trf('%d 条补丁存在问题：\n%s', len(failed),
                         '\n'.join(failed[:8])),
                parent=self.root)
        return total

    def apply_selected_patch(self):
        if self.studio.data is None:
            msg.showinfo(APP_TITLE, i18n.tr('请先打开镜像'), parent=self.root)
            return
        sel = self.lib_tree.selection()
        if not sel:
            msg.showinfo(APP_TITLE, i18n.tr('请先选择一条补丁'), parent=self.root)
            return
        item = next(i for i in self.lib if i['id'] == sel[0])
        if not item['count']:
            msg.showinfo(APP_TITLE, i18n.tr('该补丁在当前镜像中没有命中'), parent=self.root)
            return
        n = self._apply_items([item])
        self.set_status(i18n.trf('已应用补丁 %s，共 %d 处', self._lib_name(item), n))

    def apply_all_patches(self):
        if self.studio.data is None:
            msg.showinfo(APP_TITLE, i18n.tr('请先打开镜像'), parent=self.root)
            return
        targets = [i for i in self.lib if i['count']]
        if not targets:
            msg.showinfo(APP_TITLE, i18n.tr('当前镜像没有命中任何补丁'), parent=self.root)
            return
        risky = [self._lib_name(i) for i in targets if i['risk'] != 'safe']
        msg = i18n.trf('将应用 %d 条命中的补丁（共 %d 处）。',
                       len(targets), sum(len(i['hits']) for i in targets))
        if risky:
            msg += i18n.tr('\n\n其中包含高风险项：\n') + '\n'.join(risky)
        if not msg.askyesno(APP_TITLE, msg + i18n.tr('\n\n继续？'), parent=self.root):
            return
        n = self._apply_items(targets)
        self.set_status(i18n.trf('已应用 %d 条补丁，共 %d 处修改', len(targets), n))

    def apply_safe_patches(self):
        if self.studio.data is None:
            msg.showinfo(APP_TITLE, i18n.tr('请先打开镜像'), parent=self.root)
            return
        targets = [i for i in self.lib if i['count'] and i['risk'] == 'safe']
        if not targets:
            msg.showinfo(APP_TITLE, i18n.tr('没有可应用的安全补丁'), parent=self.root)
            return
        n = self._apply_items(targets)
        self.set_status(i18n.trf('已应用 %d 条安全补丁，共 %d 处修改', len(targets), n))

    def undo(self):
        if self.studio.data is None:
            return
        r = self.studio.undo_last()
        if r.get('undone'):
            self.sync_memory_to_workspace()
            self.refresh_all()
            self.set_status(i18n.tr('已撤销一步'))
        else:
            self.set_status(i18n.tr('没有可撤销的操作'))

    # ---------- 十六进制 ----------
    def goto_hex(self):
        if self.studio.data is None:
            self.set_text(self.hex_text, '未载入镜像')
            return
        try:
            off = parse_off(self.hex_off_var.get())
            ln = int(self.hex_len_var.get(), 0) or 4096
        except Exception:
            msg.showerror(APP_TITLE, '偏移/长度格式错误（偏移用十六进制，长度用十进制）',
                                 parent=self.root)
            return
        data = bytes(self.studio.data)
        ln = max(64, min(ln, 65536))
        off = max(0, min(off, max(0, len(data) - 1)))
        self.hex_off = off
        chunk = data[off:off + ln]
        lines = []
        for i in range(0, len(chunk), 16):
            row = chunk[i:i + 16]
            hexs = ' '.join('%02x' % b for b in row)
            hexs = '%-47s' % hexs
            asc = ''.join(chr(b) if 32 <= b < 127 else '.' for b in row)
            lines.append('%08X  %s  %s' % (off + i, hexs, asc))
        self.hex_text.configure(state='normal')
        self.hex_text.delete('1.0', 'end')
        self.hex_text.insert('1.0', '\n'.join(lines))
        self.hex_off_var.set('%X' % off)

    def _section_to_hex(self):
        sel = self.sec_tree.selection()
        if not sel or self.studio.data is None:
            return
        s = self.studio.sections[int(sel[0])]
        self.hex_off_var.set('%X' % s['payload_off'])
        self.edit_off_var.set('%X' % s['payload_off'])
        self.nb.select(2)
        self.goto_hex()

    def write_hex(self):
        if self.studio.data is None:
            msg.showinfo(APP_TITLE, '请先打开镜像', parent=self.root)
            return
        try:
            off = parse_off(self.edit_off_var.get())
            hexs = re.sub(r'[^0-9a-fA-F]', '', self.edit_hex_var.get())
            if not hexs:
                raise ValueError('十六进制内容为空')
            if len(hexs) % 2:
                raise ValueError('十六进制长度必须为偶数')
            self.studio.patch([{'offset': off, 'hex': hexs}], label='hex', grow=True)
        except Exception as e:
            msg.showerror(APP_TITLE, '写入失败：\n%s' % e, parent=self.root)
            return
        self.sync_memory_to_workspace()
        self.refresh_all()
        self.set_status(i18n.trf('已写入 0x%X（%d 字节），并回写工作区', off, len(hexs) // 2))

    def apply_hex_edits(self):
        """把十六进制视图里的改动直接写回（支持行尾加长 / 超出文件长度）。"""
        if self.studio.data is None:
            msg.showinfo(APP_TITLE, '请先打开镜像', parent=self.root)
            return
        content = self.hex_text.get('1.0', 'end-1c')
        ops = []
        skipped = 0
        for line in content.splitlines():
            m = re.match(r'^\s*([0-9A-Fa-f]{4,16})\s{2,}((?:[0-9A-Fa-f]{2}(?:\s+|$))+)', line)
            if not m:
                if line.strip():
                    skipped += 1
                continue
            hexs = re.sub(r'\s+', '', m.group(2)).lower()
            if not hexs or len(hexs) % 2:
                skipped += 1
                continue
            try:
                ops.append({'offset': int(m.group(1), 16), 'hex': hexs})
            except Exception:
                skipped += 1
        if not ops:
            msg.showinfo(APP_TITLE, '没有识别到可应用的十六进制行。\n'
                                           '请只修改每行偏移后面的十六进制部分。', parent=self.root)
            return
        try:
            changed = self.studio.patch(ops, label='hex-edit', grow=True)
        except Exception as e:
            msg.showerror(APP_TITLE, '应用失败：\n%s' % e, parent=self.root)
            return
        self.sync_memory_to_workspace()
        self.refresh_all()
        self.goto_hex()
        total = sum(c['len'] for c in changed)
        self.set_status('已应用 %d 处编辑、共 %d 字节%s'
                        % (len(changed), total, ('，忽略 %d 行' % skipped) if skipped else ''))

    # ---------- 搜索 / 引用 ----------
    def do_search(self):
        if self.studio.data is None:
            msg.showinfo(APP_TITLE, '请先打开镜像', parent=self.root)
            return
        mode = self.search_mode.get()
        pat = self.search_var.get()
        if not pat:
            return
        self._search_token += 1
        token = self._search_token
        self.set_status(i18n.tr('搜索中…'))
        self.set_text(self.search_log, '正在后台搜索…')
        self.progress_start(i18n.tr('正在搜索…'))

        def work():
            try:
                r = self.studio.search(mode, pat, 2000)
            except Exception as e:
                err = str(e)
                self._ui_queue.put(lambda: self._search_failed(err))
                return
            self._ui_queue.put(lambda: self._finish_search(token, r))

        threading.Thread(target=work, daemon=True).start()

    def _search_failed(self, err):
        self.progress_done()
        msg.showerror(APP_TITLE, '搜索失败：\n%s' % err, parent=self.root)

    def _finish_search(self, token, r):
        if token != self._search_token or self.studio.data is None:
            return
        self.progress_done()
        data = bytes(self.studio.data)
        self.hit_tree.delete(*self.hit_tree.get_children())
        shown = r['hits'][:500]
        for h in shown:
            sec = self._section_of(h) or '-'
            chunk = data[h:h + 24]
            prev = ''.join(chr(b) if 32 <= b < 127 else '.' for b in chunk)
            hexp = ' '.join('%02x' % b for b in chunk[:8])
            self.hit_tree.insert('', 'end', iid=str(h),
                                 values=('0x%X' % h, sec, '%s   %s' % (hexp, prev)))
        extra = '' if r['count'] <= len(shown) else '，仅显示前 %d 条' % len(shown)
        self.set_text(self.search_log,
                      '共 %d 处命中%s（双击跳转到十六进制）。' % (r['count'], extra))
        self.set_status(i18n.trf('搜索完成：%d 处命中', r['count']))

    def _hit_to_hex(self):
        sel = self.hit_tree.selection()
        if not sel:
            return
        off = int(sel[0])
        self.hex_off_var.set('%X' % max(0, off - 32))
        self.edit_off_var.set('%X' % off)
        self.nb.select(2)
        self.goto_hex()

    def do_xref(self):
        if self.studio.data is None:
            return
        sel = self.hit_tree.selection()
        try:
            target = int(sel[0]) if sel else parse_off(self.hex_off_var.get())
        except Exception:
            msg.showinfo(APP_TITLE, '请先选中一条搜索结果，或在十六进制页填写偏移',
                                parent=self.root)
            return
        try:
            r = self.studio.xref(target)
        except Exception as e:
            msg.showerror(APP_TITLE, '引用分析失败：\n%s' % e, parent=self.root)
            return
        lines = ['目标偏移 0x%X（VA 0x%08X），找到 %d 处 Thumb 引用：'
                 % (target, r['va'], len(r['refs']))]
        for ref in r['refs']:
            funcs = '、'.join('0x%X(%s)' % (f['offset'], f['kind']) for f in ref['funcs']) or '未识别'
            lines.append('  引用 0x%X（段 %s，%s）字面量 0x%X  候选函数：%s'
                         % (ref['insn'], ref.get('in_section') or '-', ref['kind'],
                            ref['literal'], funcs))
        self.set_text(self.search_log, '\n'.join(lines))
        self.set_status(i18n.trf('引用分析：%d 处', len(r['refs'])))

    def _section_of(self, off):
        for s in self.studio.sections:
            if s['offset'] <= off < s['offset'] + s.get('span', s['size']):
                return s['name']
        return None

    # ---------- OEM 解锁 ----------
    def _tab_oem(self):
        fr = ttk.Frame(self.nb, padding=14)
        self.nb.add(fr, text='OEM')
        fr.rowconfigure(3, weight=1)
        fr.columnconfigure(0, weight=1)

        top = ttk.Frame(fr)
        top.grid(row=0, column=0, sticky='ew')
        md3e.Btn(top, text='检查解锁能力', style='Accent.TButton',
                   command=self.refresh_oem).pack(side='left')
        md3e.Btn(top, text='一键应用解锁补丁',
                   command=self.apply_oem_patches).pack(side='left', padx=8)
        md3e.Btn(top, text='撤销上一步', command=self.undo).pack(side='left')
        self.oem_summary = tk.StringVar(value=i18n.tr('未载入镜像'))
        ttk.Label(top, textvariable=self.oem_summary, style='Muted.TLabel').pack(
            side='left', padx=(14, 0))

        cols = ('item', 'st', 'off', 'note')
        self.oem_tree = ttk.Treeview(fr, columns=cols, show='headings', height=8)
        for c, t, w, a in (('item', '项目', 210, 'w'), ('st', '状态', 56, 'center'),
                           ('off', '偏移', 90, 'e'), ('note', '说明', 420, 'w')):
            self.oem_tree.heading(c, text=t)
            self.oem_tree.column(c, width=w, anchor=a, stretch=(c == 'note'))
        self.oem_tree.grid(row=2, column=0, sticky='ew', pady=(8, 8))
        self.oem_tree.bind('<Double-1>', lambda e: self._oem_to_hex())
        self.oem_items = []

        wrap, self.oem_text = self.make_text(fr, height=10, wrap='word')
        wrap.grid(row=3, column=0, sticky='nsew')

    def refresh_oem(self):
        self.oem_tree.delete(*self.oem_tree.get_children())
        self.oem_items = []
        if self.studio.data is None:
            self.oem_summary.set(i18n.tr('未载入镜像'))
            self.set_text(self.oem_text,
                          '打开 lk.img 后，这里会检查 fastboot OEM 解锁命令、unlock_ability、'
                          'seccfg 等能力，并给出解锁步骤。')
            return
        r = server.analyze_oem_unlock(bytes(self.studio.data))
        self.oem_items = r['items']
        for i, it in enumerate(r['items']):
            self.oem_tree.insert('', 'end', iid=str(i), values=(
                it['name'], i18n.tr('有' if it['present'] else '无'),
                ('0x%X' % it['offset']) if it['present'] else '-', it['note']))
        present = sum(1 for x in r['items'] if x['present'])
        self.oem_summary.set(i18n.trf('命中 %d / %d 项', present, len(r['items'])))

        if r['has_flashing_unlock'] or r['has_oem_unlock']:
            verdict = 'LK 自带解锁命令，正常情况下可以直接走 fastboot 解锁流程。'
        else:
            verdict = ('LK 里没有找到解锁命令，说明本机 LK 未编译该命令；'
                       '只能改 LK（需要源码重编 / 注入）或用 mtkclient 走 BROM 方案。')
        L = ['OEM / fastboot 解锁能力：',
             '· fastboot oem unlock：%s' % ('有' if r['has_oem_unlock'] else '无'),
             '· fastboot flashing unlock：%s' % ('有' if r['has_flashing_unlock'] else '无'),
             '· unlock_ability 许可检查：%s' % ('有' if r['has_unlock_ability'] else '无'),
             '· 解锁确认菜单：%s' % ('有' if r['has_menu'] else '无'),
             '· seccfg / lock_state：%s' % ('有' if r['has_seccfg'] else '无'),
             '',
             '结论：' + verdict,
             '',
             '标准流程：',
             '1. 系统设置 → 开发者选项 → 打开「OEM 解锁」（把 unlock_ability 置 1）；',
             '2. 关机进 fastboot，执行 fastboot flashing unlock（老机型用 fastboot oem unlock）；',
             '3. 按音量键确认，重启后出现 Orange State 警告属正常；',
             '4. 命令存在但总被拒绝时，常见原因：',
             '   · oeminfo 里的解锁许可位没写 → 用 mtkclient 读/写 oeminfo；',
             '   · seccfg 还是 locked → mtkclient 执行 seccfg unlock；',
             '   · 运营商/工程机限制 → 无法用镜像补丁解决。',
             '',
             '「一键应用解锁补丁」= 应用补丁库里 FastBoot 分类的命中项（解锁命令访问、'
             '警告屏跳过等）。它不会写 oeminfo / seccfg，也不会替你刷机。',
             '双击列表行可跳到对应字符串位置。']
        self.set_text(self.oem_text, '\n'.join(L))

    def _oem_to_hex(self):
        sel = self.oem_tree.selection()
        if not sel or self.studio.data is None:
            return
        it = self.oem_items[int(sel[0])]
        if not it['present']:
            return
        self.hex_off_var.set('%X' % it['offset'])
        self.edit_off_var.set('%X' % it['offset'])
        self.nb.select(2)
        self.goto_hex()

    def apply_oem_patches(self):
        if self.studio.data is None:
            msg.showinfo(APP_TITLE, '请先打开镜像', parent=self.root)
            return
        self.set_status(i18n.tr('正在扫描解锁相关补丁…'))
        data = bytes(self.studio.data)
        sigs = self._load_signatures()
        self.progress_start(i18n.tr('正在扫描解锁相关补丁…'), total=max(1, len(sigs)))

        def work():
            lib = self._detect_library(data, sigs, progress=self._progress_async)
            targets = [i for i in lib if i['count'] and i['category'] == 'fastboot']
            self._ui_queue.put(lambda: self._finish_oem_patches(targets))

        threading.Thread(target=work, daemon=True).start()

    def _finish_oem_patches(self, targets):
        self.progress_done()
        if not targets:
            msg.showinfo(
                APP_TITLE,
                '当前镜像没有命中 FastBoot 分类的补丁。\n'
                '说明这些命令要么本来就没有，要么函数序言与内置特征码不同；\n'
                '可以在「补丁库 → 导入补丁文本」加入对应机型的特征码。', parent=self.root)
            self.set_status(i18n.tr('没有可应用的解锁补丁'))
            return
        names = '、'.join(t['name'] for t in targets[:6])
        if not msg.askyesno(
                APP_TITLE,
                '将对 %d 条命中补丁写入 %d 处修改：\n%s\n\n写入后可撤销，继续？'
                % (len(targets), sum(len(t['hits']) for t in targets), names), parent=self.root):
            return
        n = self._apply_items(targets)
        self.refresh_oem()
        self.set_status(i18n.trf('解锁补丁：%d 条，共 %d 处修改', len(targets), n))
        msg.showinfo(APP_TITLE,
                            '已应用 %d 条补丁，共 %d 处修改。\n\n'
                            '别忘了：oeminfo / seccfg 不在 lk.img 里，'
                            '解锁仍需在设备侧完成。' % (len(targets), n), parent=self.root)

    # ---------- 反汇编 ----------
    def do_disasm(self):
        if self.studio.data is None:
            msg.showinfo(APP_TITLE, '请先打开镜像', parent=self.root)
            return
        try:
            off = parse_off(self.dis_off_var.get())
            cnt = int(self.dis_count.get())
            lines = server.disasm(bytes(self.studio.data), off, cnt, self.dis_mode.get())
        except Exception as e:
            msg.showerror(APP_TITLE, '反汇编失败：\n%s' % e, parent=self.root)
            return
        out = []
        for ins in lines:
            out.append('%08X  %-14s %s' % (ins['offset'], ins['bytes'], ins['text']))
        self.set_text(self.dis_text, '\n'.join(out) or '（无输出）')
        self.set_status(i18n.trf('已反汇编 %d 条指令（0x%X 起）', len(lines), off))

    # ---------- 差异 ----------
    def refresh_diff(self):
        if self.studio.data is None:
            self.set_text(self.diff_text, '未载入镜像')
            return
        r = self.studio.diff()
        lines = ['共 %d 段差异（最多显示 400 段）' % r['count'], '']
        for d in r['ranges']:
            lines.append('0x%08X  %d 字节%s' % (d['offset'], d['len'], '（尾部）' if d.get('tail') else ''))
            lines.append('  旧：%s' % d['old'])
            lines.append('  新：%s' % d['new'])
        if r['count'] == 0:
            lines = ['当前镜像与原始镜像完全一致。']
        self.set_text(self.diff_text, '\n'.join(lines))


def pick_home(preferred):
    """优先用程序所在目录，不可写时退回 %LOCALAPPDATA%\\LKTools。"""
    candidates = [preferred]
    local = os.environ.get('LOCALAPPDATA') or os.path.join(os.path.expanduser('~'), '.lktools')
    candidates.append(os.path.join(local, 'LKTools'))
    for cand in candidates:
        try:
            os.makedirs(os.path.join(cand, 'LKTools-Workspace'), exist_ok=True)
            return cand
        except Exception:
            continue
    return preferred


def main():
    import argparse
    ap = argparse.ArgumentParser(description='LKTools 原生工作台')
    ap.add_argument('--home', default=os.path.dirname(os.path.abspath(sys.argv[0])),
                    help='工作区根目录（默认程序所在目录）')
    ap.add_argument('--load', action='append', default=None, help='启动时打开镜像（可多次）')
    ap.add_argument('--workspace', default=None, help='指定工作区根目录')
    ap.add_argument('files', nargs='*', help='镜像路径（可多个）')
    args = ap.parse_args()

    home = pick_home(args.workspace or args.home)
    root = tk.Tk()
    app = App(root, home)
    files = [p for p in (list(args.files) + list(args.load or [])) if os.path.isfile(p)]
    if files:
        app._skip_restore = True
        root.after(120, lambda: app.open_paths(files))
    try:
        root.mainloop()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    try:
        main()
    except Exception:
        import traceback
        tb = traceback.format_exc()
        try:
            logp = os.path.join(os.environ.get('TEMP') or os.environ.get('TMP') or '.',
                                'lktools-app.log')
            with open(logp, 'a', encoding='utf-8') as f:
                f.write(tb + '\n')
        except Exception:
            pass
        try:
            r = tk.Tk()
            r.withdraw()
            msg.showerror(APP_TITLE, '启动失败：\n\n' + tb[-1500:])
            r.destroy()
        except Exception:
            pass
        raise
