# -*- coding: utf-8 -*-
"""
udpxy 组播源探测内核。

原理：向 udpxy 发 HTTP GET /rtp/<组播IP>:<端口>，读取响应前若干字节，
按 MPEG-TS 同步字节 0x47 + 188 字节包长校验是否为有效 TS 流。
不依赖第三方库，仅用标准库 urllib。

@Author 武汉机哥
"""
import ipaddress
import re
import socket
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

TS_PACKET_SIZE = 188
TS_SYNC_BYTE = 0x47

# 探测时最多读取的字节数（够校验即可，别把整条流读下来）
PROBE_READ_BYTES = 188 * 24
# 探测超时：普通地址 4 秒（原 3 秒，放宽避免误判慢启动流），4K 段 8 秒
PROBE_TIMEOUT = 4.0
UHD_TIMEOUT = 8.0
# 全局请求间隔：任意两个 HTTP 请求发起至少间隔 0.2 秒，避免冲击 udpxy
PROBE_INTERVAL = 0.2
# 4K 端口段
UHD_PORT_RANGE = (3000, 3999)

# 预置网段的组播端口规律: port = 6 × IP末位 + 偏移。
# 每段偏移集合为示例配置（见 data/iptv_channels.json），可按实际网络调整。
# 盲扫时按末位 1~254 × 各偏移生成精准目标，避免整段×全端口笛卡尔积爆炸。
SEG_PORT_RULES = {
    '239.254.96': (7974, 8074, 8080, 8194, 8938),  # 标清7974/高清8074,8080 + 2个特例
    '239.69.1':   (9634, 9636, 9638, 9640, 9642, 8710),
    '239.69.2':   (11154,),
}


class ProbeResult:
    def __init__(self, ip, port):
        self.ip = ip
        self.port = port
        self.ok = False
        self.status = ''        # 未探测 / ok / http_503 / http_xxx / timeout / invalid_stream
        self.reason = ''
        self.channel = ''       # 频道名（已知表匹配）
        self.group = ''         # 分组
        self.kind = 'normal'    # normal / uhd
        self.duration = 0.0

    def playback_url(self, udpxy):
        return 'http://%s/rtp/%s:%d' % (udpxy, self.ip, self.port)

    def raw_url(self):
        return 'rtp://%s:%d' % (self.ip, self.port)


def parse_ports(spec):
    """解析端口列表，支持 '8001,3001-3006,4120' 形式。返回去重有序列表。"""
    ports = []
    seen = set()
    for part in str(spec).split(','):
        part = part.strip()
        if not part:
            continue
        m = re.match(r'^(\d+)-(\d+)$', part)
        if m:
            lo, hi = int(m.group(1)), int(m.group(2))
            if hi < lo:
                lo, hi = hi, lo
            for p in range(lo, hi + 1):
                if p not in seen:
                    seen.add(p)
                    ports.append(p)
        elif part.isdigit():
            p = int(part)
            if p not in seen:
                seen.add(p)
                ports.append(p)
    return ports


def expand_cidr(cidr, max_hosts=512):
    """展开 CIDR 为 IP 列表；超过上限返回 (列表, True) 表示被截断。"""
    cidr = str(cidr).strip()
    try:
        net = ipaddress.IPv4Network(cidr, strict=False)
    except ValueError:
        return [], False
    # 组播地址没有网络地址/广播地址之分，必须全量遍历（含 .0 和 .255）
    hosts = [str(h) for h in net]
    if len(hosts) > max_hosts:
        return hosts[:max_hosts], True
    return hosts, False


