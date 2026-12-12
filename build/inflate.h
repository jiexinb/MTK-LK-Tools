/* 极简 raw DEFLATE 解压（RFC 1951），供自解压启动器使用，无 zlib 依赖 */
#ifndef LK_INFLATE_H
#define LK_INFLATE_H

#include <stddef.h>

/* 返回 0 成功；负数失败。*outlen 为实际解压长度，不得超过 outcap。 */
int inf_deflate(const unsigned char *in, size_t inlen,
                unsigned char *out, size_t outcap, size_t *outlen);

#endif
