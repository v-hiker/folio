"""EXIF & video GPS extraction + built-in offline reverse city geocoder."""

import math
import os
import re
import struct
from typing import Any

from PIL import Image

from .livephoto import register_heif

register_heif()

_ISO6709_RE = re.compile(rb"([+-]\d{1,2}(?:\.\d+)?)([+-]\d{1,3}(?:\.\d+)?)(?:[+-]\d+(?:\.\d+)?)?/")

# Built-in offline city gazetteer: (city, country, lat, lon)
_CITIES: tuple[tuple[str, str, float, float], ...] = (
    # China - Municipalities & Capitals
    ("北京", "中国", 39.9042, 116.4074),
    ("上海", "中国", 31.2304, 121.4737),
    ("天津", "中国", 39.0842, 117.2010),
    ("重庆", "中国", 29.5630, 106.5516),
    ("香港", "中国", 22.3193, 114.1694),
    ("澳门", "中国", 22.1987, 113.5439),
    ("台北", "中国", 25.0330, 121.5654),
    ("高雄", "中国", 22.6273, 120.3014),
    ("台中", "中国", 24.1477, 120.6736),
    # East China
    ("杭州", "中国", 30.2741, 120.1551),
    ("宁波", "中国", 29.8683, 121.5440),
    ("温州", "中国", 27.9938, 120.6994),
    ("嘉兴", "中国", 30.7468, 120.7555),
    ("湖州", "中国", 30.8943, 120.0868),
    ("绍兴", "中国", 30.0303, 120.5802),
    ("金华", "中国", 29.0791, 119.6474),
    ("台州", "中国", 28.6564, 121.4208),
    ("舟山", "中国", 29.9855, 122.2072),
    ("丽水", "中国", 28.4676, 119.9228),
    ("南京", "中国", 32.0603, 118.7969),
    ("苏州", "中国", 31.2990, 120.5853),
    ("无锡", "中国", 31.4912, 120.3119),
    ("常州", "中国", 31.8112, 119.9741),
    ("南通", "中国", 31.9802, 120.8943),
    ("扬州", "中国", 32.3942, 119.4129),
    ("镇江", "中国", 32.1878, 119.4258),
    ("徐州", "中国", 34.2058, 117.2841),
    ("连云港", "中国", 34.5967, 119.2216),
    ("盐城", "中国", 33.3474, 120.1636),
    ("合肥", "中国", 31.8206, 117.2272),
    ("黄山", "中国", 29.7147, 118.3375),
    ("芜湖", "中国", 31.3529, 118.4329),
    ("福州", "中国", 26.0745, 119.2965),
    ("厦门", "中国", 24.4798, 118.0894),
    ("泉州", "中国", 24.8741, 118.6757),
    ("漳州", "中国", 24.5130, 117.6471),
    ("南昌", "中国", 28.6829, 115.8582),
    ("九江", "中国", 29.7051, 116.0019),
    ("景德镇", "中国", 29.2688, 117.1784),
    ("济南", "中国", 36.6512, 117.1201),
    ("青岛", "中国", 36.0671, 120.3826),
    ("烟台", "中国", 37.4638, 121.4479),
    ("威海", "中国", 37.5131, 122.1204),
    ("潍坊", "中国", 36.7067, 119.1618),
    ("济宁", "中国", 35.4149, 116.5871),
    ("泰安", "中国", 36.2003, 117.0876),
    # South China
    ("广州", "中国", 23.1291, 113.2644),
    ("深圳", "中国", 22.5431, 114.0579),
    ("珠海", "中国", 22.2710, 113.5767),
    ("佛山", "中国", 23.0215, 113.1214),
    ("东莞", "中国", 23.0207, 113.7518),
    ("中山", "中国", 22.5176, 113.3928),
    ("惠州", "中国", 23.1118, 114.4162),
    ("江门", "中国", 22.5787, 113.0819),
    ("汕头", "中国", 23.3541, 116.6820),
    ("湛江", "中国", 21.2707, 110.3594),
    ("南宁", "中国", 22.8170, 108.3665),
    ("桂林", "中国", 25.2736, 110.2900),
    ("北海", "中国", 21.4812, 109.1199),
    ("柳州", "中国", 24.3264, 109.4281),
    ("海口", "中国", 20.0440, 110.1983),
    ("三亚", "中国", 18.2528, 109.5119),
    # Central & North China
    ("武汉", "中国", 30.5928, 114.3055),
    ("宜昌", "中国", 30.6920, 111.2865),
    ("襄阳", "中国", 32.0090, 112.1224),
    ("长沙", "中国", 28.2282, 112.9388),
    ("张家界", "中国", 29.1171, 110.4792),
    ("郑州", "中国", 34.7466, 113.6253),
    ("洛阳", "中国", 34.6197, 112.4540),
    ("开封", "中国", 34.7971, 114.3076),
    ("石家庄", "中国", 38.0428, 114.5149),
    ("保定", "中国", 38.8740, 115.4646),
    ("秦皇岛", "中国", 39.9354, 119.5996),
    ("唐山", "中国", 39.6309, 118.1802),
    ("太原", "中国", 37.8706, 112.5489),
    ("大同", "中国", 40.0768, 113.3001),
    ("呼和浩特", "中国", 40.8426, 111.7492),
    ("包头", "中国", 40.6574, 109.8404),
    # Northeast China
    ("沈阳", "中国", 41.8057, 123.4315),
    ("大连", "中国", 38.9140, 121.6147),
    ("长春", "中国", 43.8171, 125.3235),
    ("吉林", "中国", 43.8379, 126.5496),
    ("哈尔滨", "中国", 45.8038, 126.5350),
    ("齐齐哈尔", "中国", 47.3543, 123.9182),
    # Southwest & Northwest China
    ("成都", "中国", 30.5728, 104.0668),
    ("绵阳", "中国", 31.4675, 104.6791),
    ("九寨沟", "中国", 33.2600, 103.9186),
    ("乐山", "中国", 29.5521, 103.7656),
    ("贵阳", "中国", 26.6470, 106.6302),
    ("昆明", "中国", 24.8801, 102.8329),
    ("丽江", "中国", 26.8550, 100.2278),
    ("大理", "中国", 25.6065, 100.2676),
    ("西双版纳", "中国", 22.0089, 100.7974),
    ("香格里拉", "中国", 27.8269, 99.7060),
    ("拉萨", "中国", 29.6525, 91.1721),
    ("林芝", "中国", 29.6491, 94.3615),
    ("西安", "中国", 34.3416, 108.9398),
    ("延安", "中国", 36.5854, 109.4898),
    ("兰州", "中国", 36.0611, 103.8343),
    ("敦煌", "中国", 40.1421, 94.6620),
    ("西宁", "中国", 36.6171, 101.7782),
    ("银川", "中国", 38.4872, 106.2309),
    ("乌鲁木齐", "中国", 43.8256, 87.6168),
    ("喀什", "中国", 39.4677, 75.9898),
    ("伊宁", "中国", 43.9169, 81.3241),
    # International - Asia
    ("东京", "日本", 35.6762, 139.6503),
    ("横滨", "日本", 35.4437, 139.6380),
    ("大阪", "日本", 34.6937, 135.5023),
    ("京都", "日本", 35.0116, 135.7681),
    ("神户", "日本", 34.6901, 135.1955),
    ("名古屋", "日本", 35.1815, 136.9066),
    ("札幌", "日本", 43.0618, 141.3545),
    ("福冈", "日本", 33.5902, 130.4017),
    ("那霸", "日本", 26.2124, 127.6809),
    ("首尔", "韩国", 37.5665, 126.9780),
    ("釜山", "韩国", 35.1796, 129.0756),
    ("济州", "韩国", 33.4996, 126.5312),
    ("新加坡", "新加坡", 1.3521, 103.8198),
    ("吉隆坡", "马来西亚", 3.1390, 101.6869),
    ("曼谷", "泰国", 13.7563, 100.5018),
    ("清迈", "泰国", 18.7883, 98.9853),
    ("普吉", "泰国", 7.8804, 98.3923),
    ("河内", "越南", 21.0278, 105.8342),
    ("胡志明市", "越南", 10.8231, 106.6297),
    ("马尼拉", "菲律宾", 14.5995, 120.9842),
    ("雅加达", "印度尼西亚", -6.2088, 106.8456),
    ("巴厘岛", "印度尼西亚", -8.4095, 115.1889),
    ("迪拜", "阿联酋", 25.2048, 55.2708),
    ("新德里", "印度", 28.6139, 77.2090),
    ("孟买", "印度", 19.0760, 72.8777),
    ("伊斯坦布尔", "土耳其", 41.0082, 28.9784),
    # International - Europe
    ("伦敦", "英国", 51.5074, -0.1278),
    ("爱丁堡", "英国", 55.9533, -3.1883),
    ("巴黎", "法国", 48.8566, 2.3522),
    ("尼斯", "法国", 43.7102, 7.2620),
    ("柏林", "德国", 52.5200, 13.4050),
    ("慕尼黑", "德国", 48.1351, 11.5820),
    ("法兰克福", "德国", 50.1109, 8.6821),
    ("罗马", "意大利", 41.9028, 12.4964),
    ("米兰", "意大利", 45.4642, 9.1900),
    ("威尼斯", "意大利", 45.4408, 12.3155),
    ("佛罗伦萨", "意大利", 43.7696, 11.2558),
    ("马德里", "西班牙", 40.4168, -3.7038),
    ("巴塞罗那", "西班牙", 41.3851, 2.1734),
    ("阿姆斯特丹", "荷兰", 52.3676, 4.9041),
    ("苏黎世", "瑞士", 47.3769, 8.5417),
    ("日内瓦", "瑞士", 46.2044, 6.1432),
    ("维也纳", "奥地利", 48.2082, 16.3738),
    ("布拉格", "捷克", 50.0755, 14.4378),
    ("雅典", "希腊", 37.9838, 23.7275),
    ("莫斯科", "俄罗斯", 55.7558, 37.6173),
    ("圣彼得堡", "俄罗斯", 59.9343, 30.3351),
    ("雷克雅未克", "冰岛", 64.1466, -21.9426),
    # International - Americas & Oceania & Africa
    ("纽约", "美国", 40.7128, -74.0060),
    ("洛杉矶", "美国", 34.0522, -118.2437),
    ("旧金山", "美国", 37.7749, -122.4194),
    ("西雅图", "美国", 47.6062, -122.3321),
    ("芝加哥", "美国", 41.8781, -87.6298),
    ("波士顿", "美国", 42.3601, -71.0589),
    ("华盛顿", "美国", 38.9072, -77.0369),
    ("拉斯维加斯", "美国", 36.1699, -115.1398),
    ("檀香山", "美国", 21.3069, -157.8583),
    ("多伦多", "加拿大", 43.6532, -79.3832),
    ("温哥华", "加拿大", 49.2827, -123.1207),
    ("蒙特利尔", "加拿大", 45.5017, -73.5673),
    ("墨西哥城", "墨西哥", 19.4326, -99.1332),
    ("里约热内卢", "巴西", -22.9068, -43.1729),
    ("圣保罗", "巴西", -23.5505, -46.6333),
    ("布宜诺斯艾利斯", "阿根廷", -34.6037, -58.3816),
    ("悉尼", "澳大利亚", -33.8688, 151.2093),
    ("墨尔本", "澳大利亚", -37.8136, 144.9631),
    ("奥克兰", "新西兰", -36.8485, 174.7633),
    ("皇后镇", "新西兰", -45.0312, 168.6626),
    ("开罗", "埃及", 30.0444, 31.2357),
    ("开普敦", "南非", -33.9249, 18.4241),
)


