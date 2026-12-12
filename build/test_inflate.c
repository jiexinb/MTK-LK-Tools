/* Linux 下自测 inflate 实现：test_inflate <deflate文件> <期望输出文件> */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "inflate.h"

static unsigned char *slurp(const char *p, size_t *n)
{
    FILE *f = fopen(p, "rb");
    unsigned char *b;
    long sz;
    if (!f) return NULL;
    fseek(f, 0, SEEK_END);
    sz = ftell(f);
    fseek(f, 0, SEEK_SET);
    b = (unsigned char *)malloc((size_t)sz + 1);
    if (!b) { fclose(f); return NULL; }
    if (fread(b, 1, (size_t)sz, f) != (size_t)sz) { fclose(f); free(b); return NULL; }
    fclose(f);
    *n = (size_t)sz;
    return b;
}

int main(int argc, char **argv)
{
    size_t clen = 0, elen = 0, got = 0, cap;
    unsigned char *comp, *expect, *out;
    int rc;

    if (argc < 3) {
        fprintf(stderr, "用法: %s <deflate> <expected>\n", argv[0]);
        return 2;
    }
    comp = slurp(argv[1], &clen);
    expect = slurp(argv[2], &elen);
    if (!comp || !expect) { fprintf(stderr, "读取失败\n"); return 2; }

    cap = elen + 64;
    out = (unsigned char *)malloc(cap);
    rc = inf_deflate(comp, clen, out, cap, &got);
    if (rc != 0) {
        fprintf(stderr, "FAIL rc=%d\n", rc);
        return 1;
    }
    if (got != elen || memcmp(out, expect, elen) != 0) {
        fprintf(stderr, "FAIL 长度 %zu != %zu\n", got, elen);
        return 1;
    }
    printf("OK %zu -> %zu\n", clen, elen);
    free(comp); free(expect); free(out);
    return 0;
}
