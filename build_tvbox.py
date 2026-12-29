#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TVBox 配置自动构建器（点播 CMS 直连 + 直播 m3u）
=============================================
在 GitHub Actions 上定时运行：
  ① 拉取社区源目录 → 逐个实测「真的能搜到结果」→ 生成 sites（type 1 CMS 直连）
  ② 合并直播源 → lives（type 0 m3u 播放列表）
  ③ 合成一份 TVBox / 影视仓可直接订阅的 config JSON。

格式口径（CatVod / TVBox 约定）：
  · type 1 = CMS 直连：api 直接填苹果 CMS provide/vod 接口，不需要 jar；
  · type 3 = jar / 爬虫（csp_* / .js / .jar）：需要客户端自带 Spider 引擎，
    本脚本不产出这类条目。
点播源只保留「真的能搜到结果」的，而不是「接口活着」的——
采集站会关掉 ac=videolist 搜索接口防滥用，只看存活会误判。
"""
import json
import os
import re
import ssl
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36")

TIMEOUT = int(os.environ.get("PROBE_TIMEOUT", "12"))
KEY = os.environ.get("PROBE_KEY", "流浪地球2")
WORKERS = int(os.environ.get("PROBE_WORKERS", "16"))
OUT = os.environ.get("OUT_FILE", "config.json")
# "1" = 直接剔除成人源；默认 "0" = 保留（公开仓库建议设 1）
FILTER_ADULT = os.environ.get("FILTER_ADULT", "0") == "1"

# ─────────────────── 点播源（Apple CMS 采集站）───────────────────
# 社区源目录：多路合并，由 Actions 每天定时拉取（定期收集 → 自动更新）
# 支持 4 种 JSON 形状：data / resources / api_site / sources，见 load_candidates
CATALOGS = [
    ("mylazily", "https://mylazily.github.io/ziyuanzhan/data/online.json"),
    ("zhongqiuqiu53", "https://zhongqiuqiu53-coder.github.io/ziyuanzhan/data/online.json"),
    ("decotv", "https://raw.githubusercontent.com/603711936/decotv-subscription/main/merged_config.json"),
    ("rss1126", "https://raw.githubusercontent.com/rss1126/libretv-sources/main/libretv-sources.json"),
    ("haojun", "https://raw.githubusercontent.com/haojun19980728-prog/libretv-source-list/main/libretv-sources.json"),
    ("ljfbin", "https://raw.githubusercontent.com/ljfbin2/tv-sources/main/sources.json"),
]

FALLBACK = [
    ("暴风", "https://bfzyapi.com/api.php/provide/vod/"),
    ("非凡", "https://ffzy5.tv/api.php/provide/vod/"),
    ("极速", "https://jszyapi.com/api.php/provide/vod/"),
    ("虎牙", "https://huyazy.net/api.php/provide/vod/"),
    ("豪华", "https://haohuazy.com/api.php/provide/vod/"),
    ("金鹰", "https://jyzyapi.com/provide/vod/"),
    ("360", "https://360zy.com/api.php/provide/vod/"),
    ("猫眼", "https://api.maoyanapi.top/api.php/provide/vod"),
    ("速播", "https://subocj.com/api.php/provide/vod/"),
    ("光速", "https://api.guangsuapi.com/api.php/provide/vod/"),
]

# 强成人词：只放「基本只出现在成人站」的词，避免误伤综合站
ADULT_WORDS = [
    "🔞", "成人", "福利", "麻豆", "黑料", "桃花", "黄色仓库", "souav", "xxav",
    "xingba", "杏吧", "湿乐园", "番号", "fhapi", "av资源", "搜av", "色猫",
    "老色", "danaizi", "大X子", "情色", "里番", "无码", "swag", "91porn",
    "美少女", "白嫖", "水机", "香X儿", "黄av", "xiaojizy",
]

NAME_SUFFIX = re.compile(r"(资源站|采集站|资源|影视站|影视)$")
# 名字里的成人标记前缀（decotv 目录爱加 🔞），判定前先洗掉：
ADULT_MARK = re.compile(r"🔞|\[18\+\]|\(18\+\)|18\+")

# ─────────────────── 直播源（IPTV / M3U）───────────────────
# (显示名, M3U 地址) —— 国内源优先
LIVE_SOURCES = [
    ("Guovin 自动测速", "https://raw.githubusercontent.com/Guovin/iptv-api/gd/output/result.m3u"),
    ("best-fan 全部", "https://raw.githubusercontent.com/best-fan/iptv-sources/main/cn_all.m3u8"),
    ("suxuang 典藏版", "https://raw.githubusercontent.com/suxuang/myIPTV/main/ipv4.m3u"),
    ("YanG-1989 聚合", "https://raw.githubusercontent.com/YanG-1989/m3u/main/Gather.m3u"),
    ("akiralereal 自托管", "https://raw.githubusercontent.com/akiralereal/iptv/main/IPTV.m3u"),
    # iptv-org 兜底（GitHub Pages，国内直连可达，不分时段）
    ("iptv-org 中文", "https://iptv-org.github.io/iptv/languages/zho.m3u"),
]

# raw 源在国内拉不动时走镜像兜底；Actions 在海外直连即可（第一顺位就是直连）
LIVE_MIRRORS = ["https://ghproxy.net/", "https://gh-proxy.com/"]
LIVE_EPG = os.environ.get("LIVE_EPG", "http://epg.51zmt.top:8000/e.xml")
SKIP_LIVE = os.environ.get("SKIP_LIVE", "0") == "1"


def fetch(url, timeout=TIMEOUT, limit=600_000):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Accept": "application/json, text/plain, */*"})
    with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
        return r.read(limit).decode("utf-8", "ignore")


def looks_adult(*parts):
    blob = " ".join(p or "" for p in parts).lower()
    return any(w.lower() in blob for w in ADULT_WORDS)


def is_cms_api(api):
    """Apple CMS 点播接口的各种形态"""
    return any(k in api for k in (
        "api.php/provide/vod", "provide/vod", "api/json.php",
        "inc/api.php", "inc/apijson.php", "apijson_vod.php"))


def clean_name(name):
    return NAME_SUFFIX.sub("", name.strip()) or name.strip()


def fetch_catalog(url, timeout=25):
    """拉源目录：直连优先，失败依次走镜像（国内环境 raw 不可达时）"""
    last = None
    for prefix in [""] + LIVE_MIRRORS:
        try:
            body = fetch(prefix + url, timeout=timeout, limit=2_000_000)
            json.loads(body)          # 必须是 JSON，否则换镜像
            return body
        except Exception as e:
            last = e
    raise last if last else RuntimeError("目录拉取失败")


def api_key(s):
    """源归一化 key：去 scheme / 尾斜杠 / query，用于去重与片库量匹配"""
    u = s["url"].split("?")[0].rstrip("/")
    return re.sub(r"^http(s)?://", "", u).lower()


LIB_TIMEOUT = int(os.environ.get("LIB_TIMEOUT", "10"))
LIB_WORKERS = int(os.environ.get("LIB_WORKERS", "8"))


def measure_library(sources):
    """并发拿每个源的片库总量（ac=videolist 的 total），失败记 0。
    用途：把片库大的源排前面；测不到不影响功能，只影响排序。"""
    def one(s):
        base = s["url"]
        sep = "&" if "?" in base else "?"
        full = base + sep + "ac=videolist&pg=1"
        try:
            req = urllib.request.Request(full, headers={
                "User-Agent": UA,
                "Accept": "application/json, text/plain, */*",
            })
            with urllib.request.urlopen(req, timeout=LIB_TIMEOUT, context=CTX) as r:
                raw = r.read(200_000).decode("utf-8", "ignore")
            if not raw.strip():
                return (api_key(s), 0)
            d = json.loads(raw)
            total = d.get("total")
            if total is None and d.get("pagecount"):
                total = int(d["pagecount"]) * int(d.get("limit") or 20)
            return (api_key(s), int(total) if total else 0)
        except Exception:
            return (api_key(s), 0)

    lib = {}
    if not sources:
        return lib
    with ThreadPoolExecutor(max_workers=LIB_WORKERS) as ex:
        for f in as_completed([ex.submit(one, s) for s in sources]):
            k, n = f.result()
            lib[k] = n
    got = sum(1 for v in lib.values() if v > 0)
    print(f"  片库量: {got}/{len(sources)} 个源拿到总数", file=sys.stderr)
    return lib


def load_candidates():
    """返回 [(name, api, is_adult)]
    多目录合并（data / resources / api_site / sources 四种形状都认），
    末尾用 FALLBACK 兜底，按 API 地址去重。"""
    seen, cand = set(), []

    def add(name, api, desc="", tags=None):
        api = (api or "").strip()
        if not api or api in seen or not is_cms_api(api):
            return
        tags = tags or []
        plain = ADULT_MARK.sub("", name or "").strip()
        adult = ("成人" in " ".join(tags)) or looks_adult(plain, desc, api)
        if FILTER_ADULT and adult:
            return
        seen.add(api)
        cand.append((clean_name(plain or name), api, adult))

    for label, url in CATALOGS:
        n0 = len(cand)
        try:
            data = json.loads(fetch_catalog(url))
        except Exception as e:
            print(f"[目录] {label} 拉取失败: {type(e).__name__}", file=sys.stderr)
            continue
        rows = data.get("data") or data.get("resources") or []
        if isinstance(rows, dict):
            rows = list(rows.values())
        for it in rows:
            if isinstance(it, dict):
                add(it.get("name") or "",
                    it.get("api") or it.get("url") or "",
                    it.get("description") or it.get("detail") or "",
                    it.get("tags") or [])
        for k, v in (data.get("api_site") or {}).items():
            if isinstance(v, dict):
                add(v.get("name") or k,
                    v.get("api") or v.get("url") or "",
                    v.get("detail") or "")
        for s in data.get("sources") or []:
            if isinstance(s, dict):
                add(s.get("name") or "", s.get("url") or "", "")
        print(f"[目录] {label}: +{len(cand) - n0} 个 → 累计 {len(cand)}",
              file=sys.stderr)

    for n, u in FALLBACK:
        add(n, u)
    return cand


# 探测关键词：正片站搜「流浪地球2」；成人站几乎搜不到正片，用 test 兜底
PROBE_KEYS = [KEY, "test"]


def probe(item):
    """返回 (name, api, is_adult, status, hits, note)；status: ok/nosearch/dead"""
    name, api, adult = item
    base = api.split("?")[0]
    referer = f"https://{base.split('//')[1].split('/')[0]}/"
    t0 = time.time()
    status, hits, used = "dead", 0, ""
    for k in PROBE_KEYS:
        url = f"{base}?ac=videolist&wd={urllib.parse.quote(k)}"
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": UA,
                "Accept": "application/json, text/plain, */*",
                "Referer": referer,
            })
            with urllib.request.urlopen(req, timeout=TIMEOUT, context=CTX) as r:
                body = r.read(400_000).decode("utf-8", "ignore")
        except Exception:
            continue
        try:
            data = json.loads(body)
        except ValueError:
            if "暂不支持" in body or "不支持搜索" in body:
                status = "nosearch"
            continue
        lst = data.get("list") or []
        if lst:
            status, hits, used = "ok", len(lst), k
            break
        status = "nosearch"
    dt = round(time.time() - t0, 2)
    note = used if status == "ok" else dt
    return name, api, adult, status, hits, f"{dt}s/{note}"


def main():
    cand = load_candidates()
    mode = "开（直接剔除）" if FILTER_ADULT else "关（保留并标记）"
    print(f"候选源: {len(cand)} 个 | 成人源过滤: {mode} | "
          f"并发 {WORKERS} …", file=sys.stderr)
    alive = []
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        futs = {ex.submit(probe, it): it for it in cand}
        for f in as_completed(futs):
            name, api, adult, status, hits, note = f.result()
            mark = {"ok": "OK  ", "nosearch": "NOSRCH", "dead": "DEAD "}[status]
            print(f"  [{mark}] {name:<14}{hits:>3} 条  {note}  {api}",
                  file=sys.stderr)
            if status == "ok":
                alive.append({"name": name, "url": api, "isAdult": bool(adult)})

    # 归一化去重：http/https、尾斜杠、query 不同但实为同一接口的只留第一个
    seen_k, uniq = set(), []
    for s in alive:
        k = api_key(s)
        if k in seen_k:
            continue
        seen_k.add(k)
        uniq.append(s)
    alive = uniq

    # 片库量排序：片库大的靠前；成人源与测不到量的排后面
    lib = measure_library(alive)
    alive.sort(key=lambda s: (s["isAdult"], -lib.get(api_key(s), 0), s["name"]))

    # ── 组装 TVBox sites（type 1 = CMS 直连）──
    sites, used_keys = [], set()
    for i, s in enumerate(alive):
        slug = re.sub(r"[^a-zA-Z0-9]+", "_", api_key(s)).strip("_") or f"site{i+1}"
        key = f"cms_{slug}"
        n = 2
        while key in used_keys:
            key = f"cms_{slug}_{n}"
            n += 1
        used_keys.add(key)
        sites.append({
            "key": key,
            "name": s["name"],
            "type": 1,
            "api": s["url"],
            "searchable": 1,
            "quickSearch": 1,
            "filterable": 1,
        })

    # ── 组装 TVBox lives（type 0 = m3u 播放列表）──
    lives = []
    if not SKIP_LIVE:
        for label, url in LIVE_SOURCES:
            lives.append({
                "name": label,
                "type": 0,
                "url": url,
                "epg": LIVE_EPG,
            })

    out = {
        "spider": "",
        "sites": sites,
        "lives": lives,
        "parses": [],
        "flags": [],
        "rules": [],
        "ads": [],
    }
    with open(OUT, "w", encoding="utf-8") as fp:
        json.dump(out, fp, ensure_ascii=False, indent=2)

    n_adult = sum(1 for s in alive if s["isAdult"])
    print(f"\n点播站点 sites {len(sites)}/{len(cand)}（isAdult {n_adult} 个）"
          f" | 直播源 lives {len(lives)} 个"
          f"  ->  已写入 {OUT}", file=sys.stderr)
    return 0 if sites else 1


if __name__ == "__main__":
    sys.exit(main())
