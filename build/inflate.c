/*
 * 极简 raw DEFLATE 解压实现（stored / fixed / dynamic 三种块）
 * 算法结构参考 zlib 的 puff.c（public domain），改为固定输出缓冲 + 越界检查。
 */
#include "inflate.h"

#include <stdint.h>
#include <string.h>

#define MAXBITS 15
#define MAXLCODES 286
#define MAXDCODES 30
#define MAXCODES (MAXLCODES + MAXDCODES)
#define FIXLCODES 288

struct huffman {
    short count[MAXBITS + 1];
    short symbol[FIXLCODES];
};

struct state {
    const unsigned char *in;
    size_t inlen, incnt;
    uint64_t bitbuf;
    int bitcnt;
    unsigned char *out;
    size_t outcap, outlen;
    int err;
};

static int bits(struct state *s, int need)
{
    uint64_t val = s->bitbuf;
    while (s->bitcnt < need) {
        if (s->incnt >= s->inlen) { s->err = -1; return 0; }
        val |= (uint64_t)s->in[s->incnt++] << s->bitcnt;
        s->bitcnt += 8;
    }
    s->bitbuf = val >> need;
    s->bitcnt -= need;
    return (int)(val & ((1ULL << need) - 1ULL));
}

static int decode(struct state *s, const struct huffman *h)
{
    int len, code = 0, first = 0, index = 0, count;
    for (len = 1; len <= MAXBITS; len++) {
        code |= bits(s, 1);
        if (s->err) return -1;
        count = h->count[len];
        if (code - count < first) return h->symbol[index + (code - first)];
        index += count;
        first += count;
        first <<= 1;
        code <<= 1;
    }
    return -2;
}

static int construct(struct huffman *h, const short *length, int n)
{
    int symbol, len, left;
    short offs[MAXBITS + 1];

    for (len = 0; len <= MAXBITS; len++) h->count[len] = 0;
    for (symbol = 0; symbol < n; symbol++) h->count[length[symbol]]++;
    if (h->count[0] == n) return 0;

    left = 1;
    for (len = 1; len <= MAXBITS; len++) {
        left <<= 1;
        left -= h->count[len];
        if (left < 0) return left;
    }

    offs[1] = 0;
    for (len = 1; len < MAXBITS; len++) offs[len + 1] = offs[len] + h->count[len];
    for (symbol = 0; symbol < n; symbol++)
        if (length[symbol] != 0) h->symbol[offs[length[symbol]]++] = symbol;
    return left;
}

static int stored(struct state *s)
{
    unsigned len, nlen;
    s->bitbuf = 0;
    s->bitcnt = 0;
    if (s->incnt + 4 > s->inlen) return -1;
    len = (unsigned)s->in[s->incnt] | ((unsigned)s->in[s->incnt + 1] << 8);
    nlen = (unsigned)s->in[s->incnt + 2] | ((unsigned)s->in[s->incnt + 3] << 8);
    s->incnt += 4;
    if (len != (~nlen & 0xffff)) return -2;
    if (s->incnt + len > s->inlen) return -3;
    if (s->outlen + len > s->outcap) return -4;
    memcpy(s->out + s->outlen, s->in + s->incnt, len);
    s->incnt += len;
    s->outlen += len;
    return 0;
}

static const unsigned short lbase[29] = {
    3, 4, 5, 6, 7, 8, 9, 10, 11, 13, 15, 17, 19, 23, 27, 31, 35, 43, 51, 59,
    67, 83, 99, 115, 131, 163, 195, 227, 258
};
static const unsigned char lext[29] = {
    0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2, 3, 3, 3, 3,
    4, 4, 4, 4, 5, 5, 5, 5, 0
};
static const unsigned short dbase[30] = {
    1, 2, 3, 4, 5, 7, 9, 13, 17, 25, 33, 49, 65, 97, 129, 193, 257, 385, 513,
    769, 1025, 1537, 2049, 3073, 4097, 6145, 8193, 12289, 16385, 24577
};
static const unsigned char dext[30] = {
    0, 0, 0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 6, 7, 7, 8, 8,
    9, 9, 10, 10, 11, 11, 12, 12, 13, 13
};

