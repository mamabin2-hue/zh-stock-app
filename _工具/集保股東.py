#!/usr/bin/env python3
"""集保股權分散表：每檔「股東人數」與「400 張以上大戶持股比率」的每週快照，供「三燈」的「股東少」使用。

來源（2026-12-30 實測）：
  本週：集保開放資料 https://opendata.tdcc.com.tw/getOD.ashx?id=1-5
        欄位：資料日期,證券代號,持股分級,人數,股數,占集保庫存數比例%；分級 17＝合計，12～15＝400 張以上
  歷史：集保「股權分散表查詢」https://www.tdcc.com.tw/portal/zh/smWeb/qryStock（一次一檔、保存一年、無驗證碼）
快照存 快取/tdcc/<資料日>.json：{代號: [股東人數, 大戶比率%]}。本週快照每週自開放資料取得一次；
比較週（4 週前）本機沒有才逐檔向歷史查詢補，補一次後即存檔，不再重抓。
"""
import json, os, re, time, http.cookiejar, urllib.request, urllib.parse

BASE = os.path.dirname(os.path.abspath(__file__))
DIR = os.path.join(BASE, "快取", "tdcc")
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
QRY = "https://www.tdcc.com.tw/portal/zh/smWeb/qryStock"
WEEKS_BACK = 4

def _log(*a): print(time.strftime("%H:%M:%S"), "[集保]", *a, flush=True)

def _load(d):
    p = os.path.join(DIR, d + ".json")
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else None

def _save(d, obj):
    os.makedirs(DIR, exist_ok=True)
    tmp = os.path.join(DIR, d + ".json.tmp")
    with open(tmp, "w", encoding="utf-8") as f: json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, os.path.join(DIR, d + ".json"))

def latest_open():
    """抓開放資料（本週全市場）→ (資料日, {代號: [人數, 大戶%]})。"""
    req = urllib.request.Request("https://opendata.tdcc.com.tw/getOD.ashx?id=1-5", headers={"User-Agent": UA})
    txt = urllib.request.urlopen(req, timeout=120).read().decode("utf-8-sig", "replace")
    out, ds = {}, None
    for line in txt.splitlines()[1:]:
        p = line.split(",")
        if len(p) < 6: continue
        ds = p[0].strip(); c = p[1].strip(); lv = int(p[2])
        r = out.setdefault(c, [None, 0.0])
        if lv == 17: r[0] = int(p[3])
        elif 12 <= lv <= 15: r[1] = round(r[1] + float(p[5]), 2)
    return ds, {c: v for c, v in out.items() if v[0]}

class Hist:
    def __init__(self):
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.op.addheaders = [("User-Agent", UA)]
        self.refresh()
    def refresh(self):
        h = self.op.open(QRY, timeout=40).read().decode("utf-8", "replace")
        self.token = re.search(r'name="SYNCHRONIZER_TOKEN" value="([^"]+)"', h).group(1)
        self.dates = re.findall(r'<option value="(\d{8})"', h)
    def one(self, code, ds):
        data = urllib.parse.urlencode({"SYNCHRONIZER_TOKEN": self.token, "SYNCHRONIZER_URI": "/portal/zh/smWeb/qryStock",
                                       "method": "submit", "firDate": self.dates[0], "scaDate": ds, "sqlMethod": "StockNo",
                                       "stockNo": code, "stockName": ""}).encode()
        h = self.op.open(QRY, data, timeout=40).read().decode("utf-8", "replace")
        m = re.search(r'name="SYNCHRONIZER_TOKEN" value="([^"]+)"', h)
        if m: self.token = m.group(1)
        t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", h))
        tot = re.search(r"合\s*計\s+([\d,]+)\s+[\d,]+\s+[\d.]+", t)
        if not tot: return None
        big = 0.0
        for lv in (12, 13, 14, 15):
            m = re.search(r"\s%d\s+[\d,]+(?:-[\d,]+|以上)\s*(?:以上)?\s+[\d,]+\s+[\d,]+\s+([\d.]+)" % lv, t)
            if m: big += float(m.group(1))
        return [int(tot.group(1).replace(",", "")), round(big, 2)]

def holders(codes, budget_sec=None):
    """回傳 {代號: {"d","n","big","d0","n0","big0"}}；比較週缺的逐檔補（可續傳）。"""
    try:
        ds, cur = latest_open()
        if not _load(ds): _save(ds, cur)
    except Exception as e:
        _log("開放資料抓取失敗，改用本機最近一週", e)
        have = sorted(f[:8] for f in os.listdir(DIR) if f.endswith(".json")) if os.path.isdir(DIR) else []
        if not have: return {}
        ds = have[-1]; cur = _load(ds)
    try:
        H = Hist()
        i = H.dates.index(ds) if ds in H.dates else 0
        d0 = H.dates[i + WEEKS_BACK] if i + WEEKS_BACK < len(H.dates) else None
    except Exception as e:
        _log("歷史查詢頁無法開啟", e); H, d0 = None, None
    old = (_load(d0) or {}) if d0 else {}
    need = [c for c in codes if c in cur and c not in old]
    if H and d0 and need:
        _log(f"補比較週 {d0}：{len(need)} 檔")
        t0 = time.time(); n = 0
        for c in need:
            if budget_sec and time.time() - t0 > budget_sec: _log("本次時間額度用完，下次續補"); break
            try:
                v = H.one(c, d0)
            except Exception as e:
                _log("查詢失敗", c, type(e).__name__); time.sleep(5)
                try: H.refresh(); v = H.one(c, d0)
                except Exception: v = None
            old[c] = v if v else [None, None]
            n += 1
            if n % 100 == 0: _save(d0, old); _log("已補", n)
            time.sleep(0.4)
        _save(d0, old)
    res = {}
    for c in codes:
        a = cur.get(c); b = old.get(c) if old else None
        if not a: continue
        r = {"d": ds, "n": a[0], "big": a[1]}
        if b and b[0]: r.update({"d0": d0, "n0": b[0], "big0": b[1]})
        res[c] = r
    return res

if __name__ == "__main__":
    import sys
    print(json.dumps(holders(sys.argv[1:] or ["2303", "3481", "2308", "2409", "6770"]), ensure_ascii=False, indent=1))