def _to_float(val: Any) -> float | None:
    if val is None:
        return None
    if isinstance(val, (int, float)):
        f = float(val)
        return None if (math.isnan(f) or math.isinf(f)) else f
    if isinstance(val, (tuple, list)) and len(val) == 2:
        num = _to_float(val[0])
        den = _to_float(val[1])
        if num is None or den is None or den == 0:
            return None
        return num / den
    try:
        f = float(val)
        return None if (math.isnan(f) or math.isinf(f)) else f
    except Exception:
        return None


def _dms_to_deg(dms: Any, ref: Any) -> float | None:
    if isinstance(dms, (int, float)):
        deg = _to_float(dms)
    elif isinstance(dms, (tuple, list)) and len(dms) >= 3:
        d = _to_float(dms[0])
        m = _to_float(dms[1])
        s = _to_float(dms[2])
        if d is None or m is None or s is None:
            return None
        deg = d + m / 60.0 + s / 3600.0
    else:
        return None
    if deg is None:
        return None
    ref_s = str(ref or "").strip().upper()
    if ref_s in ("S", "W", "B'S'", "B'W'"):
        deg = -abs(deg)
    elif isinstance(ref, bytes):
        if ref.strip().upper() in (b"S", b"W"):
            deg = -abs(deg)
    return deg