static int codes(struct state *s, const struct huffman *lencode,
                 const struct huffman *distcode)
{
    int symbol, len;
    unsigned dist;

    for (;;) {
        symbol = decode(s, lencode);
        if (symbol < 0) return symbol;
        if (symbol < 256) {
            if (s->outlen >= s->outcap) return -4;
            s->out[s->outlen++] = (unsigned char)symbol;
        } else if (symbol == 256) {
            return 0;
        } else {
            symbol -= 257;
            if (symbol >= 29) return -5;
            len = lbase[symbol] + bits(s, lext[symbol]);
            if (s->err) return -1;
            symbol = decode(s, distcode);
            if (symbol < 0 || symbol >= 30) return -6;
            dist = dbase[symbol] + bits(s, dext[symbol]);
            if (s->err) return -1;
            if (dist > s->outlen) return -7;
            if (s->outlen + (size_t)len > s->outcap) return -4;
            while (len--) {
                s->out[s->outlen] = s->out[s->outlen - dist];
                s->outlen++;
            }
        }
    }
}

static int fixed(struct state *s)
{
    static int virgin = 1;
    static struct huffman lencode, distcode;
    if (virgin) {
        short lengths[FIXLCODES];
        int symbol;
        for (symbol = 0; symbol < 144; symbol++) lengths[symbol] = 8;
        for (; symbol < 256; symbol++) lengths[symbol] = 9;
        for (; symbol < 280; symbol++) lengths[symbol] = 7;
        for (; symbol < 288; symbol++) lengths[symbol] = 8;
        construct(&lencode, lengths, 288);
        for (symbol = 0; symbol < 30; symbol++) lengths[symbol] = 5;
        construct(&distcode, lengths, 30);
        virgin = 0;
    }
    return codes(s, &lencode, &distcode);
}

static int dynamic(struct state *s)
{
    int nlen, ndist, ncode, index, err;
    short lengths[MAXCODES];
    struct huffman lencode, distcode;
    static const short order[19] = {
        16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15
    };

    nlen = bits(s, 5) + 257;
    ndist = bits(s, 5) + 1;
    ncode = bits(s, 4) + 4;
    if (s->err) return -1;
    if (nlen > MAXLCODES || ndist > MAXDCODES) return -3;

    for (index = 0; index < ncode; index++) lengths[order[index]] = (short)bits(s, 3);
    for (; index < 19; index++) lengths[order[index]] = 0;
    if (s->err) return -1;

    err = construct(&lencode, lengths, 19);
    if (err != 0) return -4;

    index = 0;
    while (index < nlen + ndist) {
        int symbol, len;
        symbol = decode(s, &lencode);
        if (symbol < 0) return symbol;
        if (symbol < 16) {
            lengths[index++] = (short)symbol;
        } else {
            len = 0;
            if (symbol == 16) {
                if (index == 0) return -5;
                len = lengths[index - 1];
                symbol = 3 + bits(s, 2);
            } else if (symbol == 17) {
                symbol = 3 + bits(s, 3);
            } else {
                symbol = 11 + bits(s, 7);
            }
            if (s->err) return -1;
            if (index + symbol > nlen + ndist) return -6;
            while (symbol--) lengths[index++] = (short)len;
        }
    }

    if (lengths[256] == 0) return -9;
    err = construct(&lencode, lengths, nlen);
    if (err < 0 || (err > 0 && nlen - lencode.count[0] != 1)) return -7;
    err = construct(&distcode, lengths + nlen, ndist);
    if (err < 0 || (err > 0 && ndist - distcode.count[0] != 1)) return -8;

    return codes(s, &lencode, &distcode);
}

int inf_deflate(const unsigned char *in, size_t inlen,
                unsigned char *out, size_t outcap, size_t *outlen)
{
    struct state s;
    int last, type, err;

    memset(&s, 0, sizeof s);
    s.in = in;
    s.inlen = inlen;
    s.out = out;
    s.outcap = outcap;

    do {
        last = bits(&s, 1);
        type = bits(&s, 2);
        if (s.err) return -1;
        if (type == 0) err = stored(&s);
        else if (type == 1) err = fixed(&s);
        else if (type == 2) err = dynamic(&s);
        else err = -10;
        if (err) return err;
    } while (!last);

    if (outlen) *outlen = s.outlen;
    return 0;
}
