# -*- coding: utf-8 -*-
"""
识别未知组播频道的真实名称。

原理：从 udpxy 拉一段 TS 流，解析 MPEG-TS 的 SDT 表(PID 0x11)和
PMT 的 service_descriptor(tag 0x48)，读出 service_name 字段——
这就是机顶盒/播放器显示的频道名。纯标准库，Python 3.6+。

用法：
  python identify_unknown.py 192.168.0.10:10800 239.69.2.55:11484 239.69.2.57:11496 ...
  不传地址则使用内置的 9 个待识别地址。

@Author 武汉机哥
"""
import sys
import time
import urllib.request

DEFAULT_UDPXY = '192.168.0.10:10800'
DEFAULT_ADDRS = [
    '239.69.2.55:11484', '239.69.2.57:11496', '239.69.2.58:11502',
    '239.69.2.59:11508', '239.69.2.60:11514', '239.69.2.61:11520',
    '239.69.2.62:11526', '239.69.2.63:11532', '239.69.2.64:11538',
]

READ_LIMIT = 1024 * 1024   # 每个流最多读 1MB（SDT 一般每秒发多次，足够）
READ_SECONDS = 8.0         # 单流最长读取时间（SDT 间隔可能数秒；读到名字会提前停，不会白等）
TIMEOUT = 4.0              # 连接/读超时


def decode_name(raw):
    """频道名字节转字符串，按 utf-8 / gb18030 / gbk 顺序尝试。"""
    if not raw:
        return ''
    for enc in ('utf-8', 'gb18030', 'gbk', 'latin1'):
        try:
            return raw.decode(enc).strip()
        except Exception:
            pass
    return raw.decode('latin1', 'replace').strip()


class SectionAssembler:
    """从 TS 包 payload 重组 section（处理 PUSI / pointer_field / 跨包）。"""

    def __init__(self):
        self.buf = {}       # pid -> bytearray
        self.sections = {}  # pid -> [section bytes]

    def feed(self, pid, payload, pusi):
        if not payload:
            return
        b = self.buf.setdefault(pid, bytearray())
        if pusi:
            ptr = payload[0]
            rest = payload[1:]
            if ptr > 0 and len(rest) >= ptr:
                b.extend(rest[:ptr])          # 上一个 section 的尾部
                self._extract(pid, b)
            b.clear()
            b.extend(rest[ptr:] if ptr > 0 and len(rest) >= ptr else rest)
        else:
            b.extend(payload)
        self._extract(pid, b)

    def _extract(self, pid, b):
        while len(b) >= 3:
            sec_len = ((b[1] & 0x0F) << 8) | b[2]
            total = sec_len + 3
            if total <= 3 or len(b) < total:
                break
            sec = bytes(b[:total])
            del b[:total]
            self.sections.setdefault(pid, []).append(sec)


def parse_ts(data):
    """解析 TS 包，返回 SectionAssembler。"""
    asm = SectionAssembler()
    start = 0
    if data[:1] != b'\x47':
        i = data.find(b'\x47')
        if i < 0:
            return asm
        start = i
    for off in range(start, len(data) - 188 + 1, 188):
        if data[off] != 0x47:
            continue
        h1, h2 = data[off + 1], data[off + 2]
        pid = ((h1 & 0x1F) << 8) | h2
        pusi = bool(h1 & 0x40)
        afc = (data[off + 3] >> 4) & 0x03   # byte3 高4位才是 adaptation_field_control
        p = off + 4
        if afc & 0x02:                       # adaptation field
            if p >= len(data):
                continue
            p += 1 + data[p]
        if afc & 0x01 and p < off + 188:     # payload
            asm.feed(pid, data[p:off + 188], pusi)
    return asm


def parse_sdt(sec):
    """SDT -> (channel_name, provider)。table_id 0x42/0x46。"""
    if not sec or sec[0] not in (0x42, 0x46) or len(sec) < 12:
        return None
    pos = 13                                 # SDT 头部 13 字节，服务循环从此处开始
    end = len(sec) - 4                       # 去掉 CRC32
    while pos + 5 <= end:
        desc_len = ((sec[pos + 2] & 0x03) << 8) | sec[pos + 3]   # 6位保留 + 10位长度
        dpos, dend = pos + 4, min(pos + 4 + desc_len, end)
        while dpos + 2 <= dend:
            tag, dl = sec[dpos], sec[dpos + 1]
            if tag == 0x48 and dl >= 3:      # service_descriptor
                d = sec[dpos + 2:dpos + 2 + dl]
                plen = d[1]
                provider = decode_name(d[2:2 + plen])
                nlen_pos = 2 + plen
                if nlen_pos < len(d):
                    name = decode_name(d[nlen_pos + 1:nlen_pos + 1 + d[nlen_pos]])
                    if name:
                        return name, provider
            dpos += 2 + dl
        pos = dend
    return None


