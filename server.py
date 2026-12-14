#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
LKTools —— MTK LK 镜像解包 / 魔改核心（同时提供可选本地 Web 界面）

特性：
  * 自动识别 MTK LK 容器（0x58881688），兼容 header 0x200/0x100、
    size 语义 payload/total、对齐 16/8/4/0x200 等魔改变体；也支持 ELF 版 LK
  * 深度解包：段表 / 段头字段 / 载荷提取 / 整段替换 / 重排重打包
  * 十六进制编辑、补丁脚本、撤销、与原始镜像逐字节差异对比
  * 字符串扫描 + ldr/add pc 引用定位 + 函数序言回溯
  * Thumb / ARM 反汇编（capstone，可选）
  * 签名补丁库（可扩展 signatures.json），一键去除校验 / 警告 / 延时

启动：python3 server.py [--port 8765] [--open] [--load 镜像]
"""

import hashlib
import io
import json
import os
import struct
import threading
import zipfile
# Web 后端依赖只在需要起 HTTP 服务时才用；原生 GUI 不需要，故惰性导入
try:
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from urllib.parse import parse_qs, quote, unquote, urlparse
    HAVE_HTTP = True
except Exception:                                   # 精简运行时可能缺少 http 模块
    HAVE_HTTP = False
    BaseHTTPRequestHandler = object
    ThreadingHTTPServer = None

    def _no_http(*a, **k):
        raise RuntimeError('当前运行时不包含 http 模块，无法启动 Web 服务')

    parse_qs = quote = unquote = urlparse = _no_http

_CS = {}


def _capstone():
    """按需加载 capstone：只有反汇编才用到，避免启动时加载 ~1 MB 的 DLL。"""
    if 'mod' not in _CS:
        try:
            from capstone import (CS_ARCH_ARM, CS_MODE_ARM, CS_MODE_LITTLE_ENDIAN,
                                  CS_MODE_THUMB, Cs)
            _CS.update(mod=True, arch=CS_ARCH_ARM, arm=CS_MODE_ARM,
                       le=CS_MODE_LITTLE_ENDIAN, thumb=CS_MODE_THUMB, cls=Cs)
        except Exception:
            _CS['mod'] = False
    return _CS


def have_capstone():
    """是否可用 capstone（只查模块位置，不实际加载 DLL）。"""
    if 'mod' in _CS:
        return bool(_CS['mod'])
    try:
        import importlib.util
        return importlib.util.find_spec('capstone') is not None
    except Exception:
        return False

ROOT = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(ROOT, 'static')
SIGFILE = os.path.join(ROOT, 'signatures.json')

MAGIC = 0x58881688
SUB_MAGIC = 0x58891689
BASE_VA = 0x48000000          # 本机 lk 的加载基址：VA = 0x48000000 + 文件偏移


def align_up(x, a):
    return (x + a - 1) & ~(a - 1) if a > 1 else x


def md5(b):
    return hashlib.md5(b).hexdigest()


def parse_sig(text):
    """'88 16 ?? 58' -> [0x88,0x16,None,0x58]"""
    text = text.replace(' ', '').replace('\n', '').replace('\t', '')
    if len(text) % 2:
        raise ValueError('签名十六进制长度必须为偶数')
    out = []
    for i in range(0, len(text), 2):
        pair = text[i:i + 2]
        out.append(None if pair in ('??', '**', '..') else int(pair, 16))
    return out


def find_sig(data, sig, limit=500):
    hits = []
    n = len(sig)
    if n == 0:
        return hits
    first = next((i for i, v in enumerate(sig) if v is not None), None)
    if first is None:
        return hits
    pos = 0
    while pos <= len(data) - n:
        idx = data.find(bytes([sig[first]]), pos + first)
        if idx < 0:
            break
        start = idx - first
        ok = True
        for i in range(n):
            if sig[i] is not None and data[start + i] != sig[i]:
                ok = False
                break
        if ok:
            hits.append(start)
            if len(hits) >= limit:
                break
        pos = start + 1
    return hits


# --------------------------------------------------------------------------- #
# 容器解析
# --------------------------------------------------------------------------- #
def parse_container(data, header_size, size_mode, align):
    """按指定规则遍历容器；不合法则抛异常。"""
    sections = []
    off = 0
    n = len(data)
    if n < header_size + 8:
        raise ValueError('文件长度不足')
    while off + header_size <= n:
        magic, size = struct.unpack_from('<II', data, off)
        if magic != MAGIC:
            break
        name = data[off + 8:off + 20].split(b'\x00')[0].decode('latin1', 'replace')
        payload_off = off + header_size
        payload_end = payload_off + size if size_mode == 'payload' else off + size
        if payload_end > n:
            raise ValueError('段 %d(%s) 越界' % (len(sections), name))
        span_end = align_up(payload_end, align)
        if span_end > n:
            span_end = n
        sections.append({
            'index': len(sections),
            'name': name,
            'offset': off,
            'header_size': header_size,
            'payload_off': payload_off,
            'size': payload_end - payload_off,
            'span': span_end - off,
            'md5': md5(data[payload_off:payload_end]),
            'sub_size': struct.unpack_from('<I', data, off + 0x34)[0]
            if off + 0x38 <= n and struct.unpack_from('<I', data, off + 0x30)[0] == SUB_MAGIC else None,
        })
        off = span_end
    if not sections:
        raise ValueError('未找到 0x58881688 段')
    return sections, data[off:]


def auto_parse(data):
    if data[:4] == b'\x7fELF':
        return parse_elf(data)
    best = None
    for header_size in (0x200, 0x100):
        for size_mode in ('payload', 'total'):
            for align in (16, 8, 4, 0x200, 0x40, 1):
                try:
                    secs, trailer = parse_container(data, header_size, size_mode, align)
                except Exception:
                    continue
                score = (len(data) - len(trailer), len(secs), -align)
                if best is None or score > best[0]:
                    best = (score, secs, trailer, header_size, size_mode, align)
    if not best:
        raise ValueError('无法识别的镜像：既不是 MTK LK 容器，也不是 ELF')
    _, secs, trailer, hs, sm, al = best
    return secs, trailer, {'header_size': hs, 'size_mode': sm, 'align': al, 'is_elf': False}


def parse_elf(data):
    if data[:4] != b'\x7fELF':
        raise ValueError('不是 ELF')
    is64 = data[4] == 2
    if is64:
        shoff, = struct.unpack_from('<Q', data, 0x28)
        shentsize, shnum, shstrndx = struct.unpack_from('<HHH', data, 0x3a)
    else:
        shoff, = struct.unpack_from('<I', data, 0x20)
        shentsize, shnum, shstrndx = struct.unpack_from('<HHH', data, 0x2e)
    sections = []
    names = b''
    if shoff and shnum:
        if is64:
            off, size = struct.unpack_from('<QQ', data, shoff + shstrndx * shentsize + 0x18)
        else:
            off, size = struct.unpack_from('<II', data, shoff + shstrndx * shentsize + 0x10)
        names = data[off:off + size]
    for i in range(shnum):
        base = shoff + i * shentsize
        if is64:
            name_off, sh_type = struct.unpack_from('<II', data, base)
            addr, off, size = struct.unpack_from('<QQQ', data, base + 0x10)
        else:
            name_off, sh_type, _flags, addr, off, size = struct.unpack_from('<IIIIII', data, base)
        nm = names[name_off:names.find(b'\x00', name_off)].decode('latin1', 'replace') if names else ''
        if not size:
            continue
        sections.append({
            'index': len(sections), 'name': nm or ('sec%d' % i),
            'offset': off, 'header_size': 0, 'payload_off': off, 'size': size,
            'span': size, 'md5': md5(data[off:off + size]),
            'sub_size': None, 'elf_type': sh_type, 'vaddr': addr,
        })
    return sections, b'', {'header_size': 0, 'size_mode': 'payload', 'align': 0, 'is_elf': True}


# --------------------------------------------------------------------------- #
# MTK Preloader（MMM 格式）
# --------------------------------------------------------------------------- #
PRELOADER_MAGIC = b'MMM\x01'
PRELOADER_BASE_VA = 0x200000                 # preloader 代码加载基址
PRELOADER_STUB = b'\x00\xc0\x9f\xe5\x1c\xff\x2f\xe1'   # ldr r12,[pc]; bx r12

# 安全相关字符串 -> (等级, 说明)，用于生成分析报告
PRELOADER_KEYWORDS = [
    ('sec_boot_check', 'high', '安全启动校验入口'),
    ('sbc_en = ', 'high', 'Secure Boot Check 开关'),
    ('SEC_POLICY', 'high', '安全策略判定（sboot_state / lock_state）'),
    ('seccfg', 'high', 'seccfg 锁状态读取/写入'),
    ('img auth', 'mid', '镜像鉴权结果（失败/通过）打印'),
    ('Authentication failure', 'high', '鉴权失败提示（签名 / MAC 不匹配）'),
    ('is forbidden', 'mid', '分区/操作白名单拒绝提示'),
    ('Not Allowed', 'mid', '分区/操作白名单拒绝提示'),
    ('write protect', 'mid', '分区写保护（清除 / 设置）'),
    ('SEC_REGION', 'mid', '安全分区（SEC_REGION）相关'),
    ('EFUSE', 'info', 'EFUSE 熔丝读取 / 烧写'),
    ('SEC CFG is valid', 'high', '安全配置有效性判定（锁状态来源）'),
]


def _cstr(data, off, size, limit=80):
    """取 off 起 size 字节内的可打印字符串。"""
    if off < 0 or off >= len(data):
        return ''
    out = []
    for b in data[off:off + size]:
        if not (32 <= b < 127):
            break
        out.append(chr(b))
    return ''.join(out)[:limit]


def _printable_span(data, off, limit=80):
    """取命中偏移所在的整条可打印字符串（最长 limit 字符）。"""
    s = off
    while s > 0 and 32 <= data[s - 1] < 127:
        s -= 1
    e = off
    n = len(data)
    while e < n and 32 <= data[e] < 127:
        e += 1
    return data[s:e][:limit].decode('latin1')


def _preloader_code_start(data):
    """启发式定位代码区起点：跳过 0xFF 填充后按 0x10 步进，4KB 窗口内
    Thumb 函数序言（2D E9 / xx B5）计数 >=6 且 0xFF 占比 <10% 的第一个位置。"""
    n = len(data)
    off = 0x200
    while off + 0x1000 <= n:
        while off < n and data[off] == 0xFF:       # 跳过头部 0xFF 填充
            off += 1
        if off + 0x1000 > n:
            break
        win = data[off:off + 0x1000]
        cnt = 0
        for i in range(0, len(win) - 1, 2):
            if win[i + 1] == 0xB5 or (win[i] == 0x2D and win[i + 1] == 0xE9):
                cnt += 1
        if cnt >= 6 and win.count(0xFF) * 10 < len(win):
            return off
        off += 0x10
    return None


def _preloader_data_start(data, code_start):
    """代码区之后第一个 4KB 块中可打印字符或 0x00 占比 >75% 的位置。"""
    n = len(data)
    off = align_up(code_start, 0x1000) + 0x1000
    while off + 0x1000 <= n:
        win = data[off:off + 0x1000]
        good = sum(1 for b in win if b == 0 or 32 <= b < 127)
        if good * 4 > len(win) * 3:
            return off
        off += 0x1000
    return n


def parse_preloader(data):
    """解析 MTK preloader（MMM 容器）；不是该格式时返回 None。"""
    if data[:4] != PRELOADER_MAGIC:
        return None
    n = len(data)
    hdr_size = struct.unpack_from('<I', data, 4)[0] if n >= 8 else 0
    name = data[8:20].split(b'\x00')[0].decode('latin1', 'replace')
    version = struct.unpack_from('<I', data, 0x14)[0] if n >= 0x18 else 0

    rominfo = data.find(b'AND_ROMINFO_v')          # 16 字节 magic，+0x14 起 16 字节平台名
    platform = _cstr(data, rominfo + 0x14, 16) if rominfo >= 0 else ''

    secctrl_off = data.find(b'AND_SECCTRL_v')      # +0x10 起 4 个 u32 安全控制标志
    if secctrl_off >= 0 and secctrl_off + 0x20 <= n:
        secctrl = list(struct.unpack_from('<IIII', data, secctrl_off + 0x10))
    else:
        secctrl = []

    secro = data.find(b'AND_SECRO_v')              # +0x14 起 16 字节 SECRO 哈希
    secro_hash = _cstr(data, secro + 0x14, 16) if secro >= 0 else ''

    stub = data.find(PRELOADER_STUB)               # 启动桩后紧跟小端入口地址
    entry = struct.unpack_from('<I', data, stub + 8)[0] \
        if stub >= 0 and stub + 12 <= n else None

    code_start = _preloader_code_start(data)
    if code_start is None:
        code_start = hdr_size or 0x200
    data_start = _preloader_data_start(data, code_start)

    sections = []

    def add_sec(nm, off, hdr, size):
        size = max(0, min(size, n - off)) if off <= n else 0
        payload_off = off if hdr else off
        sections.append({
            'index': len(sections), 'name': nm, 'offset': off, 'header_size': hdr,
            'payload_off': payload_off, 'size': size, 'span': size,
            'md5': md5(data[off:off + size]), 'sub_size': None,
        })

    add_sec('MMM 文件头', 0, hdr_size or 0x38, hdr_size or 0x38)
    add_sec('安全信息区', hdr_size, 0, code_start - hdr_size)
    add_sec('代码区', code_start, 0, data_start - code_start)
    add_sec('字符串/数据区', data_start, 0, n - data_start)

    findings = _preloader_findings(data)

    return {
        'magic': data[:4].decode('latin1'),
        'container': 'MMM',
        'hdr_size': hdr_size,
        'name': name,
        'version': version,
        'platform': platform,
        'secctrl': secctrl,
        'secro_hash': secro_hash,
        'entry': entry,
        'code_start': code_start,
        'data_start': data_start,
        'file_size': n,
        'sections': sections,
        'findings': findings,
    }


def _preloader_findings(data):
    findings = []
    seen = set()
    for kw, level, note in PRELOADER_KEYWORDS:
        needle = kw.encode('latin1')
        pos = 0
        got = 0
        while got < 3:                             # 每个关键词最多取 3 处
            idx = data.find(needle, pos)
            if idx < 0:
                break
            pos = idx + 1
            if idx in seen:
                continue
            seen.add(idx)
            findings.append({'offset': idx, 'text': _printable_span(data, idx),
                             'level': level, 'note': note})
            got += 1
    findings.sort(key=lambda f: f['offset'])
    return findings


def parse_preloader_container(data):
    """UFS_BOOT / EMMC_BOOT 包装的 preloader（GFH 由 BRLYT 指路，不是 MMM 裸格式）。"""
    n = len(data)
    if data[:8] == b'UFS_BOOT':
        ctype = 'UFS_BOOT'
    elif data[:9] == b'EMMC_BOOT':
        ctype = 'EMMC_BOOT'
    else:
        return None
    brlyt = data.find(b'BRLYT')
    if brlyt < 0 or brlyt + 0x10 > n:
        return None
    gfh = struct.unpack_from('<I', data, brlyt + 0x0c)[0]
    if gfh + 0x38 > n or struct.unpack_from('<I', data, gfh)[0] not in (0x004D4D4D, 0x014D4D4D):
        return None

    rominfo = data.find(b'AND_ROMINFO_v')
    platform = _cstr(data, rominfo + 0x14, 16) if rominfo >= 0 else ''
    secctrl_off = data.find(b'AND_SECCTRL_v')
    secctrl = list(struct.unpack_from('<IIII', data, secctrl_off + 0x10)) \
        if secctrl_off >= 0 and secctrl_off + 0x20 <= n else []
    secro = data.find(b'AND_SECRO_v')
    secro_hash = _cstr(data, secro + 0x14, 16) if secro >= 0 else ''
    stub = data.find(PRELOADER_STUB)
    entry = struct.unpack_from('<I', data, stub + 8)[0] \
        if stub >= 0 and stub + 12 <= n else None
    code_start = _preloader_code_start(data) or gfh
    data_start = _preloader_data_start(data, code_start)

    sections = [{
        'index': 0, 'name': '%s 容器' % ctype, 'offset': 0, 'header_size': 0,
        'payload_off': 0, 'size': n, 'span': n, 'md5': md5(data), 'sub_size': None,
    }]
    return {
        'magic': ctype,
        'container': ctype,
        'hdr_size': gfh,
        'name': ctype,
        'version': 0,
        'platform': platform,
        'secctrl': secctrl,
        'secro_hash': secro_hash,
        'entry': entry,
        'code_start': code_start,
        'data_start': data_start,
        'file_size': n,
        'sections': sections,
        'findings': _preloader_findings(data),
    }


def build_container(data, sections, header_size, size_mode, align, replace_idx=None, new_payload=None):
    out = bytearray()
    for s in sections:
        hdr = bytearray(data[s['offset']:s['offset'] + header_size])
        if len(hdr) < header_size:
            raise ValueError('段头越界')
        if replace_idx is not None and s['index'] == replace_idx:
            payload = new_payload
        else:
            payload = data[s['payload_off']:s['payload_off'] + s['size']]
        struct.pack_into('<I', hdr, 4, len(payload) if size_mode == 'payload' else header_size + len(payload))
        out += hdr + payload
        pad = align_up(len(out), align) - len(out)
        out += b'\x00' * pad
    return bytes(out)


# --------------------------------------------------------------------------- #
# 分析工具
# --------------------------------------------------------------------------- #
def find_xrefs(data, target_off):
    """定位 Thumb 的 ldr rX,[pc,#imm]; add rX,pc 字符串引用。

    本机 LK 的字面量池里存的是「目标偏移 - (add 指令地址 + 4)」的相对位移，
    因此 目标 = 字面量 + add 指令地址 + 4；同时兼容字面量直接存 VA 的构建。
    """
    refs = []
    n = len(data)
    target_va = (BASE_VA + target_off) & 0xFFFFFFFF
    for off in range(0, n - 4, 2):
        hw, = struct.unpack_from('<H', data, off)
        if (hw & 0xF800) != 0x4800:
            continue
        rt = (hw >> 8) & 7
        lit = ((off + 4) & ~3) + ((hw & 0xFF) * 4)
        if lit + 4 > n:
            continue
        nxt = off + 2
        if nxt + 2 > n:
            continue
        h2, = struct.unpack_from('<H', data, nxt)
        if (h2 & 0xFF00) != 0x4400 or ((h2 >> 3) & 0xF) != 0xF or (h2 & 7) != rt:
            continue
        value, = struct.unpack_from('<I', data, lit)
        if value == target_va:
            refs.append({'insn': off, 'add': nxt, 'va': target_va, 'literal': lit, 'kind': 'VA'})
        elif (value + nxt + 4) & 0xFFFFFFFF == target_off:
            refs.append({'insn': off, 'add': nxt, 'va': target_va, 'literal': lit, 'kind': 'REL'})
    return refs


def guess_func(data, off, back=0x800):
    """从引用点向前回溯最近的函数序言。"""
    cands = []
    start = max(0, off - back)
    for i in range(off - 2, start - 1, -2):
        b0, b1 = data[i], data[i + 1]
        if b1 == 0xB5:                                  # push {.., lr}
            cands.append({'offset': i, 'kind': 'push16'})
        elif i + 4 <= len(data) and b0 == 0x2D and b1 == 0xE9:   # push.w
            cands.append({'offset': i, 'kind': 'push32'})
        if len(cands) >= 3:
            break
    return cands


def disasm(data, off, count=200, mode='thumb'):
    cs = _capstone()
    if not cs['mod']:
        raise RuntimeError('未安装 capstone：pip install capstone')
    md = cs['cls'](cs['arch'], cs['le'] | (cs['thumb'] if mode == 'thumb' else cs['arm']))
    if mode == 'thumb' and off % 2:
        off -= 1
    code = data[off:off + count * 4 + 16]
    out = []
    for ins in md.disasm(bytes(code), BASE_VA + off):
        out.append({
            'offset': ins.address - BASE_VA,
            'va': ins.address,
            'bytes': bytes(ins.bytes).hex(),
            'text': ('%s %s' % (ins.mnemonic, ins.op_str)).strip(),
        })
        if len(out) >= count:
            break
    return out


# --------------------------------------------------------------------------- #
# 会话状态
# --------------------------------------------------------------------------- #
class Studio:
    def __init__(self):
        self.lock = threading.RLock()
        self.data = None
        self.orig = None
        self.name = ''
        self.kind = 'lk'
        self.preloader = None
        self.sections = []
        self.layout = {}
        self.trailer = b''
        self.undo = []
        self._meta_cache = None

    # ---- 载入 ----
    def load(self, data, name):
        with self.lock:
            self._meta_cache = None
            pre = parse_preloader(data)
            if pre is None:
                pre = parse_preloader_container(data)
            if pre is None:
                secs, trailer, layout = auto_parse(data)     # 解析失败时不改动现有状态
            # 写时复制：未修改前 data 与 orig 共用同一份原始镜像，
            # 首次 patch / undo 才复制出可变副本，省一份整镜像常驻内存。
            self.orig = data if type(data) is bytes else bytes(data)
            self.data = self.orig
            self.name = name or 'image.img'
            self.undo = []
            if pre is not None:
                # MTK preloader（MMM 容器）：单独走解析分支，不做容器重排
                self.kind = 'preloader'
                self.preloader = pre
                self.sections = pre['sections']
                self.layout = {'kind': 'preloader', 'base_va': PRELOADER_BASE_VA}
                self.trailer = b''
                return self.meta()
            self.kind = 'lk'
            self.preloader = None
            self.sections = secs
            self.layout = layout
            self.trailer = trailer
            return self.meta()

    def reparse(self, header_size=None, size_mode=None, align=None):
        with self.lock:
            if self.data is None:
                raise RuntimeError('未载入镜像')
            if self.kind == 'preloader':
                return self.meta()
            if header_size is None:
                secs, trailer, layout = auto_parse(bytes(self.data))
            else:
                secs, trailer = parse_container(bytes(self.data), int(header_size), size_mode, int(align))
                layout = {'header_size': int(header_size), 'size_mode': size_mode,
                          'align': int(align), 'is_elf': False}
            self.sections = secs
            self.trailer = trailer
            self.layout = layout
            self._meta_cache = None
            return self.meta()

    def _trim_undo(self, max_mb=64, max_n=40):
        """限制撤销栈内存：整镜像快照很大，超出预算就丢弃最早的一步。"""
        def size(t):
            if t.get('op') == 'whole':
                return len(t.get('data') or b'')
            return sum(len(x[1]) for x in t.get('items', ()))
        total = sum(size(t) for t in self.undo)
        while self.undo and (total > max_mb * 1048576 or len(self.undo) > max_n):
            total -= size(self.undo.pop(0))

    def _parse_after_edit(self):
        self._meta_cache = None
        self._trim_undo()
        if self.kind == 'preloader':
            return          # preloader 只更新 md5，段表保持不变
        try:
            secs, trailer, layout = auto_parse(bytes(self.data))
        except Exception:
            return          # 修改破坏了容器结构时保留上一次可用的段表
        self.sections, self.trailer, self.layout = secs, trailer, layout

    def meta(self):
        with self.lock:
            if self._meta_cache is not None:
                return self._meta_cache
            if self.data is None:
                return {'loaded': False, 'kind': self.kind, 'have_capstone': have_capstone()}
            if self.data == self.orig:
                changed = 0
            else:
                changed = sum(1 for a, b in zip(self.data, self.orig) if a != b)
                changed += abs(len(self.data) - len(self.orig))
            m = {
                'loaded': True,
                'kind': self.kind,
                'name': self.name,
                'size': len(self.data),
                'md5': md5(bytes(self.data)),
                'orig_md5': md5(self.orig),
                'changed': changed,
                'sections': self.sections,
                'layout': self.layout,
                'trailer': len(self.trailer),
                'undo': len(self.undo),
                'have_capstone': have_capstone(),
                'base_va': self.layout.get('base_va', BASE_VA),
            }
            if self.kind == 'preloader':
                m['preloader'] = self.preloader
            self._meta_cache = m
            return m

    # ---- 修改 ----
    def _mutable(self):
        """写时复制：真正要改字节前才把只读原始镜像复制成可变副本。"""
        if type(self.data) is not bytearray:
            self.data = bytearray(self.data)

    def patch(self, ops, label='patch', grow=False):
        with self.lock:
            if self.data is None:
                raise RuntimeError('未载入镜像')
            self._mutable()
            changed = []
            olds = []
            size_before = len(self.data)
            for op in ops:
                off = int(op['offset'])
                new = bytes.fromhex(op['hex'].replace(' ', ''))
                end = off + len(new)
                if off < 0 or (end > len(self.data) and not grow):
                    raise ValueError('偏移 0x%x + %d 超出文件范围' % (off, len(new)))
                if end > len(self.data):
                    self.data.extend(b'\x00' * (end - len(self.data)))
                old = bytes(self.data[off:end])
                if old == new:
                    continue
                self.data[off:end] = new
                changed.append({'offset': off, 'len': len(new), 'old': old.hex(), 'new': new.hex()})
                olds.append((off, old, new))
            if olds:
                self.undo.append({'op': 'bytes', 'items': olds, 'label': label,
                                  'size': size_before})
                if len(self.undo) > 200:
                    self.undo.pop(0)
                self._parse_after_edit()
            return changed

    def undo_last(self):
        with self.lock:
            if not self.undo:
                return {'undone': False}
            task = self.undo.pop()
            if task['op'] == 'bytes':
                self._mutable()
                for off, old, _new in reversed(task['items']):
                    if off + len(old) <= len(self.data):
                        self.data[off:off + len(old)] = old
                if task.get('size') is not None and task['size'] < len(self.data):
                    del self.data[task['size']:]
            elif task['op'] == 'whole':
                self.data = bytearray(task['data'])
            self._parse_after_edit()
            return {'undone': True, 'count': len(self.undo)}

    def replace_section(self, idx, payload):
        with self.lock:
            if self.kind == 'preloader':
                raise RuntimeError('preloader 模式不支持重排')
            if self.layout.get('is_elf'):
                raise RuntimeError('ELF 模式不支持重排')
            snapshot = bytes(self.data)
            built = build_container(bytes(self.data), self.sections, self.layout['header_size'],
                                    self.layout['size_mode'], self.layout['align'],
                                    replace_idx=idx, new_payload=payload)
            self.data = bytearray(built)
            self._parse_after_edit()
            self.undo.append({'op': 'whole', 'data': snapshot, 'label': 'replace-section'})
            return self.meta()

    def repack(self):
        with self.lock:
            if self.kind == 'preloader':
                return bytes(self.data)     # preloader 不做容器重建
            if self.layout.get('is_elf'):
                raise RuntimeError('ELF 模式无需重排')
            snapshot = bytes(self.data)
            built = build_container(bytes(self.data), self.sections, self.layout['header_size'],
                                    self.layout['size_mode'], self.layout['align'])
            self.data = bytearray(built + self.trailer)
            self._parse_after_edit()
            self.undo.append({'op': 'whole', 'data': snapshot, 'label': 'repack'})
            return self.meta()

    def replace_all(self, data, label='replace-all'):
        """整镜像替换（保持大小不变的操作，如重签名），可撤销。"""
        with self.lock:
            if self.data is None:
                raise RuntimeError('未载入镜像')
            snapshot = bytes(self.data)
            self.data = bytearray(data)
            self._parse_after_edit()
            self.undo.append({'op': 'whole', 'data': snapshot, 'label': label})
            if len(self.undo) > 200:
                self.undo.pop(0)
            return self.meta()

    def reload(self):
        with self.lock:
            if self.orig is None:
                raise RuntimeError('未载入镜像')
            self.data = bytearray(self.orig)
            self._parse_after_edit()
            self.undo = []
            return self.meta()

    # ---- 查询 ----
    def diff(self, limit=400):
        with self.lock:
            a, b = self.orig, bytes(self.data)
            ranges = []
            n = min(len(a), len(b))
            i = 0
            blk = 4096
            while i < n and len(ranges) < limit:
                end = min(n, i + blk)
                if a[i:end] == b[i:end]:
                    i = end
                    continue
                j = i
                while j < end and a[j] == b[j]:
                    j += 1
                if j >= end:
                    i = end
                    continue
                k = j
                while k < end and a[k] != b[k]:
                    k += 1
                ranges.append({
                    'offset': j, 'len': k - j,
                    'old': a[j:j + 48].hex(), 'new': b[j:j + 48].hex(),
                })
                i = k
            if len(b) != len(a):
                ranges.append({'offset': n, 'len': abs(len(b) - len(a)),
                               'old': a[n:n + 48].hex(), 'new': b[n:n + 48].hex(), 'tail': True})
            return {'ranges': ranges, 'count': len(ranges)}

    def search(self, mode, pattern, limit=2000):
        with self.lock:
            data = bytes(self.data)
            hits = []
            if mode == 'hex':
                sig = parse_sig(pattern)
                hits = find_sig(data, sig, limit)
            else:
                needle = pattern.encode('utf-8')
                if mode == 'utf16':
                    needle = pattern.encode('utf-16-le')
                elif mode == 'ascii':
                    needle = pattern.encode('latin1', 'replace')
                if needle:
                    pos = 0
                    while len(hits) < limit:
                        idx = data.find(needle, pos)
                        if idx < 0:
                            break
                        hits.append(idx)
                        pos = idx + 1
            return {'count': len(hits), 'hits': hits}

    def xref(self, off):
        with self.lock:
            data = bytes(self.data)
            refs = find_xrefs(data, off)
            for r in refs:
                r['funcs'] = guess_func(data, r['insn'])
                r['in_section'] = self._section_of(r['insn'])
            return {'target': off, 'va': BASE_VA + off, 'refs': refs}

    def _section_of(self, off):
        for s in self.sections:
            if s['offset'] <= off < s['offset'] + s['span']:
                return s['name']
        return None


STUDIO = Studio()
HTTPD = None


def find_demo_image():
    """在常见位置寻找一个可载入的演示镜像。"""
    import glob
    patterns = [
        os.path.join(ROOT, '..', '.uploads', '*.img'),
        os.path.join(ROOT, 'samples', '*.img'),
        os.path.join(os.getcwd(), '*.img'),
        os.path.join(ROOT, '..', '*.img'),
    ]
    for pat in patterns:
        hits = sorted(glob.glob(pat))
        if hits:
            return os.path.abspath(hits[0])
    return ''


def load_signatures():
    if not os.path.isfile(SIGFILE):
        return []
    try:
        with open(SIGFILE, encoding='utf-8') as f:
            doc = json.load(f)
    except Exception:
        return []
    return doc.get('items', []) if isinstance(doc, dict) else doc


def detect_library():
    data = bytes(STUDIO.data) if STUDIO.data is not None else b''
    out = []
    for item in load_signatures():
        sig = parse_sig(item['sig'])
        hits = find_sig(data, sig) if data else []
        out.append({
            'id': item['id'], 'name': item['name'], 'desc': item.get('desc', ''),
            'sig': item['sig'], 'rep': item['rep'], 'scope': item.get('scope', 'all'),
            'risk': item.get('risk', 'safe'),
            'category': item.get('cat') or item.get('category') or 'verify',
            'count': len(hits), 'hits': hits[:64], 'hits_total': len(hits),
        })
    return out


def apply_library(item_id):
    item = next((i for i in load_signatures() if i['id'] == item_id), None)
    if not item:
        raise ValueError('未知补丁: %s' % item_id)
    data = bytes(STUDIO.data)
    sig, rep = parse_sig(item['sig']), bytes.fromhex(item['rep'])
    if len(rep) > len(sig):
        raise ValueError('替换长度不能大于签名长度')
    hits = find_sig(data, sig)
    if not hits:
        raise ValueError('当前镜像未找到该签名')
    if item.get('scope') == 'first':
        hits = hits[:1]
    ops = [{'offset': h, 'hex': rep.hex()} for h in hits]
    changed = STUDIO.patch(ops, label='lib:' + item['id'])
    return {'applied': len(ops), 'changed': len(changed)}


# --------------------------------------------------------------------------- #
# HTTP
# --------------------------------------------------------------------------- #
class Handler(BaseHTTPRequestHandler):
    server_version = 'LKTools/1.0'

    def log_message(self, fmt, *args):
        pass

    # ---------- 基础 ----------
    def _send(self, code, body, ctype='application/json; charset=utf-8', extra=None):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode('utf-8'))

    def _err(self, msg, code=400):
        self._json({'error': str(msg)}, code)

    def _body(self):
        n = int(self.headers.get('Content-Length') or 0)
        return self.rfile.read(n) if n else b''

    def _jsonbody(self):
        raw = self._body()
        return json.loads(raw.decode('utf-8')) if raw else {}

    # ---------- GET ----------
    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        try:
            if u.path in ('/', '/index.html'):
                return self._static('index.html')
            if u.path.startswith('/static/'):
                return self._static(u.path[8:])
            if u.path == '/api/meta':
                return self._json(STUDIO.meta())
            if u.path == '/api/demo':
                return self._json({'path': find_demo_image()})
            if u.path == '/api/patchlib':
                return self._json({'items': detect_library()})
            if u.path == '/api/hex':
                return self._hex(q)
            if u.path == '/api/section':
                return self._section(q)
            if u.path == '/api/download/img':
                if STUDIO.data is None:
                    return self._err('未载入镜像')
                base = os.path.splitext(os.path.basename(STUDIO.name))[0]
                return self._send(200, bytes(STUDIO.data), 'application/octet-stream',
                                  {'Content-Disposition': 'attachment; filename="%s-patched.img"' % base})
            if u.path == '/api/download/unpack.zip':
                return self._unpack_zip()
            return self._err('not found', 404)
        except Exception as e:
            return self._err(e, 500)

    def _static(self, rel):
        path = os.path.normpath(os.path.join(STATIC, rel))
        if not path.startswith(STATIC) or not os.path.isfile(path):
            return self._err('not found', 404)
        ctype = {'html': 'text/html; charset=utf-8', 'css': 'text/css; charset=utf-8',
                 'js': 'application/javascript; charset=utf-8', 'json': 'application/json'}.get(
            path.rsplit('.', 1)[-1], 'application/octet-stream')
        with open(path, 'rb') as f:
            self._send(200, f.read(), ctype)

    def _hex(self, q):
        off = int(q.get('off', ['0'])[0], 16)
        ln = int(q.get('len', ['512'])[0], 16)
        data = bytes(STUDIO.data or b'')
        off = max(0, min(off, len(data)))
        chunk = data[off:off + ln]
        self._json({'off': off, 'bytes': chunk.hex(), 'size': len(data)})

    def _section(self, q):
        if STUDIO.data is None:
            return self._err('未载入镜像')
        i = int(q.get('i', ['0'])[0])
        kind = q.get('kind', ['payload'])[0]
        s = STUDIO.sections[i]
        if kind == 'header':
            blob = bytes(STUDIO.data[s['offset']:s['offset'] + s['header_size']])
            name = '%02d_%s.hdr' % (i, s['name'])
        else:
            blob = bytes(STUDIO.data[s['payload_off']:s['payload_off'] + s['size']])
            name = '%02d_%s.bin' % (i, s['name'])
        self._send(200, blob, 'application/octet-stream',
                   {'Content-Disposition': 'attachment; filename="%s"' % name})

    def _unpack_zip(self):
        if STUDIO.data is None:
            return self._err('未载入镜像')
        buf = io.BytesIO()
        data = bytes(STUDIO.data)
        manifest = {'format': 'mtk-lk', 'source': STUDIO.name, 'md5': md5(data),
                    'layout': STUDIO.layout, 'sections': []}
        with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
            for s in STUDIO.sections:
                base = '%02d_%s' % (s['index'], s['name'])
                if s['header_size']:
                    z.writestr(base + '.hdr', data[s['offset']:s['offset'] + s['header_size']])
                pay = data[s['payload_off']:s['payload_off'] + s['size']]
                z.writestr(base + '.bin', pay)
                manifest['sections'].append({'index': s['index'], 'name': s['name'],
                                             'offset': s['offset'], 'size': s['size'],
                                             'md5': md5(pay)})
            if STUDIO.trailer:
                z.writestr('_trailer.bin', STUDIO.trailer)
            z.writestr('manifest.json', json.dumps(manifest, ensure_ascii=False, indent=2))
        self._send(200, buf.getvalue(), 'application/zip',
                   {'Content-Disposition': 'attachment; filename="lk-unpacked.zip"'})

    # ---------- POST ----------
    def do_POST(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        try:
            if u.path == '/api/open':
                name = unquote(self.headers.get('X-Filename', 'image.img'))
                return self._json(STUDIO.load(self._body(), name))
            if u.path == '/api/openpath':
                p = self._jsonbody()['path']
                with open(p, 'rb') as f:
                    return self._json(STUDIO.load(f.read(), os.path.basename(p)))
            if u.path == '/api/reload':
                return self._json(STUDIO.reload())
            if u.path == '/api/reparse':
                b = self._jsonbody()
                if b.get('auto'):
                    return self._json(STUDIO.reparse())
                return self._json(STUDIO.reparse(b['header_size'], b['size_mode'], b['align']))
            if u.path == '/api/patch':
                b = self._jsonbody()
                return self._json({'changed': STUDIO.patch(b['ops'], b.get('label', 'manual')),
                                   'meta': STUDIO.meta()})
            if u.path == '/api/undo':
                return self._json({'undo': STUDIO.undo_last(), 'meta': STUDIO.meta()})
            if u.path == '/api/search':
                b = self._jsonbody()
                return self._json(STUDIO.search(b.get('mode', 'text'), b.get('pattern', ''),
                                                int(b.get('limit', 2000))))
            if u.path == '/api/xref':
                b = self._jsonbody()
                return self._json(STUDIO.xref(int(b['offset'])))
            if u.path == '/api/disasm':
                b = self._jsonbody()
                if STUDIO.data is None:
                    return self._err('未载入镜像')
                return self._json({'lines': disasm(bytes(STUDIO.data), int(b['offset']),
                                                   int(b.get('count', 200)), b.get('mode', 'thumb'))})
            if u.path == '/api/diff':
                return self._json(STUDIO.diff())
            if u.path == '/api/patchlib':
                return self._json({'items': detect_library()})
            if u.path == '/api/patchlib/apply':
                return self._json({'result': apply_library(self._jsonbody()['id']), 'meta': STUDIO.meta()})
            if u.path == '/api/replace-section':
                i = int(q.get('i', ['0'])[0])
                return self._json(STUDIO.replace_section(i, self._body()))
            if u.path == '/api/repack':
                return self._json(STUDIO.repack())
            if u.path == '/api/shutdown':
                self._json({'ok': True})
                if HTTPD is not None:
                    threading.Thread(target=HTTPD.shutdown, daemon=True).start()
                return
            return self._err('not found', 404)
        except Exception as e:
            return self._err(e, 400)


def main():
    global HTTPD
    import argparse
    ap = argparse.ArgumentParser(description='LKTools 解包/魔改工作台')
    ap.add_argument('--port', type=int, default=8765, help='端口，0 表示自动选择空闲端口')
    ap.add_argument('--host', default='127.0.0.1')
    ap.add_argument('--open', action='store_true', help='启动后自动打开浏览器')
    ap.add_argument('--load', help='启动时载入镜像路径')
    args = ap.parse_args()

    if args.load and os.path.isfile(args.load):
        with open(args.load, 'rb') as f:
            STUDIO.load(f.read(), os.path.basename(args.load))
        print('已载入 %s' % args.load)

    HTTPD = ThreadingHTTPServer((args.host, args.port), Handler)
    port = HTTPD.server_address[1]
    url = 'http://%s:%d/' % (args.host, port)
    print('LKTools 已启动: %s  (Ctrl+C 退出)' % url)
    print('capstone 反汇编: %s' % ('可用' if have_capstone() else '未安装 (pip install capstone)'))
    if args.open:
        import webbrowser
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()

    try:
        HTTPD.serve_forever()
    except KeyboardInterrupt:
        print('\n已退出')


if __name__ == '__main__':
    main()


# --------------------------------------------------------------------------- #
# 引导方式分析（按键组合 / 内置 Boot Mode 菜单）
# --------------------------------------------------------------------------- #
BOOT_MARKERS = [
    (b'usb+VolUp+VolDown detected', 'USB 更新模式', '同时按住 音量上 + 音量下 再接入 USB'),
    (b'VolUp+VolDown detected', 'SD 卡更新模式', '同时按住 音量上 + 音量下'),
    (b'Power+VolUp detected', 'FastBoot 模式', '电源键 + 音量上'),
    (b'powerkey-longpressed', 'Recovery 模式', '长按电源键'),
    (b'usb+VolUp+VolDown', 'USB 更新检测', '组合键检测点'),
    (b'boot-recovery', 'Recovery 引导命令', 'misc 分区写入 boot-recovery'),
    (b'mtk detect key', '按键检测接口', 'mtk 平台按键识别函数'),
    (b'MT65XX_RECOVERY_KEY', 'Recovery 键位定义', 'MT65XX 恢复键常量'),
    (b'Select Boot Mode:', '内置引导菜单', '音量键选择 / 电源键确认的三选一菜单'),
    (b'[VOLUME_UP to select.  VOLUME_DOWN is OK.]', '引导菜单操作提示', '菜单按键提示文案'),
    (b'[Recovery    Mode]', '菜单项：Recovery', '引导菜单第一项'),
    (b'[Fastboot    Mode]', '菜单项：Fastboot', '引导菜单第二项'),
    (b'[Normal      Boot]', '菜单项：Normal', '引导菜单第三项'),
    (b'Unlock bootloader?', '解锁确认菜单', '音量键选择 Yes/No，电源键确认'),
    (b'flashing unlock', 'FastBoot 解锁命令', '支持 fastboot flashing unlock / lock'),
    (b'oem unlock', 'FastBoot OEM 解锁命令', '支持 fastboot oem unlock'),
    (b'unlock_ability', '解锁许可检查', '读取 oeminfo 的解锁许可位，0 则拒绝解锁'),
    (b'Failed to get unlock permission', '解锁许可失败分支', '许可未写入时的失败提示'),
]


def analyze_boot(data):
    """扫描 LK 里与按键引导 / Boot Mode 菜单相关的能力点。"""
    items = []
    for pat, name, how in BOOT_MARKERS:
        off = data.find(pat)
        items.append({'name': name, 'how': how, 'offset': off, 'present': off >= 0,
                      'pattern': pat.decode('latin1')})
    menu = next((i for i in items if i['name'] == '内置引导菜单'), None)
    return {
        'items': items,
        'has_menu_strings': bool(menu and menu['present']),
        'has_fastboot_combo': any(i['present'] for i in items if i['name'] == 'FastBoot 模式'),
        'has_key_api': any(i['present'] for i in items if i['name'] == '按键检测接口'),
    }


# --------------------------------------------------------------------------- #
# 熔丝 / 安全位分析（eFuse、SBC、JTAG、DFD、seccfg）
# --------------------------------------------------------------------------- #
EFUSE_MARKERS = [
    (b'sbc_en = %d', 'SBC 安全启动开关', 'high', '打印 sbc_en（efuse 安全启动位）读取结果'),
    (b'sbc_en = 1', 'SBC 已启用分支', 'high', '安全启动检查开启时的分支/提示'),
    (b'sec_func_init', '安全功能初始化', 'high', 'sec_boot.c 里的安全初始化入口'),
    (b'sec_boot.c', '安全启动源码标记', 'info', 'MTK 安全启动模块路径'),
    (b'efuse blow fail', 'eFuse 熔断失败处理', 'high', '烧写熔丝（不可逆）失败时的返回点'),
    (b'get_efuse_dfd_disabled', 'DFD 熔丝读取', 'mid', 'DFD（调试/转储）禁用位读取'),
    (b'usb2jtag', 'USB2JTAG 调试通路', 'mid', 'JTAG 调试接口初始化与开关'),
    (b'seccfg', 'seccfg 分区处理', 'high', '锁状态 / 写保护相关的 seccfg 读写'),
    (b'lock_state', '锁状态读取', 'high', 'bootloader 锁状态（LOCK/UNLOCK）'),
    (b'SEC_POLICY', 'SEC 策略表', 'mid', '分区读写安全策略，含默认策略'),
    (b'AND_SECCTRL_v', 'Preloader 安全控制表', 'high', 'AND_SECCTRL_v 四个安全标志（可数据级清零）'),
    (b'AND_SECRO_v', 'Preloader SECRO 哈希', 'mid', 'SECRO 校验哈希，改动可能导致校验失败'),
]


def analyze_efuse(data):
    items = []
    for pat, name, level, note in EFUSE_MARKERS:
        off = data.find(pat)
        items.append({'name': name, 'note': note, 'level': level,
                      'offset': off, 'present': off >= 0,
                      'pattern': pat.decode('latin1')})
    return {
        'items': items,
        'has_sbc': any(i['present'] for i in items if i['name'] == 'SBC 安全启动开关'),
        'has_efuse_blow': any(i['present'] for i in items if i['name'] == 'eFuse 熔断失败处理'),
        'has_secctrl': any(i['present'] for i in items if i['name'] == 'Preloader 安全控制表'),
    }


# --------------------------------------------------------------------------- #
# OEM 解锁能力分析
# --------------------------------------------------------------------------- #
OEM_MARKERS = [
    (b'fastboot oem unlock', 'fastboot oem unlock', 'high', 'LK 自带 OEM 解锁命令'),
    (b'fastboot flashing unlock', 'fastboot flashing unlock', 'high', '官方标准解锁命令'),
    (b'fastboot oem lock', 'fastboot oem lock', 'info', '重新上锁命令'),
    (b'unlock_ability', 'unlock_ability 许可检查', 'high',
     '解锁许可位，实际值存在 oeminfo 分区，不在 lk.img 里'),
    (b'Unlock bootloader', '解锁确认菜单', 'mid', '音量键选择 + 电源键确认的解锁菜单'),
    (b'Device is unlocked', '已解锁状态提示', 'info', '解锁状态字符串（fastboot 回显）'),
    (b'orange state', 'Orange State 警告', 'mid', '解锁后开机的橙色警告屏（属正常现象）'),
    (b'seccfg', 'seccfg 分区处理', 'high', '锁状态存储分区，解锁后由它记录状态'),
    (b'lock_state', 'lock_state 读取', 'high', 'bootloader 锁状态读取入口'),
]


def analyze_oem_unlock(data):
    """检查 LK 里与 OEM / fastboot 解锁相关的能力点。"""
    items = []
    for pat, name, level, note in OEM_MARKERS:
        off = data.find(pat)
        items.append({'name': name, 'note': note, 'level': level,
                      'pattern': pat.decode('latin1'), 'offset': off,
                      'present': off >= 0})
    has = {it['pattern']: it['present'] for it in items}
    return {
        'items': items,
        'has_oem_unlock': has.get('fastboot oem unlock', False),
        'has_flashing_unlock': has.get('fastboot flashing unlock', False),
        'has_unlock_ability': has.get('unlock_ability', False),
        'has_menu': has.get('Unlock bootloader', False),
        'has_seccfg': has.get('seccfg', False),
    }


def preloader_flash_check(data, orig=None):
    """preloader 刷写前自检：结构完整性 + 改动量 + 已知限制。"""
    out = []
    kind = 'MMM' if data[:4] == b'MMM\x01' else (
        'UFS_BOOT' if data[:8] == b'UFS_BOOT' else
        ('EMMC_BOOT' if data[:9] == b'EMMC_BOOT' else ''))
    ok = bool(kind)
    out.append(('ok' if ok else 'err', '容器：%s' % (kind or '异常（不是标准 preloader）')))
    if data[:4] == b'MMM\x01':
        hdr = struct.unpack_from('<I', data, 4)[0]
        out.append(('ok' if 0x20 <= hdr <= 0x1000 else 'warn',
                    '头长度：0x%X %s' % (hdr, '' if 0x20 <= hdr <= 0x1000 else '（异常）')))
    elif ok:
        brlyt = data.find(b'BRLYT')
        gfh = struct.unpack_from('<I', data, brlyt + 0x0c)[0] \
            if brlyt >= 0 and brlyt + 0x10 <= len(data) else 0
        out.append(('ok' if brlyt >= 0 and gfh else 'warn',
                    'BRLYT / GFH：%s' % ('GFH 偏移 0x%X' % gfh if gfh else '未找到')))
    for magic, name in ((b'AND_ROMINFO_v', 'ROM_INFO'), (b'AND_SECCTRL_v', 'SECCTRL'),
                        (b'AND_SECRO_v', 'SECRO')):
        off = data.find(magic)
        out.append(('ok' if off >= 0 else 'info',
                    '%s 结构：%s' % (name, ('0x%X' % off) if off >= 0 else '未找到')))
    tail = data.find(b'MTK_BLOADER_INFO')
    out.append(('ok' if tail >= 0 else 'warn',
                'BLOADER_INFO 尾部：%s' % (('0x%X' % tail) if tail >= 0 else '缺失（可能被截断）')))
    if orig is not None:
        n = min(len(orig), len(data))
        changed = sum(1 for i in range(n) if orig[i] != data[i]) + abs(len(orig) - len(data))
        out.append(('warn' if changed else 'ok', '与载入时相比：改动 %d 字节' % changed))
    sbc = data.find(b'sbc_en = 1')
    out.append(('warn' if sbc >= 0 else 'info',
                '安全启动分支：%s' % ('存在（sbc_en = 1）' if sbc >= 0 else '未找到')))
    out.append(('info', '注意：改动后的 preloader 没有厂商签名，SBC 打开的机器会在 BROM 阶段拒签；'
                        'AND_SECCTRL 清零只是数据位，不能绕过 BROM 验签。'))
    out.append(('info', '可行刷写路径：① mtkclient 走 BROM 漏洞（可写任意镜像）'
                        '② SP Flash Tool 需配套 auth 文件 ③ 解锁后用 fastboot 刷 preloader 分区。'))
    return out
