#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Material Design 3 Expressive（MD3E）控件：药丸按钮、页签胶囊、开关。

ttk 原生控件是直角的，做不出 MD3E 的大圆角 / 药丸形状，所以这里用 Canvas
自绘。控件只依赖一个全局调色板，切换主题时整体重绘。
"""

import tkinter as tk
import tkinter.font as tkfont
import weakref
from tkinter import ttk

PALETTE = {
    'surface': '#f6f8fc', 'surface_high': '#ffffff', 'line': '#dde3ea',
    'fg': '#1f1f1f', 'muted': '#5f6368', 'primary': '#0b57d0',
    'on_primary': '#ffffff', 'container': '#d3e3fd', 'on_container': '#041e49',
    'hover': '#e8f0fe', 'radius': 20, 'btn_h': 40, 'btn_font': 10, 'font': 10,
    'tab_active': '#d3e3fd', 'tab_active_fg': '#041e49',
    'tab_idle': '#f6f8fc', 'tab_idle_fg': '#5f6368',
    # 页签间距 / 字重：经典主题设成 0 间距、常规字重，回到 1.0.2 的矩形页签
    'tab_h': 34, 'tab_gap': 3, 'tab_row_gap': 4, 'btn_bold': True, 'tab_bold': True,
}
FAMILY = 'Microsoft YaHei UI'
_BUTTONS = []
# 字体对象与文本测量缓存：自绘按钮刷新时不再重复建 Font / 调 Tk 测量，
# 主题切换与启动时的按钮重排从数百毫秒降到几十毫秒。
_FONTS = {}
_WIDTHS = {}


def _font(w, size, weight):
    key = (id(w.tk), FAMILY, int(size), weight)
    f = _FONTS.get(key)
    if f is None:
        f = tkfont.Font(root=w, family=FAMILY, size=int(size), weight=weight)
        _FONTS[key] = f
    return f


def _text_width(w, size, weight, text):
    key = (id(w.tk), FAMILY, int(size), weight, text)
    width = _WIDTHS.get(key)
    if width is None:
        width = _font(w, size, weight).measure(text)
        if len(_WIDTHS) > 4000:
            _WIDTHS.clear()
        _WIDTHS[key] = width
    return width


def buttons():
    """遍历仍存活的按钮（弱引用，避免自绘控件造成内存泄漏）。"""
    alive = []
    for ref in list(_BUTTONS):
        b = ref()
        if b is None:
            _BUTTONS.remove(ref)
        else:
            alive.append(b)
    return alive


def configure(family=None, palette=None):
    global FAMILY
    if family:
        FAMILY = family
    if palette:
        PALETTE.update(palette)
    for b in buttons():
        try:
            b.refresh()
        except tk.TclError:
            pass


def _round_rect(cv, x1, y1, x2, y2, r, fill='', outline='', width=1):
    r = max(0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    pts = [
        x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
        x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
        x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
    ]
    return cv.create_polygon(pts, smooth=True, splinesteps=24,
                             fill=fill, outline=outline or fill, width=width)


class Btn(tk.Canvas):
    """MD3E 按钮：filled / tonal / outlined / text / tab / danger。

    兼容原 ttk.Button 的常用写法：text=、command=、style='Accent.TButton'，
    以及 configure(text=…)、configure(style=…)、cget('text')。
    """

    def __init__(self, parent, text='', command=None, style='TButton', kind=None,
                 height=None, **kw):
        pal = PALETTE
        h = height or pal['btn_h']
        bg = kw.pop('bg', None) or self._parent_bg(parent)
        super().__init__(parent, height=h, width=40, bg=bg, bd=0,
                         highlightthickness=0, cursor='hand2')
        self._text = text
        self._cmd = command
        self._kind = kind or ('filled' if str(style).startswith('Accent') else 'tonal')
        self._enabled = str(kw.get('state', 'normal')) != 'disabled'
        self._hover = False
        self._pressed = False
        self._active = False
        self._font_size = kw.get('font_size')     # None = 跟随调色板（DPI 缩放）
        self._h_override = height
        self._h = self._target_h()
        self._fit_w = self._fit_h = None
        self._fit()
        self.bind('<Configure>', lambda e: self._draw())
        self.bind('<Enter>', self._on_enter)
        self.bind('<Leave>', self._on_leave)
        self.bind('<ButtonPress-1>', self._on_press)
        self.bind('<ButtonRelease-1>', self._on_release)
        _BUTTONS.append(weakref.ref(self))

    @property
    def _fsize(self):
        return int(self._font_size or PALETTE['btn_font'])

    def _target_h(self):
        """高度：显式指定优先；否则按类型跟随调色板（缩放 / 主题切换即时生效）。"""
        if self._h_override:
            return int(self._h_override)
        if self._kind == 'tab':
            return int(PALETTE.get('tab_h', 34))
        return int(PALETTE.get('btn_h', 34))

    def _weight(self):
        if self._kind in ('filled', 'tab'):
            key = 'tab_bold' if self._kind == 'tab' else 'btn_bold'
            return 'bold' if PALETTE.get(key, True) else 'normal'
        return 'normal'

    @staticmethod
    def _parent_bg(parent):
        try:
            bg = parent.cget('bg')
            if bg:
                return bg
        except Exception:
            pass
        try:
            return ttk.Style().lookup(parent.winfo_class(), 'background') or PALETTE['surface']
        except Exception:
            return PALETTE['surface']

    # ---- 兼容层 ----
    def configure(self, cnf=None, **kw):
        redraw = False
        if 'text' in kw:
            self._text = kw.pop('text')
            redraw = True
        if 'style' in kw:
            self._kind = 'filled' if str(kw.pop('style')).startswith('Accent') else 'tonal'
            redraw = True
        if 'command' in kw:
            self._cmd = kw.pop('command')
        if 'state' in kw:
            self._enabled = str(kw.pop('state')) != 'disabled'
            redraw = True
        if redraw:
            self._fit()
            self._draw()
        if kw:
            return super().configure(cnf, **kw)
        return None

    config = configure

    def cget(self, key):
        if key == 'text':
            return self._text
        if key == 'state':
            return 'normal' if self._enabled else 'disabled'
        if key == 'style':
            return 'Accent.TButton' if self._kind == 'filled' else 'TButton'
        if key == 'textvariable':
            return ''
        return super().cget(key)

    def set_active(self, active):
        self._active = bool(active)
        self._draw()

    def refresh(self, bg=None):
        try:
            super().configure(bg=bg or self._parent_bg(self.master))
        except tk.TclError:
            pass
        self._h = self._target_h()
        self._fit()
        self._draw()

    # ---- 绘制 ----
    def _fit(self):
        try:
            size, weight = self._fsize, self._weight()
            w = _text_width(self, size, weight, self._text)
            extra = 32 if self._kind in ('filled', 'tonal') else (20 if self._kind == 'tab' else 30)
            w += extra
        except Exception:
            w = len(self._text) * 12 + 32
        w = max(56, w)
        # 主题切换 / 语言刷新会再次调用 _fit，尺寸没变时跳过 Tcl configure
        if (self._fit_w, self._fit_h) == (w, self._h):
            return
        self._fit_w, self._fit_h = w, self._h
        super().configure(width=w, height=self._h)

    def _colors(self):
        pal = PALETTE
        kind = self._kind
        if not self._enabled:
            return pal['line'], pal['muted'], pal['line']
        if kind == 'filled':
            base = pal['primary']
            return base, pal['on_primary'], base
        if kind == 'danger':
            return pal['err'], '#ffffff', pal['err']
        if kind == 'tab':
            if self._active:
                c = pal.get('tab_active', pal['container'])
                return c, pal.get('tab_active_fg', pal['on_container']), c
            if self._hover:
                return pal['hover'], pal['primary'], pal['hover']
            c = pal.get('tab_idle', pal['surface'])
            return c, pal.get('tab_idle_fg', pal['muted']), c
        if kind == 'text':
            return pal['surface'], pal['primary'], pal['surface']
        if kind == 'outlined':
            return pal['surface'], pal['primary'], pal['line']
        # tonal
        base = pal['hover'] if self._hover else pal['container']
        return base, pal['on_container'], base

    def _draw(self):
        self.delete('all')
        w = max(self.winfo_width(), 10)
        h = max(self.winfo_height(), self._h)
        fill, fg, outline = self._colors()
        if self._hover and self._enabled and self._kind in ('filled', 'danger'):
            fill = self._shade(fill, 0.9)
        if self._pressed and self._enabled:
            fill = self._shade(fill, 0.82)
        r = min(PALETTE['radius'], h / 2)
        _round_rect(self, 1, 1, w - 1, h - 1, r, fill=fill,
                    outline=(outline if self._kind == 'outlined' else fill), width=1)
        self.create_text(w / 2, h / 2, text=self._text, fill=fg,
                         font=_font(self, self._fsize, self._weight()))

    @staticmethod
    def _shade(color, factor):
        try:
            r, g, b = int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)
            return '#%02x%02x%02x' % (int(r * factor), int(g * factor), int(b * factor))
        except Exception:
            return color

    # ---- 交互 ----
    def _on_enter(self, _e):
        self._hover = True
        self._draw()

    def _on_leave(self, _e):
        self._hover = self._pressed = False
        self._draw()

    def _on_press(self, e):
        if not self._enabled:
            return
        self._pressed = True
        self._press_xy = (e.x, e.y)     # 触屏：记录按下位置，滑动超过阈值不算点击
        self._draw()

    def _on_release(self, e):
        if not self._enabled:
            return
        was = self._pressed
        self._pressed = False
        self._draw()
        if not was:
            return
        px, py = getattr(self, '_press_xy', (e.x, e.y))
        if abs(e.x - px) > 8 or abs(e.y - py) > 8:
            return
        if 0 <= e.x <= self.winfo_width() and 0 <= e.y <= self.winfo_height():
            if callable(self._cmd):
                self._cmd()


class PageStack(tk.Frame):
    """轻量页面容器，API 兼容 ttk.Notebook 的常用子集（add/select/index/tab）。

    用 Frame 叠放 + tkraise 切换，完全去掉原生页签，页签外观交给 TabBar。
    """

    def __init__(self, master):
        super().__init__(master, bg=PALETTE['surface'], bd=0, highlightthickness=0)
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        self.pages = []
        self.texts = []
        self.cur = 0
        self._cbs = []

    def add(self, page, text=''):
        page.grid(row=0, column=0, sticky='nsew')
        self.pages.append(page)
        self.texts.append(text)
        page.tkraise() if len(self.pages) == 1 else page.lower()

    def tabs(self):
        return list(self.pages)

    def index(self, which):
        if which in self.pages:
            return self.pages.index(which)
        return int(which)

    def select(self, which=None):
        if which is None:
            return self.pages[self.cur] if self.pages else None
        i = self.index(which)
        if not 0 <= i < len(self.pages):
            return None
        self.cur = i
        self.pages[i].tkraise()
        for cb in list(self._cbs):
            try:
                cb()
            except Exception:
                pass
        return self.pages[i]

    def tab(self, i, option=None, text=None):
        if text is not None:
            self.texts[i] = text
            return None
        if option == 'text':
            return self.texts[i]
        return None

    def bind(self, seq, func=None, add=None):
        if seq == '<<NotebookTabChanged>>' and func:
            self._cbs.append(lambda: func(None))
        return None

    def set_bg(self, color):
        super().configure(bg=color)
        for p in self.pages:
            try:
                p.configure(padding=p.cget('padding'))
            except Exception:
                pass


class TabBar(tk.Frame):
    """MD3E 页签条：选中项是胶囊色块，未选中是文字按钮。"""

    def __init__(self, parent, on_select=None):
        super().__init__(parent, bg=PALETTE['surface'], bd=0, highlightthickness=0)
        self.on_select = on_select
        self.buttons = []
        self.index = 0
        self.bind('<Configure>', self._on_conf)

    def set_tabs(self, texts, index=None):
        for b in self.buttons:
            b.destroy()
        self.buttons = []
        for i, text in enumerate(texts):
            b = Btn(self, text=text, kind='tab', bg=PALETTE['surface'],
                    command=lambda i=i: self._pick(i))
            self.buttons.append(b)
        self.select(self.index if index is None else index)
        self.after_idle(self._reflow)

    def _on_conf(self, e):
        if abs(getattr(self, '_last_w', 0) - e.width) > 2:
            self._last_w = e.width
            self._reflow()

    def _reflow(self):
        """按可用宽度自动换行，窗口窄时排成两行，避免页签被截断。

        间距由调色板决定：MD3E 是分开的胶囊，经典主题 gap=0 紧贴成一条，
        与 1.0.2 的原生矩形页签一致。
        """
        if not self.buttons:
            self.configure(height=1)
            return
        w = self.winfo_width()
        if w <= 1:
            w = 800
        h = int(PALETTE.get('tab_h', 34))
        gap = int(PALETTE.get('tab_gap', 3))
        vgap = int(PALETTE.get('tab_row_gap', 4))
        x = y = 0
        for b in self.buttons:
            bw = b.winfo_reqwidth()
            if x and x + bw > w:
                x = 0
                y += h + vgap
            b.place(x=x, y=y, width=bw, height=h)
            x += bw + gap
        self.configure(height=y + h)

    def _pick(self, i):
        self.select(i)
        if callable(self.on_select):
            self.on_select(i)

    def select(self, i):
        idx = max(0, min(i, len(self.buttons) - 1)) if self.buttons else 0
        self.index = idx
        for j, b in enumerate(self.buttons):
            if b._active != (j == idx):
                b.set_active(j == idx)

    def set_bg(self, color):
        self.configure(bg=color)
        for b in self.buttons:
            b.refresh(bg=color)
        self.after_idle(self._reflow)