def parse_pat(sec):
    """PAT -> PMT PID 列表。table_id 0x00。"""
    if not sec or sec[0] != 0x00 or len(sec) < 12:
        return []
    pids = []
    pos, end = 8, len(sec) - 4
    while pos + 4 <= end:
        prog = (sec[pos] << 8) | sec[pos + 1]
        pid = ((sec[pos + 2] & 0x1F) << 8) | sec[pos + 3]
        if prog:
            pids.append(pid)
        pos += 4
    return pids


def parse_pmt(sec):
    """PMT 的 program_info descriptors 里找 service_descriptor。table_id 0x02。"""
    if not sec or sec[0] != 0x02 or len(sec) < 16:
        return None
    prog_info_len = ((sec[10] & 0x0F) << 8) | sec[11]
    pos, end = 12, min(12 + prog_info_len, len(sec) - 4)
    while pos + 2 <= end:
        tag, dl = sec[pos], sec[pos + 1]
        if tag == 0x48 and dl >= 3:
            d = sec[pos + 2:pos + 2 + dl]
            plen = d[1]
            npos = 2 + plen
            if npos < len(d):
                name = decode_name(d[npos + 1:npos + 1 + d[npos]])
                if name:
                    return name
        pos += 2 + dl
    return None


def extract_name(data):
    """从已读到的 TS 数据里解析频道名。返回 (name, provider, via) 或 None。"""
    if len(data) < 188:
        return None
    asm = parse_ts(data)
    # 优先 SDT
    for sec in asm.sections.get(0x11, []):
        r = parse_sdt(sec)
        if r:
            return r[0], r[1], 'SDT'
    # 降级：PAT -> PMT
    for sec in asm.sections.get(0x00, []):
        for pmt_pid in parse_pat(sec):
            for psec in asm.sections.get(pmt_pid, []):
                name = parse_pmt(psec)
                if name:
                    return name, '', 'PMT(PID %d)' % pmt_pid
    return None


def fetch(udpxy, ip, port, timeout=None, early_stop=True):
    """拉流。边读边解析，读到频道名立即停止，不必等满 READ_SECONDS。
    timeout 为连接/读超时，None 用模块默认 TIMEOUT。
    返回 (data, early) —— early 为提前解析到的 (name, provider, via) 或 None。
    """
    if timeout is None:
        timeout = TIMEOUT
    url = 'http://%s/rtp/%s:%d' % (udpxy, ip, port)
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
    resp = urllib.request.urlopen(req, timeout=timeout)
    data = bytearray()
    early = None
    t0 = time.time()
    try:
        while len(data) < READ_LIMIT and time.time() - t0 < READ_SECONDS:
            chunk = resp.read(4096)
            if not chunk:
                break
            data.extend(chunk)
            if early_stop and len(data) >= 188:
                early = extract_name(bytes(data))
                if early:
                    break
    finally:
        resp.close()
    return bytes(data), early


def identify(udpxy, addr, timeout=None):
    """识别单个地址。timeout 为连接/读超时，None 用默认 TIMEOUT。
    返回 dict：name/provider/via/bytes/err/timed_out。"""
    ip, port = addr.rsplit(':', 1)
    out = {'addr': addr, 'name': '', 'provider': '', 'via': '',
           'bytes': 0, 'err': '', 'timed_out': False}
    try:
        data, early = fetch(udpxy, ip, int(port), timeout=timeout)
        out['bytes'] = len(data)
        if early:
            out['name'], out['provider'], out['via'] = early
            return out
        if len(data) < 188:
            out['err'] = '流数据过少(%d字节)' % len(data)
            return out
        # 兜底再解析一次（未提前命中时）
        r = extract_name(data)
        if r:
            out['name'], out['provider'], out['via'] = r
            return out
        out['err'] = '未读到 SDT/PMT 频道名（流里可能没写，或读取时间太短）'
    except Exception as e:
        out['err'] = '%s: %s' % (type(e).__name__, str(e)[:80])
        # 判定超时：socket.timeout 或 urlopen 超时类异常
        if isinstance(e, __import__('socket').timeout) or 'timed out' in str(e).lower():
            out['timed_out'] = True
    return out


def main():
    args = sys.argv[1:]
    udpxy = args[0] if args else DEFAULT_UDPXY
    addrs = args[1:] if len(args) > 1 else DEFAULT_ADDRS
    if '://' in udpxy:
        udpxy = udpxy.split('://', 1)[1].rstrip('/')
    print('udpxy: %s  待识别: %d 个' % (udpxy, len(addrs)))
    print('-' * 72)
    for addr in addrs:
        r = identify(udpxy, addr)
        if r['name']:
            extra = ' [%s]' % r['provider'] if r['provider'] else ''
            print('%-24s %-28s 来源:%s%s' % (r['addr'], r['name'], r['via'], extra))
        else:
            print('%-24s 【识别失败】%s (读%d字节)' % (r['addr'], r['err'], r['bytes']))


if __name__ == '__main__':
    main()
