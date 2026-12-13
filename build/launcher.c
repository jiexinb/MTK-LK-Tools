/*
 * LKTools 自解压启动器（Windows）
 *
 * 结构：[本 EXE][payload.zip][24 字节尾部]
 *   尾部 = "LKTOOLS1" + uint64 payload_offset + uint64 payload_size
 *
 * 首次运行：把内嵌的 Python 运行时 + 程序解压到
 *   %LOCALAPPDATA%\LKTools\v<payload_size>\
 * 之后直接复用，再启动 pythonw.exe app\lktools_app.py --home <exe 目录>
 *
 * payload.zip 允许 store(0) 与 deflate(8) 两种压缩方式，deflate 由内置的
 * 极简 raw DEFLATE 解压器（inflate.c）完成，这样 EXE 可以压缩到原来的 1/3。
 */

#define WIN32_LEAN_AND_MEAN
#define UNICODE
#define _UNICODE
#include <windows.h>
#include <shellapi.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>

#include "inflate.h"

#define FOOTER_MAGIC "LKTOOLS1"
#define FOOTER_LEN 24

#define APP_NAME L"LKTools"
#define APP_SCRIPT L"lktools_app.py"

static wchar_t g_log[32768];
static const wchar_t *g_title = APP_NAME;

static uint16_t rd16(const unsigned char *p) {
    return (uint16_t)(p[0] | (p[1] << 8));
}
static uint32_t rd32(const unsigned char *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}
static uint64_t rd64(const unsigned char *p) {
    uint64_t v = 0;
    int i;
    for (i = 7; i >= 0; i--) v = (v << 8) | p[i];
    return v;
}

static void logf_(const wchar_t *fmt, ...) {
    wchar_t buf[2048];
    va_list ap;
    FILE *f;
    va_start(ap, fmt);
    _vsnwprintf(buf, 2047, fmt, ap);
    va_end(ap);
    buf[2047] = 0;
    if (g_log[0]) {
        f = _wfopen(g_log, L"a, ccs=UTF-8");
        if (f) {
            fwprintf(f, L"%ls\n", buf);
            fclose(f);
        }
    }
}

static void fail(const wchar_t *msg) {
    logf_(L"[ERROR] %ls", msg);
    MessageBoxW(NULL, msg, g_title, MB_ICONERROR | MB_OK);
}

/* 逐级创建目录 */
static void ensure_dir(const wchar_t *path) {
    wchar_t tmp[32768];
    size_t i, n = wcslen(path);
    if (n >= 32768) return;
    wcscpy(tmp, path);
    for (i = 3; i < n; i++) {
        if (tmp[i] == L'\\') {
            tmp[i] = 0;
            CreateDirectoryW(tmp, NULL);
            tmp[i] = L'\\';
        }
    }
    CreateDirectoryW(tmp, NULL);
}

/* 递归删除目录（文件被占用时忽略失败，交给系统回收） */
static void remove_tree(const wchar_t *path) {
    wchar_t pat[32768];
    WIN32_FIND_DATAW fd;
    HANDLE h;
    _snwprintf(pat, 32767, L"%ls\\*", path);
    pat[32767] = 0;
    h = FindFirstFileW(pat, &fd);
    if (h != INVALID_HANDLE_VALUE) {
        do {
            wchar_t sub[32768];
            if (!wcscmp(fd.cFileName, L".") || !wcscmp(fd.cFileName, L".."))
                continue;
            _snwprintf(sub, 32767, L"%ls\\%ls", path, fd.cFileName);
            sub[32767] = 0;
            if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
                remove_tree(sub);
            } else {
                SetFileAttributesW(sub, FILE_ATTRIBUTE_NORMAL);
                DeleteFileW(sub);
            }
        } while (FindNextFileW(h, &fd));
        FindClose(h);
    }
    RemoveDirectoryW(path);
}