def is_ts(data):
    """校验是否为 MPEG-TS：数据以 0x47 开头，且连续多个 188 字节包同步字节正确。"""
    if not data or len(data) < TS_PACKET_SIZE * 3:
        return False
    # 允许前面有一两个字节的偏移，找第一个 0x47
    start = -1
    for i in range(min(8, len(data))):
        if data[i] == TS_SYNC_BYTE:
            start = i
            break
    if start < 0:
        return False
    # 连续校验至少 3 个包
    packets = min(3, (len(data) - start) // TS_PACKET_SIZE)
    for n in range(packets):
        if data[start + n * TS_PACKET_SIZE] != TS_SYNC_BYTE:
            return False
    return True


_gate_lock = threading.Lock()
_last_request_ts = [0.0]


def _wait_slot(interval):
    """全局请求闸门：相邻两次 HTTP 请求发起至少间隔 interval 秒。
    多线程共享，锁内 sleep 串行化发起动作，避免瞬间冲击 udpxy。
    """
    if interval <= 0:
        return
    with _gate_lock:
        wait = _last_request_ts[0] + interval - time.time()
        if wait > 0:
            time.sleep(wait)
        _last_request_ts[0] = time.time()


def probe_one(udpxy, ip, port, timeout=None, interval=None):
    """探测单个 ip:port。返回 (ok, status, reason, duration)。"""
    if timeout is None:
        timeout = UHD_TIMEOUT if UHD_PORT_RANGE[0] <= port <= UHD_PORT_RANGE[1] else PROBE_TIMEOUT
    if interval is None:
        interval = PROBE_INTERVAL
    url = 'http://%s/rtp/%s:%d' % (udpxy, ip, port)
    _wait_slot(interval)
    t0 = time.time()
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
    data = bytearray()
    try:
        resp = urllib.request.urlopen(req, timeout=timeout)
        status_code = resp.getcode()
        if status_code != 200:
            return False, 'http_%d' % status_code, 'HTTP %d' % status_code, time.time() - t0
        while len(data) < PROBE_READ_BYTES:
            chunk = resp.read(min(4096, PROBE_READ_BYTES - len(data)))
            if not chunk:
                break
            data.extend(chunk)
        resp.close()
        if is_ts(bytes(data[:PROBE_READ_BYTES])):
            return True, 'ok', 'TS 有效', time.time() - t0
        return False, 'invalid_stream', '非 TS 数据(%d字节)' % len(data), time.time() - t0
    except urllib.error.HTTPError as e:
        code = e.code
        return False, ('http_503' if code == 503 else 'http_%d' % code), 'HTTP %d' % code, time.time() - t0
    except socket.timeout:
        return False, 'timeout', '读超时', time.time() - t0
    except Exception as e:
        return False, 'error', '%s: %s' % (type(e).__name__, str(e)[:60]), time.time() - t0


def load_channels(path):
    """加载频道表，返回 {(ip, port): (name, group, epg)}。"""
    import json
    mapping = {}
    try:
        with open(path, encoding='utf-8') as f:
            doc = json.load(f)
        for ch in doc.get('channels', []):
            key = (ch.get('ip'), int(ch.get('port', 0)))
            mapping[key] = (ch.get('name', ''), ch.get('group', ''), ch.get('epg', ''))
    except Exception:
        pass
    return mapping


def build_targets(ips, ports, channel_map=None):
    """生成探测目标 (ip, port)，按已知频道优先排序。"""
    targets = []
    for ip in ips:
        for port in ports:
            targets.append((ip, port))
    if channel_map:
        def priority(t):
            return 0 if t in channel_map else 1
        targets.sort(key=priority)
    return targets


def rule_targets(seg_prefix, max_octet=254):
    """按端口规律为某段生成精准探测目标 [(ip, port), ...]。
    seg_prefix 如 '239.69.2'；末位 1~max_octet × 该段偏移集合。
    未知段返回空列表。
    """
    offsets = SEG_PORT_RULES.get(seg_prefix)
    if not offsets:
        return []
    targets = []
    for last in range(1, max_octet + 1):
        for off in offsets:
            targets.append(('%s.%d' % (seg_prefix, last), 6 * last + off))
    return targets


def scan(udpxy, targets, channel_map, workers=2, stop_event=None,
         progress_cb=None, result_cb=None, known_uhd_ports=None,
         interval=None, timeout=None):
    """
    并发扫描。回调都在工作线程内调用，GUI 侧需用信号槽转发。
    stop_event: threading.Event，置位后尽快停止（已发出的请求等其超时）。
    interval: 相邻请求最小间隔（秒），None 用 PROBE_INTERVAL。
    timeout: 单次探测读超时（秒），None 用 PROBE_TIMEOUT/UHD_TIMEOUT。
    """
    results = []
    total = len(targets)
    done = 0
    consecutive_503 = 0

    def work(item):
        ip, port = item
        ok, status, reason, dur = probe_one(udpxy, ip, port,
                                            timeout=timeout, interval=interval)
        r = ProbeResult(ip, port)
        r.ok = ok
        r.status = status
        r.reason = reason
        r.duration = dur
        r.kind = 'uhd' if (UHD_PORT_RANGE[0] <= port <= UHD_PORT_RANGE[1]) else 'normal'
        if channel_map and (ip, port) in channel_map:
            r.channel, r.group, _ = channel_map[(ip, port)]
        else:
            r.channel = '未知频道 %s:%d' % (ip, port)
            r.group = '新发现'
        return r, status

    with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        futures = {ex.submit(work, t): t for t in targets}
        for fut in as_completed(futures):
            if stop_event is not None and stop_event.is_set():
                fut.cancel()
                continue
            r, status = fut.result()
            results.append(r)
            done += 1
            # 503 退避：连续 503 时短暂休眠，降低 udpxy 压力
            if status == 'http_503':
                consecutive_503 += 1
                if consecutive_503 >= 3:
                    time.sleep(min(2.0, 0.3 * consecutive_503))
            else:
                consecutive_503 = 0
            if result_cb:
                result_cb(r)
            if progress_cb:
                progress_cb(done, total)
    return results


def export_m3u(path, results, udpxy, only_ok=True):
    """导出 M3U：#EXTINF + http://udpxy/rtp/ip:port。"""
    lines = ['#EXTM3U']
    n = 0
    for r in results:
        if only_ok and not r.ok:
            continue
        lines.append('#EXTINF:-1,%s' % r.channel)
        lines.append(r.playback_url(udpxy))
        n += 1
    with open(path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')
    return n


def export_txt(path, results, udpxy, only_ok=True):
    """导出 TXT：频道名<TAB>播放URL。"""
    lines = []
    n = 0
    for r in results:
        if only_ok and not r.ok:
            continue
        lines.append('%s\t%s' % (r.channel, r.playback_url(udpxy)))
        n += 1
    with open(path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')
    return n


def export_pure(path, results, only_ok=True):
    """导出纯组播列表：rtp://ip:port。"""
    lines = []
    n = 0
    for r in results:
        if only_ok and not r.ok:
            continue
        lines.append(r.raw_url())
        n += 1
    with open(path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')
    return n