def _valid_lat_lon(lat: float | None, lon: float | None) -> tuple[float | None, float | None]:
    if lat is None or lon is None:
        return None, None
    if math.isnan(lat) or math.isnan(lon) or math.isinf(lat) or math.isinf(lon):
        return None, None
    if abs(lat) > 90.0 or abs(lon) > 180.0:
        return None, None
    if abs(lat) < 1e-6 and abs(lon) < 1e-6:
        return None, None
    return round(float(lat), 6), round(float(lon), 6)


_NO_EXIF_EXTS = {".gif", ".bmp"}


def _tiff_has_gps_ifd(tiff: bytes) -> bool:
    """Inspect TIFF IFD0 tags inside EXIF APP1; return False only when IFD0 completes without 0x8825."""
    if len(tiff) < 8:
        return True
    endian = tiff[:2]
    if endian == b"II":
        bo = "<"
    elif endian == b"MM":
        bo = ">"
    else:
        return True
    magic, ifd0_off = struct.unpack_from(bo + "HI", tiff, 2)
    if magic != 42 or ifd0_off + 2 > len(tiff):
        return True
    count = struct.unpack_from(bo + "H", tiff, ifd0_off)[0]
    if count > 512:
        return True
    need_end = ifd0_off + 2 + count * 12
    for i in range(count):
        ent_off = ifd0_off + 2 + i * 12
        if ent_off + 2 > len(tiff):
            return True
        if struct.unpack_from(bo + "H", tiff, ent_off)[0] == 0x8825:
            return True
    return need_end > len(tiff)


