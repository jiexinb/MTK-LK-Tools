#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
构建单文件 Windows EXE：LKTools.exe

组成：
  LKTools.exe = 自解压启动器（launcher.c + inflate.c 编译）
              + payload.zip（Python 3.11 embeddable + capstone + 程序本体，ZIP_DEFLATED）
              + 24 字节尾部（"LKTOOLS1" + 偏移 + 长度）

体积/启动优化：
  * payload 用 deflate 压缩，EXE 只有 store 版的 1/3；启动器内置极简 inflate 解压；
  * 运行时裁掉 python.cat / python.exe / _socket / _bz2 / _lzma 等无用组件；
  * python311.zip 裁掉 asyncio、email、http、unittest、lib2to3 等全部用不到的包；
  * 解压到 %LOCALAPPDATA%\\LKTools\\v<size>，命中缓存时零解压直接启动。

依赖：mingw-w64（x86_64-w64-mingw32-gcc / windres）
用法：python3 build/build_exe.py [--no-download] [--no-package]
"""

import argparse
import hashlib
import os
import shutil
import struct
import sys
import urllib.request
import zipfile
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD = os.path.join(ROOT, 'build')
DEPS = os.path.join(BUILD, 'deps')
PAYLOAD = os.path.join(BUILD, 'payload')
DIST = os.path.join(ROOT, 'dist')

PY_ZIP = os.path.join(DEPS, 'python-3.11.9-embed-amd64.zip')
PY_URLS = [
    'https://mirrors.huaweicloud.com/python/3.11.9/python-3.11.9-embed-amd64.zip',
    'https://www.python.org/ftp/python/3.11.9/python-3.11.9-embed-amd64.zip',
]
CAPSTONE = 'capstone'

# embeddable 版 Python 不含 tkinter；这里从 python-build-standalone 的
# Windows 构建中提取 tkinter 组件（_tkinter.pyd / tcl86t.dll / tk86t.dll / Lib\\tkinter / tcl）
PBS_TGZ = os.path.join(DEPS, 'pbs-win.tar.gz')
PBS_URL = ('https://github.com/astral-sh/python-build-standalone/releases/download/'
           '20240814/cpython-3.11.9+20240814-x86_64-pc-windows-msvc-shared-install_only.tar.gz')
TCLKIT = os.path.join(DEPS, 'tclkit')
TCLKIT_ITEMS = ['python/DLLs/_tkinter.pyd', 'python/DLLs/tcl86t.dll', 'python/DLLs/tk86t.dll',
                'python/Lib/tkinter', 'python/tcl']

GCC = 'x86_64-w64-mingw32-gcc'
WINDRES = 'x86_64-w64-mingw32-windres'

CCC = None


def cc():
    global CCC
    if CCC is None:
        CCC = os.environ.get('MINGW_GCC') or GCC
    return CCC


def sh(cmd):
    print('  $ ' + ' '.join(cmd))
    if os.system(' '.join('"%s"' % c if ' ' in c else c for c in cmd)) != 0:
        raise SystemExit('命令失败: ' + ' '.join(cmd))


def download(url, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp = dst + '.part'
    print('下载 %s' % url)
    with urllib.request.urlopen(url, timeout=120) as r, open(tmp, 'wb') as f:
        total = int(r.headers.get('Content-Length') or 0)
        done = 0
        while True:
            chunk = r.read(262144)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if total:
                sys.stdout.write('\r  %d%% (%.1f/%.1f MB)' % (done * 100 // total, done / 1048576, total / 1048576))
                sys.stdout.flush()
    print()
    os.replace(tmp, dst)


def ensure_tkinter():
    """准备 tkinter 组件目录（只做一次，结果缓存到 build/deps/tclkit）。"""
    marker = os.path.join(TCLKIT, '_tkinter.pyd')
    if os.path.isfile(marker):
        return TCLKIT
    if not os.path.isfile(PBS_TGZ):
        download(PBS_URL, PBS_TGZ)
    os.makedirs(TCLKIT, exist_ok=True)
    import tarfile
    with tarfile.open(PBS_TGZ, 'r:gz') as tf:
        members = [m for m in tf.getmembers()
                   if any(m.name == it or m.name.startswith(it + '/') for it in TCLKIT_ITEMS)]
        tf.extractall(TCLKIT, members=members)
    # 去掉 tcl 自带示例 / 文档 / 编译期文件，减小体积
    for junk in ('tcl/tcl8.6/demos', 'tcl/tk8.6/demos', 'tcl/tk8.6/images',
                 'tcl/tcl8.6/msgs', 'tcl/tk8.6/msgs', 'tcl/tix8.4.3', 'tcl/nmake',
                 'tcl/tcl86t.lib', 'tcl/tclstub86.lib', 'tcl/tk86t.lib',
                 'tcl/tclConfig.sh', 'tcl/tclooConfig.sh'):
        d = os.path.join(TCLKIT, junk)
        if os.path.isdir(d):
            shutil.rmtree(d, ignore_errors=True)
        elif os.path.isfile(d):
            os.remove(d)
    return TCLKIT


def find_capstone_wheel():
    for name in os.listdir(DEPS):
        if name.startswith('capstone') and name.endswith('.whl'):
            return os.path.join(DEPS, name)
    return None


def glyph_l(px, py, s):
    rows = ['10000', '10000', '10000', '10000', '10000', '10000', '11111']
    if not (0 <= py < 7 and 0 <= px < 5):
        return False
    return rows[py][px] == '1'


def glyph_k(px, py, s):
    rows = ['10001', '10010', '10100', '11000', '10100', '10010', '10001']
    if not (0 <= py < 7 and 0 <= px < 5):
        return False
    return rows[py][px] == '1'


def make_icon(path, size=256):
    """生成渐变圆角 + 像素字 LK 的图标，纯标准库。"""
    c1, c2 = (124, 92, 255), (34, 211, 238)
    scale = 22
    tw = 5 * scale * 2 + 2 * scale
    th = 7 * scale
    ox = (size - tw) // 2
    oy = (size - th) // 2
    radius = int(size * 0.22)
    raw = bytearray()
    for y in range(size):
        raw.append(0)
        for x in range(size):
            # 圆角
            inside = True
            if (x < radius or x > size - radius - 1) and (y < radius or y > size - radius - 1):
                cx = radius if x < radius else size - radius - 1
                cy = radius if y < radius else size - radius - 1
                if (x - cx) ** 2 + (y - cy) ** 2 > radius ** 2:
                    inside = False
            if not inside:
                raw += b'\x00\x00\x00\x00'
                continue
            t = (x + y) / (2.0 * size)
            r = int(c1[0] + (c2[0] - c1[0]) * t)
            g = int(c1[1] + (c2[1] - c1[1]) * t)
            b = int(c1[2] + (c2[2] - c1[2]) * t)
            # 文字
            lx = (x - ox) // scale
            ly = (y - oy) // scale
            if 0 <= ly < 7:
                if 0 <= lx < 5 and glyph_l(lx, ly, scale):
                    r = g = b = 255
                elif 7 <= lx < 12 and glyph_k(lx - 7, ly, scale):
                    r = g = b = 255
            raw += bytes((r, g, b, 255))

    def chunk(tag, data):
        return (struct.pack('>I', len(data)) + tag + data
                + struct.pack('>I', zlib.crc32(tag + data) & 0xFFFFFFFF))

    png = (b'\x89PNG\r\n\x1a\n'
           + chunk(b'IHDR', struct.pack('>IIBBBBB', size, size, 8, 6, 0, 0, 0))
           + chunk(b'IDAT', zlib.compress(bytes(raw), 9))
           + chunk(b'IEND', b''))
    ico = (struct.pack('<HHH', 0, 1, 1)
           + struct.pack('<BBBBHHII', 0, 0, 0, 0, 1, 32, len(png), 22)
           + png)
    with open(path, 'wb') as f:
        f.write(ico)


def write_rc(path, ico):
    with open(path, 'w', encoding='utf-8') as f:
        f.write('''#include <windows.h>
IDI_ICON1 ICON "%s"
VS_VERSION_INFO VERSIONINFO
 FILEVERSION 1,0,0,0
 PRODUCTVERSION 1,0,0,0
 FILEFLAGSMASK 0x3fL
 FILEFLAGS 0x0L
 FILEOS 0x40004L
 FILETYPE 0x1L
 FILESUBTYPE 0x0L
BEGIN
    BLOCK "StringFileInfo"
    BEGIN
        BLOCK "080404b0"
        BEGIN
            VALUE "CompanyName", "LKTools"
            VALUE "FileDescription", "LKTools - MTK LK Bootloader Image Toolkit"
            VALUE "FileVersion", "1.0.0"
            VALUE "InternalName", "LKTools"
            VALUE "OriginalFilename", "LKTools.exe"
            VALUE "ProductName", "LKTools"
            VALUE "ProductVersion", "1.0.0"
        END
    END
    BLOCK "VarFileInfo"
    BEGIN
        VALUE "Translation", 0x804, 1200
    END
END
''' % ico)


PRUNE_FILES = (
    'sqlite3.dll', '_sqlite3.pyd', 'libssl-3.dll', '_ssl.pyd', '_msi.pyd',
    'winsound.pyd', '_decimal.pyd', 'pyexpat.pyd', '_elementtree.pyd',
    '_multiprocessing.pyd', '_asyncio.pyd', '_zoneinfo.pyd',
    # 原生 GUI 用不到，删掉可再省约 1.1 MB
    'python.cat', 'python.exe', '_socket.pyd', '_overlapped.pyd',
    '_bz2.pyd', '_lzma.pyd', '_uuid.pyd',
)
PRUNE_DIRS = (
    'tcl/tix8.4.3', 'tcl/tcl8', 'tcl/tcl8.6/demos', 'tcl/tk8.6/demos',
    'tcl/nmake', 'tcl/dde1.4', 'tcl/reg1.3', 'Lib/tkinter/test',
)

# python311.zip 里用不到的包（纯 Python 标准库，删掉不影响本程序）
STDLIB_DROP_DIRS = (
    'asyncio', 'concurrent', 'distutils', 'email', 'html', 'http', 'idlelib',
    'lib2to3', 'msilib', 'multiprocessing', 'pydoc_data', 'sqlite3', 'test',
    'turtledemo', 'unittest', 'wsgiref', 'xml', 'xmlrpc',
    'venv', 'ensurepip', 'dbm',
)
STDLIB_DROP_FILES = (
    'pydoc.pyc', 'doctest.pyc', 'pdb.pyc', 'mailbox.pyc', 'cgi.pyc',
    'cgitb.pyc', 'smtplib.pyc', 'imaplib.pyc', 'poplib.pyc', 'nntplib.pyc',
    'telnetlib.pyc', 'ftplib.pyc', 'tarfile.pyc', 'aifc.pyc', 'sunau.pyc',
    'wave.pyc', 'chunk.pyc', 'sndhdr.pyc', 'uu.pyc', 'xdrlib.pyc',
    'antigravity.pyc', 'this.pyc', 'turtle.pyc', 'webbrowser.pyc',
)


def prune_stdlib_zip(path):
    """重写 python311.zip，去掉完全不用的标准库包，减小体积。"""
    import tempfile
    src = zipfile.ZipFile(path)
    keep = []
    dropped = 0
    for info in src.infolist():
        name = info.filename
        top = name.split('/')[0]
        if top.endswith('.pyc'):
            top = top[:-4]
        if name.count('/') == 0 and name in STDLIB_DROP_FILES:
            dropped += info.compress_size
            continue
        if info.is_dir() and name.rstrip('/') in STDLIB_DROP_DIRS:
            dropped += info.compress_size
            continue
        if name.count('/') and top in STDLIB_DROP_DIRS:
            dropped += info.compress_size
            continue
        keep.append(info)

    tmp = path + '.new'
    with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as dst:
        for info in keep:
            info.compress_type = zipfile.ZIP_DEFLATED
            dst.writestr(info, src.read(info.filename))
    src.close()
    os.replace(tmp, path)
    print('  python311.zip 裁剪 %.1f MB（余 %.1f MB）'
          % (dropped / 1048576, os.path.getsize(path) / 1048576))


def prune_payload(pydir):
    """删掉运行时用不到的组件，减小体积、加快自解压。"""
    saved = 0
    for name in PRUNE_FILES:
        p = os.path.join(pydir, name)
        if os.path.isfile(p):
            saved += os.path.getsize(p)
            os.remove(p)
    for rel in PRUNE_DIRS:
        p = os.path.join(pydir, rel.replace('/', os.sep))
        if os.path.isdir(p):
            for base, _d, files in os.walk(p):
                saved += sum(os.path.getsize(os.path.join(base, f)) for f in files)
            shutil.rmtree(p)
    for base, dirs, files in os.walk(pydir):
        for d in list(dirs):
            if d == '__pycache__':
                p = os.path.join(base, d)
                for b2, _d2, fs in os.walk(p):
                    saved += sum(os.path.getsize(os.path.join(b2, f)) for f in fs)
                shutil.rmtree(p)
                dirs.remove(d)
        for f in files:
            if f.endswith(('.pdb', '.lib', '.chm', '.exp')):
                p = os.path.join(base, f)
                saved += os.path.getsize(p)
                os.remove(p)
    print('  已精简 %.1f MB 运行时组件' % (saved / 1048576))


def build_payload():
    if os.path.isdir(PAYLOAD):
        shutil.rmtree(PAYLOAD)
    pydir = os.path.join(PAYLOAD, 'python')
    appdir = os.path.join(PAYLOAD, 'app')
    os.makedirs(pydir)
    os.makedirs(appdir)

    with zipfile.ZipFile(PY_ZIP) as z:
        z.extractall(pydir)

    # 让 embeddable 找到 Lib / site-packages
    pth = os.path.join(pydir, 'python311._pth')
    lines = open(pth, encoding='utf-8').read().splitlines()
    for extra in ('Lib', 'Lib\\site-packages'):
        if extra not in lines:
            lines.append(extra)
    open(pth, 'w', encoding='utf-8', newline='\n').write('\n'.join(lines) + '\n')

    # tkinter（原生 GUI 所需）
    tk = ensure_tkinter()
    for dll in ('_tkinter.pyd', 'tcl86t.dll', 'tk86t.dll'):
        shutil.copy2(os.path.join(tk, 'python', 'DLLs', dll), pydir)
    os.makedirs(os.path.join(pydir, 'Lib'), exist_ok=True)
    shutil.copytree(os.path.join(tk, 'python', 'Lib', 'tkinter'),
                    os.path.join(pydir, 'Lib', 'tkinter'))
    shutil.copytree(os.path.join(tk, 'python', 'tcl'), os.path.join(pydir, 'tcl'))
    print('  tkinter 已打包')

    prune_payload(pydir)
    prune_stdlib_zip(os.path.join(pydir, 'python311.zip'))

    wheel = find_capstone_wheel()
    if wheel:
        sp = os.path.join(pydir, 'Lib', 'site-packages')
        os.makedirs(sp, exist_ok=True)
        with zipfile.ZipFile(wheel) as z:
            for name in z.namelist():
                if name.startswith('capstone/') or '.dist-info/' in name:
                    z.extract(name, sp)
        print('  capstone 已打包')
    else:
        print('  ! 未找到 capstone wheel，EXE 将不含反汇编功能')

    for item in ('server.py', 'lktools_app.py', 'signatures.json'):
        shutil.copy2(os.path.join(ROOT, item), os.path.join(appdir, item))
    shutil.copytree(os.path.join(ROOT, 'static'), os.path.join(appdir, 'static'))

    out = os.path.join(BUILD, 'payload.zip')
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for base, _dirs, files in os.walk(PAYLOAD):
            for fn in sorted(files):
                full = os.path.join(base, fn)
                arc = os.path.relpath(full, PAYLOAD).replace(os.sep, '/')
                z.write(full, arc, compresslevel=9)
    print('  payload.zip %.1f MB' % (os.path.getsize(out) / 1048576))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--no-download', action='store_true')
    ap.add_argument('--no-package', action='store_true')
    args = ap.parse_args()

    os.makedirs(DEPS, exist_ok=True)
    os.makedirs(DIST, exist_ok=True)

    if not os.path.isfile(PY_ZIP):
        if args.no_download:
            raise SystemExit('缺少 %s' % PY_ZIP)
        last = None
        for url in PY_URLS:
            try:
                download(url, PY_ZIP)
                break
            except Exception as e:
                last = e
                print('  下载失败：%s' % e)
        if not os.path.isfile(PY_ZIP):
            raise SystemExit('无法下载 Python 运行时：%s' % last)
    print('Python 运行时: %.1f MB' % (os.path.getsize(PY_ZIP) / 1048576))

    if not find_capstone_wheel():
        if not args.no_download:
            sh([sys.executable, '-m', 'pip', 'download', CAPSTONE, '--only-binary=:all:',
                '--platform', 'win_amd64', '--python-version', '3.11', '--no-deps',
                '-d', DEPS, '-q'])

    print('[1/4] 组装 payload')
    payload_zip = build_payload()

    print('[2/4] 生成图标与资源')
    ico = os.path.join(BUILD, 'lk.ico')
    make_icon(ico)
    rc = os.path.join(BUILD, 'app.rc')
    write_rc(rc, ico.replace(os.sep, '/'))
    res = os.path.join(BUILD, 'app.res')
    sh([WINDRES, '-O', 'coff', rc, '-o', res])

    print('[3/4] 编译启动器')
    exe = os.path.join(DIST, 'LKTools.exe')
    sh([cc(), '-O2', '-s', '-mwindows',
        os.path.join(BUILD, 'launcher.c'), os.path.join(BUILD, 'inflate.c'),
        res, '-o', exe,
        '-luser32', '-lkernel32', '-lshell32', '-lole32'])

    print('[4/4] 追加 payload 与尾部')
    zip_size = os.path.getsize(payload_zip)
    exe_size = os.path.getsize(exe)
    with open(payload_zip, 'rb') as f:
        blob = f.read()
    with open(exe, 'ab') as f:
        f.write(blob)
        f.write(b'LKTOOLS1' + struct.pack('<QQ', exe_size, zip_size))

    with open(exe, 'rb') as f:
        digest = hashlib.sha256(f.read()).hexdigest()
    print('\n完成: %s' % exe)
    print('大小: %.1f MB' % (os.path.getsize(exe) / 1048576))
    print('SHA256: %s' % digest)

    if not args.no_package:
        print('[附加] 生成发布包')
        make_packages(exe, digest)


def make_packages(exe, digest):
    """生成 win64 发布包与源码包（文件名与 GitHub Release 一致）。"""
    ver = '1.0.0'
    readme = os.path.join(DIST, '使用说明.txt')
    win = os.path.join(DIST, 'LKTools-%s-win64.zip' % ver)
    with zipfile.ZipFile(win, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        z.write(exe, 'LKTools.exe')
        if os.path.isfile(readme):
            z.write(readme, '使用说明.txt')
        z.write(os.path.join(ROOT, 'signatures.json'), 'signatures.json')
    src = os.path.join(DIST, 'LKTools-%s-source.zip' % ver)
    with zipfile.ZipFile(src, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for item in ('server.py', 'lktools_app.py', 'signatures.json'):
            z.write(os.path.join(ROOT, item), 'LKTools/' + item)
        for base, dirs, files in os.walk(os.path.join(ROOT, 'static')):
            dirs[:] = [d for d in dirs if d != '__pycache__']
            for fn in sorted(files):
                full = os.path.join(base, fn)
                z.write(full, 'LKTools/' + os.path.relpath(full, ROOT).replace(os.sep, '/'))
        for item in ('launcher.c', 'inflate.c', 'inflate.h', 'build_exe.py', 'test_inflate.c'):
            z.write(os.path.join(BUILD, item), 'LKTools/build/' + item)
        for item in ('README.md', 'CHANGELOG.md', 'LICENSE'):
            p = os.path.join(ROOT, item)
            if os.path.isfile(p):
                z.write(p, 'LKTools/' + item)
        if os.path.isfile(readme):
            z.write(readme, 'LKTools/使用说明.txt')
    print('  %s  %.1f MB' % (os.path.basename(win), os.path.getsize(win) / 1048576))
    print('  %s  %.1f MB' % (os.path.basename(src), os.path.getsize(src) / 1048576))



if __name__ == '__main__':
    main()