/* 清理旧版本解压目录：<LOCALAPPDATA>\LKTools\v*（保留当前版本） */
static void purge_old_cache(const wchar_t *base, const wchar_t *keep) {
    wchar_t pat[32768];
    WIN32_FIND_DATAW fd;
    HANDLE h;
    _snwprintf(pat, 32767, L"%ls\\v*", base);
    pat[32767] = 0;
    h = FindFirstFileW(pat, &fd);
    if (h == INVALID_HANDLE_VALUE)
        return;
    do {
        wchar_t sub[32768];
        if (!(fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY))
            continue;
        if (!wcscmp(fd.cFileName, keep))
            continue;
        _snwprintf(sub, 32767, L"%ls\\%ls", base, fd.cFileName);
        sub[32767] = 0;
        remove_tree(sub);
    } while (FindNextFileW(h, &fd));
    FindClose(h);
}

/* 解压 zip（store / deflate）；payload 由 build_exe.py 生成 */
static int extract_zip(const unsigned char *z, size_t n, const wchar_t *dest) {
    size_t i;
    size_t eocd = 0;
    size_t cd_off, cd_end, p, count, k;
    int found = 0;
    unsigned char *buf = NULL;          /* deflate 输出缓冲，跨文件复用 */
    size_t bufcap = 0;

    if (n < 22) return -1;
    for (i = n - 22; ; i--) {
        if (rd32(z + i) == 0x06054b50) {
            eocd = i;
            found = 1;
            break;
        }
        if (i == 0) break;
    }
    if (!found) return -1;

    count = rd16(z + eocd + 10);
    cd_off = rd32(z + eocd + 16);
    if (cd_off >= n) return -1;
    cd_end = n;

    p = cd_off;
    for (k = 0; k < count; k++) {
        uint16_t method, name_len, extra_len, comment_len;
        uint32_t csize, usize, local_off;
        char name_a[1024];
        wchar_t name_w[1024], full[32768];
        size_t j, len, outlen;
        const unsigned char *local, *src;
        HANDLE h;
        DWORD wrote;

        if (p + 46 > cd_end || rd32(z + p) != 0x02014b50) { free(buf); return -2; }
        method = rd16(z + p + 10);
        csize = rd32(z + p + 20);
        usize = rd32(z + p + 24);
        name_len = rd16(z + p + 28);
        extra_len = rd16(z + p + 30);
        comment_len = rd16(z + p + 32);
        local_off = rd32(z + p + 42);
        if (name_len >= sizeof(name_a) || p + 46 + name_len > cd_end) { free(buf); return -2; }

        memcpy(name_a, z + p + 46, name_len);
        name_a[name_len] = 0;
        MultiByteToWideChar(CP_UTF8, 0, name_a, -1, name_w, 1024);
        for (j = 0; name_w[j]; j++) if (name_w[j] == L'/') name_w[j] = L'\\';

        _snwprintf(full, 32767, L"%ls\\%ls", dest, name_w);
        full[32767] = 0;

        len = wcslen(name_w);
        if (len && name_w[len - 1] == L'\\') {
            ensure_dir(full);
        } else {
            if (local_off + 30 > n || rd32(z + local_off) != 0x04034b50) { free(buf); return -3; }
            src = z + local_off + 30 + rd16(z + local_off + 26) + rd16(z + local_off + 28);
            if ((size_t)(src - z) + csize > n) { free(buf); return -3; }

            if (method == 0) {
                outlen = csize;
            } else if (method == 8) {
                if (usize == 0xFFFFFFFFu) { free(buf); return -4; }   /* 不支持 zip64 */
                if (!buf || usize > bufcap) {
                    free(buf);
                    buf = (unsigned char *)malloc(usize ? usize : 1);
                    bufcap = usize;
                }
                if (!buf) return -5;
                if (inf_deflate(src, csize, buf, usize, &outlen) != 0) { free(buf); return -6; }
                src = buf;
            } else {
                free(buf);
                return -4;                                            /* 未知压缩方式 */
            }

            /* 创建父目录 */
            {
                wchar_t parent[32768];
                wchar_t *slash;
                wcscpy(parent, full);
                slash = wcsrchr(parent, L'\\');
                if (slash) {
                    *slash = 0;
                    ensure_dir(parent);
                }
            }

            h = CreateFileW(full, GENERIC_WRITE, 0, NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
            if (h == INVALID_HANDLE_VALUE) { free(buf); return -7; }
            if (!WriteFile(h, src, (DWORD)outlen, &wrote, NULL) || wrote != (DWORD)outlen) {
                CloseHandle(h);
                free(buf);
                return -7;
            }
            CloseHandle(h);
        }
        p += 46 + name_len + extra_len + comment_len;
    }
    free(buf);
    return 0;
}

int WINAPI WinMain(HINSTANCE hInst, HINSTANCE hPrev, LPSTR lpCmdLine, int nShow) {
    wchar_t exe[32768], dir[32768], marker[32768], cmd[32768], workdir[32768];
    wchar_t tmpdir[32768];
    wchar_t cachedir[32768];
    unsigned char footer[FOOTER_LEN];
    uint64_t off64, size64;
    DWORD got;
    HANDLE hFile;
    LARGE_INTEGER fsize, pos;
    unsigned char *payload = NULL;
    int rc;

    (void)hInst; (void)hPrev; (void)nShow;

    /* 日志：%TEMP%\lktools-launch.log */
    if (GetTempPathW(32768, tmpdir)) {
        _snwprintf(g_log, 32767, L"%ls%ls", tmpdir, L"lktools-launch.log");
        g_log[32767] = 0;
    }
    logf_(L"=== LKTools launcher start ===");

    if (!GetModuleFileNameW(NULL, exe, 32768)) {
        fail(L"无法获取自身路径。");
        return 1;
    }

    hFile = CreateFileW(exe, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, 0, NULL);
    if (hFile == INVALID_HANDLE_VALUE) {
        fail(L"无法打开自身文件。");
        return 1;
    }
    if (!GetFileSizeEx(hFile, &fsize) || fsize.QuadPart < FOOTER_LEN) {
        CloseHandle(hFile);
        fail(L"文件不完整（缺少自解压数据）。");
        return 1;
    }
    pos.QuadPart = fsize.QuadPart - FOOTER_LEN;
    if (!SetFilePointerEx(hFile, pos, NULL, FILE_BEGIN) ||
        !ReadFile(hFile, footer, FOOTER_LEN, &got, NULL) || got != FOOTER_LEN) {
        CloseHandle(hFile);
        fail(L"读取自解压尾部失败。");
        return 1;
    }
    if (memcmp(footer, FOOTER_MAGIC, 8) != 0) {
        CloseHandle(hFile);
        fail(L"自解压尾部标记无效，文件可能被截断。");
        return 1;
    }
    off64 = rd64(footer + 8);
    size64 = rd64(footer + 16);
    if (off64 == 0 || size64 == 0 || off64 + size64 + FOOTER_LEN > (uint64_t)fsize.QuadPart) {
        CloseHandle(hFile);
        fail(L"自解压数据范围无效。");
        return 1;
    }

    payload = (unsigned char *)malloc((size_t)size64);
    if (!payload) {
        CloseHandle(hFile);
        fail(L"内存不足。");
        return 1;
    }
    pos.QuadPart = (LONGLONG)off64;
    if (!SetFilePointerEx(hFile, pos, NULL, FILE_BEGIN) ||
        !ReadFile(hFile, payload, (DWORD)size64, &got, NULL) || got != (DWORD)size64) {
        CloseHandle(hFile);
        free(payload);
        fail(L"读取自解压数据失败。");
        return 1;
    }
    CloseHandle(hFile);

    /* 解压目录：%LOCALAPPDATA%\LKTools\v<size> */
    if (!GetEnvironmentVariableW(L"LOCALAPPDATA", dir, 32768)) {
        GetTempPathW(32768, dir);
    }
    _snwprintf(cachedir, 32767, L"%ls\\LKTools\\v%I64x", dir, (unsigned __int64)size64);
    cachedir[32767] = 0;
    {
        /* 清掉旧版本残留的解压目录，避免每次更新多占 ~25 MB */
        wchar_t base[32768];
        const wchar_t *keep = wcsrchr(cachedir, L'\\');
        _snwprintf(base, 32767, L"%ls\\LKTools", dir);
        base[32767] = 0;
        purge_old_cache(base, keep ? keep + 1 : L"");
    }
    wcscpy(dir, cachedir);

    _snwprintf(marker, 32767, L"%ls\\app\\%ls", dir, APP_SCRIPT);
    marker[32767] = 0;

    if (GetFileAttributesW(marker) == INVALID_FILE_ATTRIBUTES) {
        logf_(L"extracting payload (%I64u bytes) -> %ls", (unsigned __int64)size64, dir);
        ensure_dir(dir);
        rc = extract_zip(payload, (size_t)size64, dir);
        if (rc != 0) {
            wchar_t msg[512];
            _snwprintf(msg, 511, L"解压运行时失败（错误码 %d）。请以管理员身份重试，或检查磁盘空间。", rc);
            msg[511] = 0;
            free(payload);
            fail(msg);
            return 1;
        }
        logf_(L"extract ok");
    } else {
        logf_(L"cache hit: %ls", dir);
    }
    free(payload);

    /* 原生 GUI：pythonw.exe app\lktools_app.py --home <exe 所在目录> */
    {
        wchar_t exedir[32768];
        wchar_t home_arg[32768];
        wchar_t envbuf[32768];
        wchar_t *slash;

        wcscpy(exedir, exe);
        slash = wcsrchr(exedir, L'\\');
        if (slash) *slash = 0;

        /* Tcl/Tk 运行库路径（随 payload 一起解压） */
        _snwprintf(envbuf, 32767, L"%ls\\python\\tcl\\tcl8.6", dir);
        envbuf[32767] = 0;
        SetEnvironmentVariableW(L"TCL_LIBRARY", envbuf);
        _snwprintf(envbuf, 32767, L"%ls\\python\\tcl\\tk8.6", dir);
        envbuf[32767] = 0;
        SetEnvironmentVariableW(L"TK_LIBRARY", envbuf);

        _snwprintf(workdir, 32767, L"%ls\\app", dir);
        workdir[32767] = 0;
        _snwprintf(home_arg, 32767, L"--home \"%ls\"", exedir);
        home_arg[32767] = 0;
        _snwprintf(cmd, 32767,
                   L"\"%ls\\python\\pythonw.exe\" \"%ls\\app\\%ls\" %ls",
                   dir, dir, APP_SCRIPT, home_arg);
        cmd[32767] = 0;

        /* 支持把镜像文件拖到 EXE 上（或命令行传入）直接打开 */
        if (lpCmdLine && lpCmdLine[0]) {
            int argc = 0;
            LPWSTR *argv = CommandLineToArgvW(GetCommandLineW(), &argc);
            if (argv && argc > 1) {
                int ai;
                for (ai = 1; ai < argc; ai++) {
                    size_t used = wcslen(cmd);
                    if (used + 32 >= 32767) break;
                    _snwprintf(cmd + used, 32767 - used, L" \"%ls\"", argv[ai]);
                    cmd[32767] = 0;
                }
            }
            if (argv) LocalFree(argv);
        }

        logf_(L"launch: %ls", cmd);
        {
            STARTUPINFOW si;
            PROCESS_INFORMATION pi;
            BOOL ok;
            HANDLE hLog = INVALID_HANDLE_VALUE;
            wchar_t logpath[32768];

            _snwprintf(logpath, 32767, L"%ls%ls", tmpdir, L"lktools-app.log");
            logpath[32767] = 0;
            hLog = CreateFileW(logpath, GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE,
                               NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);

            ZeroMemory(&si, sizeof(si));
            si.cb = sizeof(si);
            if (hLog != INVALID_HANDLE_VALUE) {
                si.dwFlags = STARTF_USESTDHANDLES;
                si.hStdInput = NULL;
                si.hStdOutput = hLog;
                si.hStdError = hLog;
            }
            ZeroMemory(&pi, sizeof(pi));
            ok = CreateProcessW(NULL, cmd, NULL, NULL,
                                hLog != INVALID_HANDLE_VALUE, CREATE_NO_WINDOW,
                                NULL, workdir, &si, &pi);
            if (hLog != INVALID_HANDLE_VALUE) CloseHandle(hLog);
            if (!ok) {
                wchar_t msg[512];
                _snwprintf(msg, 511, L"启动图形界面失败（错误码 %lu）。\n日志：%ls",
                           GetLastError(), logpath);
                msg[511] = 0;
                fail(msg);
                return 1;
            }
            CloseHandle(pi.hThread);
            CloseHandle(pi.hProcess);
        }
    }
    return 0;
}