def _jpeg_has_gps_candidate(abs_path: str) -> bool:
    """Walk JPEG markers in 64KB chunks; skip Pillow entirely if no EXIF GPS IFD (0x8825) exists."""
    try:
        with open(abs_path, "rb") as f:
            base_off = 0
            head = f.read(65536)
            n = len(head)
            if n < 4 or head[:2] != b"\xff\xd8":
                return True
            pos = 2
            for _ in range(256):
                if pos >= n:
                    base_off += pos
                    f.seek(base_off)
                    head = f.read(65536)
                    n = len(head)
                    pos = 0
                    if n < 2:
                        break
                if head[pos] != 0xFF:
                    return True
                while pos < n and head[pos] == 0xFF:
                    pos += 1
                if pos >= n:
                    base_off += max(0, pos - 1)
                    f.seek(base_off)
                    head = f.read(65536)
                    n = len(head)
                    pos = 0
                    if n < 2:
                        break
                    continue
                marker = head[pos]
                pos += 1
                if marker == 0xDA or marker == 0xD9:
                    return False
                if marker == 0x00 or marker == 0x01 or (0xD0 <= marker <= 0xD7):
                    continue
                if pos + 2 > n:
                    base_off += pos
                    f.seek(base_off)
                    head = f.read(65536)
                    n = len(head)
                    pos = 0
                    if n < 2:
                        return True
                seg_len = (head[pos] << 8) | head[pos + 1]
                if seg_len < 2:
                    return True
                seg_data_rel = pos + 2
                seg_end_rel = pos + seg_len
                if marker == 0xE1:
                    if seg_data_rel + 6 <= n:
                        if head[seg_data_rel : seg_data_rel + 6] == b"Exif\x00\x00":
                            return _tiff_has_gps_ifd(head[seg_data_rel + 6 : min(seg_end_rel, n)])
                    else:
                        f.seek(base_off + seg_data_rel)
                        buf = f.read(min(seg_len - 2, 65536))
                        if buf.startswith(b"Exif\x00\x00"):
                            return _tiff_has_gps_ifd(buf[6:])
                if seg_end_rel <= n:
                    pos = seg_end_rel
                else:
                    abs_next = base_off + seg_end_rel
                    if abs_next > 2_097_152:
                        return True
                    base_off = abs_next
                    f.seek(base_off)
                    head = f.read(65536)
                    n = len(head)
                    pos = 0
                    if not head:
                        break
        return False
    except OSError:
        return False


def _webp_has_exif_candidate(abs_path: str) -> bool:
    try:
        with open(abs_path, "rb") as f:
            head = f.read(32)
        if len(head) >= 21 and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
            chunk = head[12:16]
            if chunk in (b"VP8 ", b"VP8L"):
                return False
            if chunk == b"VP8X":
                return bool(head[20] & 0x08)
        return True
    except OSError:
        return False


