#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MTK LK / Preloader 证书解析与重新签名（纯标准库，不依赖 OpenSSL / cryptography）。

实现四件事：
  * LK 镜像：逐个分区的 cert1 / cert2 解析，校验内嵌 hash、公钥指纹与 RSA-PSS 签名
  * LK 重签：只重签 hash 发生变化的分区（salt 长度 = 摘要长度 32）
  * Preloader：解析 GFH 链与两段式 SLA 签名区，校验 / 重签 Block2（salt = 32）
  * AND_ROMINFO_v 清零（DA 绕过）

RSA-PSS 直接按 RFC 8017 的 EMSA-PSS 用 Python 大整数实现，
签名 / 校验结果与 `openssl dgst -sha256 -sigopt rsa_padding_mode:pss` 一致。

GUI 只调用本模块的函数，不直接碰结构细节。
"""

import base64
import hashlib
import os
import struct

ROOT = os.path.dirname(os.path.abspath(__file__))
KEYS_DIR = os.path.join(ROOT, 'keys')

MAGIC = 0x58881688
SUB_MAGIC = 0x58891689
SIG_MAGIC = 0xe291f358
GFH_MAGICS = (0x004d4d4d, 0x014d4d4d)
AND_ROMINFO = b'AND_ROMINFO_v'
AND_ROMINFO_FALLBACK = 0x1288          # UFS_BOOT preloader 的常见偏移

OID_DATA_HASH = bytes.fromhex('060760867693160201')   # 2.16.886.2454.2.1
OID_HDR_HASH = bytes.fromhex('060760867693160204')    # 2.16.886.2454.2.4
OID_RSA = bytes.fromhex('06092a864886f70d010101')     # 1.2.840.113549.1.1.1
SHA256_LEN = 32


# --------------------------------------------------------------------------- #
# DER / PEM
# --------------------------------------------------------------------------- #
def _tlv(der, pos):
    """读一个 DER TLV，返回 (tag, 内容起点, 内容长度, 结束位置)。"""
    tag = der[pos]
    pos += 1
    ln = der[pos]
    pos += 1
    if ln & 0x80:
        n = ln & 0x7F
        ln = int.from_bytes(der[pos:pos + n], 'big')
        pos += n
    return tag, pos, ln, pos + ln


def _pem_body(text):
    out = []
    inside = False
    for line in text.splitlines():
        s = line.strip()
        if s.startswith('-----BEGIN'):
            inside = True
            continue
        if s.startswith('-----END'):
            break
        if inside:
            out.append(s)
    if not out:
        raise ValueError('不是 PEM 文件')
    return base64.b64decode(''.join(out))


def _rsa_priv_numbers(der):
    tag, cs, _cl, end = _tlv(der, 0)
    if tag != 0x30:
        raise ValueError('私钥不是 DER SEQUENCE')
    tag2, c2, _l2, e2 = _tlv(der, cs)
    if tag2 == 0x02:                                  # PKCS#1
        vals = []
        pos = cs
        while pos < end:
            t, c, l, e = _tlv(der, pos)
            if t == 0x02:
                vals.append(int.from_bytes(der[c:e], 'big'))
            pos = e
        if len(vals) < 4:
            raise ValueError('私钥字段不足')
        return vals[1], vals[2], vals[3]
    if tag2 == 0x30:                                  # PKCS#8
        t, c, l, e = _tlv(der, e2)
        if t != 0x04:
            raise ValueError('PKCS#8 缺少私钥 OCTET STRING')
        return _rsa_priv_numbers(der[c:e])
    raise ValueError('无法识别的私钥格式')


def _rsa_pub_numbers(der):
    tag, cs, _cl, end = _tlv(der, 0)
    if tag != 0x30:
        raise ValueError('公钥不是 DER SEQUENCE')
    vals = []
    pos = cs
    while pos < end:
        t, c, l, e = _tlv(der, pos)
        if t == 0x02:
            vals.append(int.from_bytes(der[c:e], 'big'))
        pos = e
    if len(vals) < 2:
        raise ValueError('公钥字段不足')
    return vals[0], vals[1]


def parse_private_pem(text):
    n, e, d = _rsa_priv_numbers(_pem_body(text))
    return {'n': n, 'e': e, 'd': d, 'bits': n.bit_length()}


def parse_public_pem(text):
    der = _pem_body(text)
    tag, cs, _cl, _end = _tlv(der, 0)
    tag2, _c2, _l2, e2 = _tlv(der, cs)
    if tag2 == 0x30:                                  # SubjectPublicKeyInfo
        t, c, l, e = _tlv(der, e2)
        if t != 0x03:
            raise ValueError('SPKI 缺少 BIT STRING')
        n, ex = _rsa_pub_numbers(der[c + 1:e])         # 跳过 unused-bits
    else:
        n, ex = _rsa_pub_numbers(der)
    return {'n': n, 'e': ex, 'bits': n.bit_length()}


def _load_key_file(name):
    path = os.path.join(KEYS_DIR, name)
    if not os.path.isfile(path):
        return None
    with open(path, encoding='utf-8') as f:
        text = f.read()
    return parse_private_pem(text) if 'PRIVATE' in text else parse_public_pem(text)


_KEYS_CACHE = {}


def load_keys(keys_dir=None):
    """读取签名密钥；返回 {'img': {'n','e','d'}, 'img_pub': {'n','e'}, 'root_pub': {...}}。"""
    d = keys_dir or KEYS_DIR
    key = os.path.abspath(d)
    if key in _KEYS_CACHE and keys_dir is None:
        return _KEYS_CACHE[key]
    out = {}
    files = (('img', 'img_prvk.pem'), ('img_pub', 'img_pubk.pem'),
             ('root', 'root_prvk.pem'), ('root_pub', 'root_pubk.pem'))
    for tag, fn in files:
        p = os.path.join(d, fn)
        if not os.path.isfile(p):
            continue
        try:
            with open(p, encoding='utf-8', errors='replace') as f:
                text = f.read()
            out[tag] = parse_private_pem(text) if 'PRIVATE' in text else parse_public_pem(text)
        except Exception:
            continue
    if keys_dir is None:
        _KEYS_CACHE[key] = out
    return out


# --------------------------------------------------------------------------- #
# RSA-PSS（EMSA-PSS，MGF1-SHA256）
# --------------------------------------------------------------------------- #
def _mgf1(seed, length):
    out = bytearray()
    counter = 0
    while len(out) < length:
        out += hashlib.sha256(seed + struct.pack('>I', counter)).digest()
        counter += 1
    return bytes(out[:length])


def _pss_encode(msg, em_bits, salt):
    hlen = SHA256_LEN
    em_len = (em_bits + 7) // 8
    m_hash = hashlib.sha256(msg).digest()
    h = hashlib.sha256(b'\x00' * 8 + m_hash + salt).digest()
    ps = b'\x00' * (em_len - hlen - len(salt) - 2)
    db = ps + b'\x01' + salt
    mask = _mgf1(h, em_len - hlen - 1)
    masked = bytearray(a ^ b for a, b in zip(db, mask))
    bits = 8 * em_len - em_bits
    if bits > 0:
        masked[0] &= 0xFF >> bits
    return bytes(masked) + h + b'\xbc'


def pss_sign(msg, priv, salt_len=SHA256_LEN):
    n, d = priv['n'], priv['d']
    k = (n.bit_length() + 7) // 8
    em = _pss_encode(msg, n.bit_length() - 1, os.urandom(salt_len))
    sig = pow(int.from_bytes(em, 'big'), d, n)
    return sig.to_bytes(k, 'big')


def pss_verify(msg, sig, pub, salt_len=None):
    """校验 RSA-PSS-SHA256 签名；salt_len=None 时按 DB 里的 0x01 分隔符自动求长度。"""
    n, e = pub['n'], pub['e']
    k = (n.bit_length() + 7) // 8
    if len(sig) != k:
        return False
    if int.from_bytes(sig, 'big') >= n:
        return False
    em_bits = n.bit_length() - 1
    em_len = (em_bits + 7) // 8
    em = pow(int.from_bytes(sig, 'big'), e, n).to_bytes(k, 'big')
    if em_len != k:
        em = em[-em_len:]
    if not em.endswith(b'\xbc'):
        return False
    masked, h = em[:em_len - SHA256_LEN - 1], em[em_len - SHA256_LEN - 1:-1]
    bits = 8 * em_len - em_bits
    if bits > 0 and masked[0] >> (8 - bits):
        return False
    mask = _mgf1(h, len(masked))
    db = bytearray(a ^ b for a, b in zip(masked, mask))
    if bits > 0:
        db[0] &= 0xFF >> bits
    try:
        sep = db.index(0x01)
    except ValueError:
        return False
    if any(db[:sep]):
        return False
    salt = bytes(db[sep + 1:])
    if salt_len is not None and len(salt) != salt_len:
        return False
    m_hash = hashlib.sha256(msg).digest()
    return hashlib.sha256(b'\x00' * 8 + m_hash + salt).digest() == h


# --------------------------------------------------------------------------- #
# 证书 DER 辅助
# --------------------------------------------------------------------------- #
def hash_after_oid(cert_der, oid):
    """定位 OID 后面紧跟的 32 字节哈希，返回 (值偏移, 值)。"""
    idx = cert_der.find(oid)
    if idx < 0:
        return None, None
    pos = idx + len(oid)
    if pos >= len(cert_der):
        return None, None
    tag = cert_der[pos]
    pos += 1
    ln = cert_der[pos]
    pos += 1
    if ln & 0x80:
        nb = ln & 0x7F
        ln = int.from_bytes(cert_der[pos:pos + nb], 'big')
        pos += nb
    if tag == 0x03:                                   # BIT STRING
        pos += 1
        ln -= 1
    if ln < SHA256_LEN or pos + SHA256_LEN > len(cert_der):
        return None, None
    return pos, bytes(cert_der[pos:pos + SHA256_LEN])


def tbs_region(cert_der):
    """取证书的 TBS 区（第一层内层 SEQUENCE 的完整编码），返回 (起点, 终点, 字节)。"""
    if cert_der[0] != 0x30:
        raise ValueError('证书不是 SEQUENCE')
    tag, cs, _cl, _end = _tlv(cert_der, 0)
    if cert_der[cs] != 0x30:
        raise ValueError('证书缺少 TBS SEQUENCE')
    _t, _c, _l, e = _tlv(cert_der, cs)
    return cs, e, bytes(cert_der[cs:e])


def signature_region(cert_der):
    """返回签名 BIT STRING 值的 (偏移, 长度)。"""
    if cert_der[0] != 0x30:
        raise ValueError('证书不是 SEQUENCE')
    _t, cs, _l, _e = _tlv(cert_der, 0)
    # 跳过 TBS
    _t, _c, _l, e = _tlv(cert_der, cs)
    # 跳过 AlgorithmIdentifier
    _t, _c, _l, e = _tlv(cert_der, e)
    tag, c, ln, _end = _tlv(cert_der, e)
    if tag != 0x03:
        raise ValueError('签名不是 BIT STRING')
    return c + 1, ln - 1


def extract_spki(cert_der):
    """从证书里取 SubjectPublicKeyInfo 的完整 DER（含 tag/len），失败返回 None。"""
    start = 0
    while True:
        idx = cert_der.find(OID_RSA, start)
        if idx < 0:
            return None
        start = idx + 1
        for back in range(1, 16):
            pos = idx - back
            if pos < 0:
                break
            if cert_der[pos] != 0x30:
                continue
            try:
                _t, _c, ln, end = _tlv(cert_der, pos)
            except Exception:
                continue
            if ln > 200 and OID_RSA in cert_der[pos:end]:
                return bytes(cert_der[pos:end])


def spki_numbers(spki_der):
    """从 SPKI DER 取出 (n, e)。"""
    tag, cs, _l, e = _tlv(spki_der, 0)
    _t2, _c2, _l2, e2 = _tlv(spki_der, cs)
    tag3, c3, _l3, e3 = _tlv(spki_der, e2)
    if tag3 != 0x03:
        raise ValueError('SPKI 缺少 BIT STRING')
    return _rsa_pub_numbers(spki_der[c3 + 1:e3])


def key_fingerprint(spki_der):
    return hashlib.sha256(spki_der).hexdigest()[:16] if spki_der else ''


def _test_spki(key):
    """把内置密钥转成 SPKI DER，用于和证书里的公钥比对。"""
    if not key:
        return None
    n, e = key['n'], key['e']

    def _int(v):
        b = v.to_bytes((v.bit_length() + 7) // 8 or 1, 'big')
        if b[0] & 0x80:
            b = b'\x00' + b
        return b'\x02' + _len(len(b)) + b

    alg = b'\x30' + _len(len(OID_RSA) + 2) + OID_RSA + b'\x05\x00'
    bit = _int(n) + _int(e)
    bit = b'\x00' + bit
    return b'\x30' + _len(len(alg) + len(bit) + 3) + alg + b'\x03' + _len(len(bit)) + bit


def _len(n):
    if n < 0x80:
        return bytes([n])
    b = n.to_bytes((n.bit_length() + 7) // 8, 'big')
    return bytes([0x80 | len(b)]) + b


# --------------------------------------------------------------------------- #
# LK 容器
# --------------------------------------------------------------------------- #
def _align_up(x, a):
    return (x + a - 1) & ~(a - 1) if a and a > 1 else x


def _read_entry(data, pos):
    if pos + 0x200 > len(data):
        return None
    magic, size = struct.unpack_from('<II', data, pos)
    if magic != MAGIC:
        return None
    name = data[pos + 8:pos + 20].split(b'\x00')[0].decode('latin1', 'replace')
    ext = struct.unpack_from('<I', data, pos + 0x30)[0] == SUB_MAGIC
    align = struct.unpack_from('<I', data, pos + 0x44)[0] if ext else 8
    if align not in (1, 2, 4, 8, 16, 32, 64, 128, 256, 512, 1024, 2048, 4096):
        align = 8
    payload = pos + 0x200
    if payload + size > len(data):
        return None
    return {'name': name, 'offset': pos, 'header_size': 0x200,
            'payload_off': payload, 'size': size, 'align': align,
            'end': payload + size}


def _walk(data, size_mode, fallback_align):
    out = []
    pos = 0
    while True:
        e = _read_entry(data, pos)
        if not e:
            break
        end = e['payload_off'] + e['size'] if size_mode == 'payload' else e['offset'] + e['size']
        if end > len(data) or end < e['payload_off']:
            raise ValueError('段越界')
        e['end'] = end
        nxt = _align_up(end, e['align'] or fallback_align)
        if nxt <= pos:
            break
        pos = nxt
        out.append(e)
    return out, pos


def parse_lk(data):
    """解析 LK 容器的段表，自动判定 header/对齐变体。返回 dict。"""
    best = None
    for size_mode in ('payload', 'total'):
        for fa in (16, 8, 4, 0x200, 1):
            try:
                secs, end = _walk(data, size_mode, fa)
            except Exception:
                continue
            if not secs:
                continue
            score = (sum(s['size'] for s in secs), len(secs), -fa)
            if best is None or score > best[0]:
                best = (score, secs, size_mode, fa, end)
    if not best:
        raise ValueError('不是可识别的 MTK LK 容器（0x58881688）')
    _score, secs, size_mode, fa, end = best
    parts = []
    cur = None
    for s in secs:
        if s['name'] in ('cert1', 'cert2'):
            if cur is not None:
                cur['certs'].append(s)
            continue
        cur = {'name': s['name'], 'offset': s['offset'], 'header_size': s['header_size'],
               'data_off': s['payload_off'], 'data_size': s['size'],
               'align': s['align'], 'certs': []}
        parts.append(cur)
    return {'sections': secs, 'parts': parts, 'size_mode': size_mode,
            'fallback_align': fa, 'end': end, 'trailer': len(data) - end}


def analyze_lk(data, keys=None):
    """检查每个分区的证书 / 哈希 / 签名。返回结构化报告。"""
    keys = keys or load_keys()
    root_ref = _test_spki(keys.get('root_pub'))
    img_ref = _test_spki(keys.get('img_pub'))
    info = parse_lk(data)
    out = []
    for p in info['parts']:
        hdr = data[p['offset']:p['offset'] + p['header_size']]
        pay = data[p['data_off']:p['data_off'] + p['data_size']]
        pad = _align_up(len(pay), p['align'])
        data_hash = hashlib.sha256(pay + b'\x00' * (pad - len(pay))).digest()
        hdr_hash = hashlib.sha256(hdr).digest()
        rec = {'name': p['name'], 'offset': p['offset'], 'data_off': p['data_off'],
               'data_size': p['data_size'], 'align': p['align'], 'certs': [],
               'data_hash': data_hash, 'hdr_hash': hdr_hash,
               'data_ok': None, 'hdr_ok': None,
               'cert1_fp': '', 'cert2_fp': '', 'cert1_sig_ok': None,
               'cert2_sig_ok': None, 'cert1_is_test': None, 'cert2_is_test': None,
               'error': ''}
        for idx, c in enumerate(p['certs'][:2]):
            der = bytearray(data[c['payload_off']:c['payload_off'] + c['size']])
            try:
                spki = extract_spki(der)
            except Exception:
                spki = None
            fp = key_fingerprint(spki)
            sig_ok = None
            if spki:
                try:
                    pub = dict(zip(('n', 'e'), spki_numbers(spki)))
                    _s, _e, tbs = tbs_region(der)
                    off, ln = signature_region(der)
                    sig_ok = pss_verify(tbs, bytes(der[off:off + ln]), pub)
                except Exception:
                    sig_ok = None
            is_test = None
            if spki is not None:
                is_test = (spki == root_ref) if idx == 0 else (spki == img_ref)
            rec['certs'].append({'off': c['payload_off'], 'size': c['size'],
                                 'fp': fp, 'sig_ok': sig_ok, 'is_test': is_test})
            if idx == 0:
                rec['cert1_fp'], rec['cert1_sig_ok'], rec['cert1_is_test'] = fp, sig_ok, is_test
            elif idx == 1:
                rec['cert2_fp'], rec['cert2_sig_ok'], rec['cert2_is_test'] = fp, sig_ok, is_test
                off, val = hash_after_oid(der, OID_DATA_HASH)
                if val is not None:
                    rec['data_ok'] = (val == data_hash)
                off2, val2 = hash_after_oid(der, OID_HDR_HASH)
                if val2 is not None:
                    rec['hdr_ok'] = (val2 == hdr_hash)
        if len(p['certs']) < 2:
            rec['error'] = '缺少 cert1 / cert2'
        out.append(rec)
    return {'format': 'lk', 'parts': out, 'layout': info}


def _patch_cert2_signature(data, part, priv):
    """重算 hash 并重签单个分区的 cert2；返回 (是否改动, 说明)。"""
    certs = part['certs']
    if len(certs) < 2:
        return False, '%s：没有 cert2，跳过' % part['name']
    c2 = certs[1]
    off = c2['payload_off']
    size = c2['size']
    der = bytearray(data[off:off + size])
    data_hash, hdr_hash = part['data_hash'], part['hdr_hash']
    data_ok = part['data_ok']
    hdr_ok = part['hdr_ok']
    if data_ok is None and hdr_ok is None:
        return False, '%s：cert2 里找不到 MTK 哈希 OID，跳过' % part['name']
    if data_ok and hdr_ok:
        return False, '%s：hash 已正确，保留原签名' % part['name']
    if data_ok is False:
        pos, _ = hash_after_oid(der, OID_DATA_HASH)
        der[pos:pos + SHA256_LEN] = data_hash
    if hdr_ok is False:
        pos, _ = hash_after_oid(der, OID_HDR_HASH)
        der[pos:pos + SHA256_LEN] = hdr_hash
    _s, _e, tbs = tbs_region(der)
    sig = pss_sign(tbs, priv)
    sig_off, sig_len = signature_region(der)
    if len(sig) != sig_len:
        return False, '%s：签名长度不符（%d != %d）' % (part['name'], len(sig), sig_len)
    der[sig_off:sig_off + sig_len] = sig
    data[off:off + size] = der
    # 用签名私钥对应的公钥验证（设备真实密钥不是测试密钥时，内嵌公钥自然对不上）
    try:
        _s, _e, tbs2 = tbs_region(der)
        ok = pss_verify(tbs2, sig, {'n': priv['n'], 'e': priv['e']})
    except Exception:
        ok = False
    note = ''
    if part.get('cert2_is_test') is False:
        note = '（注意：证书内嵌公钥不是 MTK 测试密钥，设备可能拒收）'
    return True, '%s：已重签，校验%s%s' % (part['name'], '通过' if ok else '失败', note)


def resign_lk(data, keys=None, force=False):
    """重签 LK 镜像（只处理 hash 变化的分区）。返回 (bytes, 日志列表, 改动数)。"""
    keys = keys or load_keys()
    priv = keys.get('img')
    if not priv:
        raise ValueError('缺少 img_prvk.pem 签名私钥')
    buf = bytearray(data)
    logs = []
    changed = 0
    for rep in analyze_lk(bytes(buf), keys)['parts']:
        if force:
            # 强制模式：把 hash 判定改成不一致，走重签流程
            rep['data_ok'] = False
            rep['hdr_ok'] = False
        # analyze 的 part 结构里没有 payload_off，补上
        part = dict(rep)
        part['payload_off'] = rep['data_off']
        part['certs'] = []
        for c in rep['certs']:
            cc = dict(c)
            cc['payload_off'] = cc['off']
            part['certs'].append(cc)
        try:
            ok, msg = _patch_cert2_signature(buf, part, priv)
        except Exception as e:
            logs.append('%s：重签失败（%s）' % (rep['name'], e))
            continue
        logs.append(msg)
        changed += 1 if ok else 0
    return bytes(buf), logs, changed


# --------------------------------------------------------------------------- #
# Preloader
# --------------------------------------------------------------------------- #
def container_type(data):
    if data[:8] == b'UFS_BOOT':
        return 'UFS_BOOT'
    if data[:9] == b'EMMC_BOOT':
        return 'EMMC_BOOT'
    if data[:3] == b'MMM':
        return 'GFH_BARE'
    return 'UNKNOWN'


def parse_preloader_sig(data):
    """解析 preloader 的 GFH 与两段式 SLA 签名区；结构不符返回 None。"""
    ct = container_type(data)
    if ct == 'UNKNOWN':
        return None
    if ct == 'GFH_BARE':
        gfh = 0
    else:
        brlyt = data.find(b'BRLYT')
        if brlyt < 0 or brlyt + 0x10 > len(data):
            return None
        gfh = struct.unpack_from('<I', data, brlyt + 0x0c)[0]
    if gfh + 0x38 > len(data):
        return None
    if struct.unpack_from('<I', data, gfh)[0] not in GFH_MAGICS:
        return None
    r = {'container': ct, 'gfh': gfh}
    r['file_type'] = struct.unpack_from('<H', data, gfh + 0x18)[0]
    r['flash_dev'] = data[gfh + 0x1a]
    r['sig_type'] = data[gfh + 0x1b]
    r['load_addr'] = struct.unpack_from('<I', data, gfh + 0x1c)[0]
    r['file_len'] = struct.unpack_from('<I', data, gfh + 0x20)[0]
    r['content_offset'] = struct.unpack_from('<I', data, gfh + 0x28)[0]
    r['sig_len'] = struct.unpack_from('<I', data, gfh + 0x2c)[0]
    r['content_start'] = gfh + r['content_offset']
    r['file_end'] = gfh + r['file_len']
    if r['file_end'] > len(data) or r['sig_len'] <= 0:
        return None
    sr = r['file_end'] - r['sig_len']
    r['sig_region_start'] = sr
    r['sig_version'] = struct.unpack_from('<I', data, sr)[0]
    b1 = sr + 4
    if struct.unpack_from('<I', data, b1)[0] != SIG_MAGIC:
        return None
    r['blk1_offset'] = b1
    r['blk1_size'] = struct.unpack_from('<I', data, b1 + 8)[0]
    key_len = struct.unpack_from('<H', data, b1 + 12)[0]
    r['key_len'] = key_len
    r['root_mod_offset'] = b1 + 0x11c
    r['root_mod'] = bytes(data[b1 + 0x11c:b1 + 0x11c + key_len])
    r['root_exp'] = struct.unpack_from('<I', data, b1 + 0x20)[0] or 65537
    r['img_mod_offset'] = b1 + 0x328
    r['img_mod'] = bytes(data[b1 + 0x328:b1 + 0x328 + key_len])
    r['img_exp'] = struct.unpack_from('<I', data, b1 + 0x22c)[0] or 65537
    r['sig1_offset'] = b1 + r['blk1_size'] - key_len
    r['sig1'] = bytes(data[r['sig1_offset']:r['sig1_offset'] + key_len])
    r['blk1_tbs'] = bytes(data[b1:r['sig1_offset']])
    b2 = b1 + r['blk1_size']
    if b2 + 0x3c > len(data) or struct.unpack_from('<I', data, b2)[0] != SIG_MAGIC:
        return None
    r['blk2_offset'] = b2
    r['blk2_size'] = struct.unpack_from('<I', data, b2 + 8)[0]
    r['blk2_key_len'] = struct.unpack_from('<H', data, b2 + 12)[0]
    r['content_hash_offset'] = b2 + 0x1c
    r['content_hash'] = bytes(data[b2 + 0x1c:b2 + 0x1c + SHA256_LEN])
    r['sig2_offset'] = b2 + 0x3c
    r['sig2_len'] = r['blk2_key_len']
    r['sig2'] = bytes(data[r['sig2_offset']:r['sig2_offset'] + r['sig2_len']])
    r['blk2_tbs'] = bytes(data[b2:r['sig2_offset']])
    return r


def analyze_preloader(data, keys=None):
    """检查 preloader 的结构 / 内容哈希 / 两段签名。"""
    keys = keys or load_keys()
    r = parse_preloader_sig(data)
    if not r:
        return {'format': 'preloader', 'ok': False,
                'error': '未找到 GFH / SLA 签名结构（可能不是签名版 preloader）'}
    r['ok'] = True
    r['computed_hash'] = hashlib.sha256(data[r['gfh']:r['sig_region_start']]).digest()
    r['hash_ok'] = r['computed_hash'] == r['content_hash']
    r['sig1_ok'] = pss_verify(r['blk1_tbs'], r['sig1'],
                              {'n': int.from_bytes(r['root_mod'], 'big'),
                               'e': r['root_exp']})
    r['sig2_ok'] = pss_verify(r['blk2_tbs'], r['sig2'],
                              {'n': int.from_bytes(r['img_mod'], 'big'),
                               'e': r['img_exp']})
    r['img_mod_fp'] = hashlib.sha256(r['img_mod']).hexdigest()[:16]
    r['root_mod_fp'] = hashlib.sha256(r['root_mod']).hexdigest()[:16]
    r['img_is_test'] = _mod_matches(r['img_mod'], keys.get('img_pub'))
    r['root_is_test'] = _mod_matches(r['root_mod'], keys.get('root_pub'))
    r['rominfo_offset'] = data.find(AND_ROMINFO)
    r['rominfo_present'] = r['rominfo_offset'] >= 0
    return {'format': 'preloader', **r}


def _mod_matches(mod, key):
    if not key:
        return None
    n = key['n']
    raw = n.to_bytes((n.bit_length() + 7) // 8, 'big')
    return raw == mod or raw.lstrip(b'\x00') == mod.lstrip(b'\x00')


def resign_preloader(data, keys=None):
    """更新 Block2 的内容哈希并重签 Block2。返回 (bytes, 日志列表, 是否改动)。"""
    keys = keys or load_keys()
    priv = keys.get('img')
    if not priv:
        raise ValueError('缺少 img_prvk.pem 签名私钥')
    buf = bytearray(data)
    r = parse_preloader_sig(bytes(buf))
    if not r:
        raise ValueError('未找到 preloader 签名区')
    new_hash = hashlib.sha256(bytes(buf[r['gfh']:r['sig_region_start']])).digest()
    buf[r['content_hash_offset']:r['content_hash_offset'] + SHA256_LEN] = new_hash
    tbs = bytes(buf[r['blk2_offset']:r['sig2_offset']])
    sig = pss_sign(tbs, priv, salt_len=32)
    if len(sig) != r['sig2_len']:
        raise ValueError('签名长度不符（%d != %d）' % (len(sig), r['sig2_len']))
    buf[r['sig2_offset']:r['sig2_offset'] + r['sig2_len']] = sig
    ok = pss_verify(tbs, sig, {'n': priv['n'], 'e': priv['e']})
    logs = ['内容哈希已更新',
            'Block2 已重签（salt=32），自校验%s' % ('通过' if ok else '失败')]
    if not _mod_matches(r['img_mod'], keys.get('img_pub')):
        logs.append('注意：镜像内嵌公钥不是 MTK 测试密钥，设备可能拒收')
    return bytes(buf), logs, True


def zero_rominfo(data):
    """清零 AND_ROMINFO_v，返回 (bytes, 偏移或 None)。"""
    buf = bytearray(data)
    off = buf.find(AND_ROMINFO)
    if off < 0:
        if container_type(data) == 'UFS_BOOT' and AND_ROMINFO_FALLBACK + 16 <= len(buf):
            off = AND_ROMINFO_FALLBACK
        else:
            return bytes(buf), None
    buf[off:off + 16] = b'\x00' * 16
    return bytes(buf), off