def _png_has_exif_candidate(abs_path: str) -> bool:
    try:
        with open(abs_path, "rb") as f:
            head = f.read(65536)
            if b"eXIf" in head or b"exif" in head or b"EXIF" in head:
                return True
            if len(head) < 65536:
                return False
            f.seek(0, os.SEEK_END)
            sz = f.tell()
            if sz > 65536:
                f.seek(max(65536, sz - 32768))
                tail = f.read(sz - max(65536, sz - 32768))
                return b"eXIf" in tail or b"exif" in tail or b"EXIF" in tail
        return False
    except OSError:
        return False


def extract_gps_from_image(abs_path: str) -> tuple[float | None, float | None]:
    """Extract decimal GPS `(lat, lon)` from an image EXIF GPSInfo IFD."""
    ext = os.path.splitext(abs_path)[1].lower()
    if ext in _NO_EXIF_EXTS:
        return None, None
    if ext in (".jpg", ".jpeg"):
        if not _jpeg_has_gps_candidate(abs_path):
            return None, None
    elif ext == ".webp":
        if not _webp_has_exif_candidate(abs_path):
            return None, None
    elif ext == ".png":
        if not _png_has_exif_candidate(abs_path):
            return None, None
    try:
        with Image.open(abs_path) as im:
            exif = im.getexif()
            if not exif:
                return None, None
            gps_ifd = None
            try:
                gps_ifd = exif.get_ifd(0x8825)
            except Exception:
                gps_ifd = exif.get(0x8825)
            if not isinstance(gps_ifd, dict) or not gps_ifd:
                return None, None
            lat = _dms_to_deg(gps_ifd.get(2), gps_ifd.get(1))
            lon = _dms_to_deg(gps_ifd.get(4), gps_ifd.get(3))
            return _valid_lat_lon(lat, lon)
    except Exception:
        return None, None


def extract_gps_from_video(abs_path: str) -> tuple[float | None, float | None]:
    """Fast scan of QuickTime/MP4 atoms (head + tail) for ISO-6709 GPS coordinates."""
    try:
        chunks: list[bytes] = []
        with open(abs_path, "rb") as f:
            f.seek(0, os.SEEK_END)
            sz = f.tell()
            if sz <= 32:
                return None, None
            f.seek(0)
            chunks.append(f.read(min(sz, 65536)))
            if sz > 65536:
                off = max(65536, sz - 131072)
                f.seek(off)
                chunks.append(f.read(sz - off))
        for buf in chunks:
            if b"xyz" not in buf and b"ISO6709" not in buf and b"location" not in buf:
                continue
            for m in _ISO6709_RE.finditer(buf):
                try:
                    lat = float(m.group(1))
                    lon = float(m.group(2))
                except ValueError:
                    continue
                vlat, vlon = _valid_lat_lon(lat, lon)
                if vlat is not None and vlon is not None:
                    return vlat, vlon
        return None, None
    except Exception:
        return None, None


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2.0 * r * math.asin(min(1.0, math.sqrt(a)))


def reverse_geocode_offline(lat: float, lon: float) -> str:
    """Resolve coordinates to nearest known city within 95 km, or clean coordinate label."""
    best_dist = 99999.0
    best_label = ""
    for city, country, clat, clon in _CITIES:
        if abs(lat - clat) > 1.2 or abs(lon - clon) > 1.5:
            continue
        dist = _haversine_km(lat, lon, clat, clon)
        if dist < best_dist:
            best_dist = dist
            best_label = f"{country} · {city}"
    if best_label and best_dist <= 95.0:
        return best_label
    ns = "N" if lat >= 0 else "S"
    ew = "E" if lon >= 0 else "W"
    return f"{abs(lat):.2f}°{ns}, {abs(lon):.2f}°{ew}"


def extract_media_gps(abs_path: str, kind: str) -> tuple[float | None, float | None, str]:
    """Return `(lat, lon, location_name)` for an image or video, or `(None, None, '')`."""
    if kind == "image":
        lat, lon = extract_gps_from_image(abs_path)
    else:
        lat, lon = extract_gps_from_video(abs_path)
    if lat is None or lon is None:
        return None, None, ""
    return lat, lon, reverse_geocode_offline(lat, lon)
