#!/usr/bin/env python3
"""籌碼燈塔 盤後資料管線（規格_v21_結構優化.md 第一章）

從官方免費來源抓全市場資料（一天一個請求抓全市場），本機快取累積，輸出：
  public/data/meta.json、public/data/s/<代號>.json、public/data/rank.json
用法：
  python3 盤後資料.py            # 補齊近 60 交易日缺的日期、產出、驗算、部署
  python3 盤後資料.py --no-deploy # 只產出與驗算
  python3 盤後資料.py --days 60

欄位索引皆於 2026-12-25 用 curl 實測確認（20261224 資料）：
  TWSE MI_INDEX tables[8]：0代號 1名稱 2成交股數 8收盤價
  TWSE T86 data：0代號 4外陸資(不含外資自營) 7外資自營 10投信 11自營商合計 18三大法人合計（股）
  TWSE MI_MARGN tables[1]：0代號 6融資今日餘額 12融券今日餘額（張）
  TWSE MI_QFIIS data：0代號 7全體外資及陸資持股比率
  TWSE BWIBBU_d data：0代號 3殖利率 5本益比 6淨值比
  TPEx dailyQuotes tables[0]：0代號 1名稱 2收盤 8成交股數
  TPEx insti/dailyTrade tables[0]：0代號 10外資及陸資合計 13投信 22自營商合計 23三大法人合計（股）
  TPEx margin/balance tables[0]：0代號 6資餘額 14券餘額（張）
  TPEx insti/qfii tables[0]：1代號 7僑外資及陸資持股比率（含 %）
  TPEx peQryDate tables[0]：0代號 2本益比 5殖利率 6淨值比
  月營收：TWSE openapi t187ap05_L、TPEx openapi mopsfin_t187ap05_O（產業別、資料年月、年增、月增）
"""
import json, os, re, sys, time, datetime, subprocess, urllib.request, urllib.error, argparse

BASE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(BASE)
CACHE = os.path.join(BASE, "快取")
OUT = os.path.join(REPO, "public", "data")
LOGDIR = os.path.join(BASE, "日誌")
TPE = datetime.timezone(datetime.timedelta(hours=8))
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
INTERVAL = 3.5
_last = [0.0]
CODE_RE = re.compile(r"^(\d{4}|00\d{2,4}[A-Z]?)$")  # 普通股 4 碼、ETF（0050、006208、00981A）

def log(*a):
    msg = datetime.datetime.now(TPE).strftime("%H:%M:%S") + " " + " ".join(str(x) for x in a)
    print(msg, flush=True)

def fetch_json(url, tries=5):
    delay = INTERVAL
    for k in range(tries):
        wait = _last[0] + delay - time.time()
        if wait > 0: time.sleep(wait)
        _last[0] = time.time()
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=40) as r:
                txt = r.read().decode("utf-8", "replace")
            return json.loads(txt)
        except Exception as e:
            log("重試", k + 1, url[:90], type(e).__name__, str(e)[:80])
            delay = min(delay * 2, 60)
            time.sleep(delay)
    raise RuntimeError("抓取失敗：" + url)

def num(v):
    if v is None: return None
    s = re.sub(r"<[^>]+>", "", str(v)).replace(",", "").replace("%", "").strip()
    if s in ("", "--", "-", "---", "N/A"): return None
    try: return float(s)
    except ValueError: return None

def lots(shares):
    v = num(shares)
    return None if v is None else int(round(v / 1000.0))

# ---------- 各來源（依日期） ----------
def cached(src, ds, getter):
    """快取：有資料存檔；休市（無資料）存 {"closed":true}，不再重抓。"""
    d = os.path.join(CACHE, src); os.makedirs(d, exist_ok=True)
    p = os.path.join(d, ds + ".json")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f: return json.load(f)
    val = getter(ds)
    if val is None: return None  # 暫時抓不到（例如融資融券 21:00 前），不寫快取
    # 當日資料 21:00 前可能尚未公布或仍會更正（法人買賣超 15:30 前常是「查無資料」、成交量會再更新）：
    # 當日 21:00 前、或當日查無資料，一律不寫快取，下次執行重抓（12/28、12/29 曾因此把「休市」寫進快取，驗算不過而停更）
    now = datetime.datetime.now(TPE)
    if ds == now.strftime("%Y%m%d") and (now.hour < 21 or (isinstance(val, dict) and val.get("closed"))): return val
    with open(p, "w", encoding="utf-8") as f: json.dump(val, f, ensure_ascii=False)
    return val

def roc_slash(ds): return f"{ds[:4]}/{ds[4:6]}/{ds[6:]}"

def g_twse_price(ds):
    j = fetch_json(f"https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX?date={ds}&type=ALLBUT0999&response=json")
    if j.get("stat") != "OK": return {"closed": True}
    t = next((t for t in j.get("tables", []) if "每日收盤行情" in str(t.get("title"))), None)
    if not t: return {"closed": True}
    out = {}
    for r in t["data"]:
        c = str(r[0]).strip()
        if CODE_RE.match(c): out[c] = {"n": str(r[1]).strip(), "c": num(r[8]), "v": lots(r[2])}
    return {"rows": out}

def g_twse_inst(ds):
    j = fetch_json(f"https://www.twse.com.tw/rwd/zh/fund/T86?date={ds}&selectType=ALLBUT0999&response=json")
    if j.get("stat") != "OK" or not j.get("data"): return {"closed": True}
    out = {}
    for r in j["data"]:
        c = str(r[0]).strip()
        if CODE_RE.match(c):
            f = (num(r[4]) or 0) + (num(r[7]) or 0)
            out[c] = {"f": int(round(f / 1000)), "t": lots(r[10]), "dl": lots(r[11]), "tot": lots(r[18])}
    return {"rows": out}

def g_twse_bfi(ds):
    """上市大盤三大法人買賣金額（BFI82U），單位元；外資＝外資及陸資＋外資自營商，自營＝自行買賣＋避險。"""
    j = fetch_json(f"https://www.twse.com.tw/rwd/zh/fund/BFI82U?type=day&dayDate={ds}&response=json")
    if j.get("stat") != "OK" or not j.get("data"): return {"closed": True}
    o = {"f": 0, "t": 0, "dl": 0, "tot": None}
    for r in j["data"]:
        nm, v = str(r[0]), num(r[3]) or 0
        if nm.startswith("外資"): o["f"] += v
        elif nm.startswith("投信"): o["t"] += v
        elif nm.startswith("自營商"): o["dl"] += v
        elif nm.startswith("合計"): o["tot"] = v
    if o["tot"] is None: o["tot"] = o["f"] + o["t"] + o["dl"]
    return o

def g_twse_margin(ds):
    j = fetch_json(f"https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN?date={ds}&selectType=ALL&response=json")
    if j.get("stat") != "OK": return None
    t = next((t for t in j.get("tables", []) if "融資融券彙總" in str(t.get("title"))), None)
    if not t or not t.get("data"): return None
    return {"rows": {str(r[0]).strip(): {"mb": num(r[6]), "ss": num(r[12])} for r in t["data"] if CODE_RE.match(str(r[0]).strip())}}

def g_twse_qfii(ds):
    j = fetch_json(f"https://www.twse.com.tw/rwd/zh/fund/MI_QFIIS?date={ds}&selectType=ALLBUT0999&response=json")
    if j.get("stat") != "OK" or not j.get("data"): return {"closed": True}
    return {"rows": {str(r[0]).strip(): num(r[7]) for r in j["data"] if CODE_RE.match(str(r[0]).strip())}}

def g_twse_per(ds):
    j = fetch_json(f"https://www.twse.com.tw/rwd/zh/afterTrading/BWIBBU_d?date={ds}&selectType=ALL&response=json")
    if j.get("stat") != "OK" or not j.get("data"): return {"closed": True}
    return {"rows": {str(r[0]).strip(): {"yld": num(r[3]), "per": num(r[5]), "pbr": num(r[6])} for r in j["data"]}}

def tpex(path, ds):
    j = fetch_json(f"https://www.tpex.org.tw/www/zh-tw/{path}date={roc_slash(ds)}&response=json")
    if str(j.get("stat")).lower() != "ok" or str(j.get("date")) != ds: return None
    tb = j.get("tables") or []
    return tb[0].get("data") if tb and tb[0].get("data") else None

def g_tpex_price(ds):
    d = tpex("afterTrading/dailyQuotes?id=&", ds)
    if not d: return {"closed": True}
    out = {}
    for r in d:
        c = str(r[0]).strip()
        if CODE_RE.match(c): out[c] = {"n": str(r[1]).strip(), "c": num(r[2]), "v": lots(r[8])}
    return {"rows": out}

def g_tpex_inst(ds):
    d = tpex("insti/dailyTrade?type=Daily&sect=EW&", ds)
    if not d: return {"closed": True}
    out = {}
    for r in d:
        c = str(r[0]).strip()
        if CODE_RE.match(c): out[c] = {"f": lots(r[10]), "t": lots(r[13]), "dl": lots(r[22]), "tot": lots(r[23])}
    return {"rows": out}

def g_tpex_margin(ds):
    d = tpex("margin/balance?", ds)
    if not d: return None
    return {"rows": {str(r[0]).strip(): {"mb": num(r[6]), "ss": num(r[14])} for r in d if CODE_RE.match(str(r[0]).strip())}}

def g_tpex_qfii(ds):
    d = tpex("insti/qfii?", ds)
    if not d: return {"closed": True}
    return {"rows": {str(r[1]).strip(): num(r[7]) for r in d if CODE_RE.match(str(r[1]).strip())}}

def g_tpex_per(ds):
    d = tpex("afterTrading/peQryDate?", ds)
    if not d: return {"closed": True}
    return {"rows": {str(r[0]).strip(): {"per": num(r[2]), "yld": num(r[5]), "pbr": num(r[6])} for r in d}}

def revenue():
    out, ind = {}, {}
    for url in ("https://openapi.twse.com.tw/v1/opendata/t187ap05_L",
                "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap05_O"):
        try:
            for x in fetch_json(url):
                c = str(x.get("公司代號", "")).strip()
                ym = str(x.get("資料年月", ""))
                if len(ym) == 5: ym = f"{int(ym[:3]) + 1911}{ym[3:]}"
                out[c] = {"ym": ym, "yoy": round(num(x.get("營業收入-去年同月增減(%)")) or 0, 2) if num(x.get("營業收入-去年同月增減(%)")) is not None else None,
                          "mom": round(num(x.get("營業收入-上月比較增減(%)")), 2) if num(x.get("營業收入-上月比較增減(%)")) is not None else None}
                if x.get("產業別"): ind[c] = x["產業別"]
        except Exception as e:
            log("月營收抓取失敗", url, e)
    return out, ind

# ---------- 交易日 ----------
def trading_days(n):
    """由今天往回找 n 個交易日（以 TWSE 收盤行情有無資料為準，快取休市日）。"""
    now = datetime.datetime.now(TPE)
    d = now.date()
    # 當日 14:30 前收盤資料未出，從昨天開始
    if now.hour * 60 + now.minute < 14 * 60 + 30: d -= datetime.timedelta(days=1)
    days = []
    guard = 0
    while len(days) < n and guard < n * 3:
        guard += 1
        if d.weekday() < 5:
            ds = d.strftime("%Y%m%d")
            v = cached("twse_price", ds, g_twse_price)
            if v and not v.get("closed"): days.append(ds)
        d -= datetime.timedelta(days=1)
    return sorted(days)

# ---------- 組裝 ----------
def build(days, final=True):
    stocks = {}
    def S(c, mk):
        if c not in stocks: stocks[c] = {"code": c, "name": "", "market": mk, "days": {}}
        return stocks[c]
    margin_missing = []
    for ds in days:
        log("組裝", ds)
        tp, ti = cached("twse_price", ds, g_twse_price), cached("twse_inst", ds, g_twse_inst)
        tm, tq = cached("twse_margin", ds, g_twse_margin), cached("twse_qfii", ds, g_twse_qfii)
        op, oi = cached("tpex_price", ds, g_tpex_price), cached("tpex_inst", ds, g_tpex_inst)
        om, oq = cached("tpex_margin", ds, g_tpex_margin), cached("tpex_qfii", ds, g_tpex_qfii)
        if tm is None or om is None: margin_missing.append(ds)
        for mk, P, I, M, Q in (("上市", tp, ti, tm, tq), ("上櫃", op, oi, om, oq)):
            if not P or P.get("closed"): continue
            for c, p in P["rows"].items():
                s = S(c, mk); s["name"] = p["n"] or s["name"]; s["market"] = mk
                i = ((I or {}).get("rows") or {}).get(c) or {}
                m = ((M or {}).get("rows") or {}).get(c) or {}
                q = ((Q or {}).get("rows") or {}).get(c)
                s["days"][ds] = {"d": ds, "c": p["c"], "v": p["v"], "f": i.get("f"), "t": i.get("t"), "dl": i.get("dl"),
                                 "mb": int(m["mb"]) if m.get("mb") is not None else None,
                                 "ss": int(m["ss"]) if m.get("ss") is not None else None,
                                 "fr": q}
    last = days[-1]
    per = {}
    for src, g in (("twse_per", g_twse_per), ("tpex_per", g_tpex_per)):
        v = cached(src, last, g)
        if v and not v.get("closed"): per.update(v["rows"])
    rev, ind = revenue()
    # 集保股東人數（三燈「股東少」）：失敗不影響其他資料；比較週補資料每次最多 20 分鐘，未補完下次續補
    try:
        sys.path.insert(0, BASE); import 集保股東
        hold = 集保股東.holders([c for c, s in stocks.items() if last in s["days"]], budget_sec=1200)
    except Exception as e:
        log("集保股東人數抓取失敗", e); hold = {}
    os.makedirs(os.path.join(OUT, "s"), exist_ok=True)
    keep = set()
    for c, s in stocks.items():
        if last not in s["days"]: continue  # 已下市或停牌：不輸出
        arr = [s["days"][d] for d in days if d in s["days"]]
        p = per.get(c, {})
        obj = {"code": c, "name": s["name"], "market": s["market"], "industry": ind.get(c),
               "days": arr, "per": p.get("per"), "pbr": p.get("pbr"), "yld": p.get("yld"), "rev": rev.get(c), "hold": hold.get(c)}
        with open(os.path.join(OUT, "s", c + ".json"), "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
        keep.add(c + ".json")
    for fn in os.listdir(os.path.join(OUT, "s")):
        if fn not in keep: os.remove(os.path.join(OUT, "s", fn))
    # 排行
    rank = {"date": last, "unit": "張"}
    for win in (1, 5, 20):
        dd = days[-win:]
        rows = []
        for c, s in stocks.items():
            if last not in s["days"]: continue
            def sm(k):
                vals = [s["days"][d].get(k) for d in dd if d in s["days"]]
                return sum(v for v in vals if v is not None) if any(v is not None for v in vals) else None
            first = s["days"].get(dd[0]); base_i = days.index(dd[0]) - 1
            prev = s["days"].get(days[base_i]) if base_i >= 0 else None
            pct = None
            if prev and prev.get("c") and s["days"][last].get("c"):
                pct = round((s["days"][last]["c"] - prev["c"]) / prev["c"] * 100, 2)
            rows.append({"code": c, "name": s["name"], "market": s["market"], "f": sm("f"), "t": sm("t"), "dl": sm("dl"),
                         "tot": (lambda a, b, e: None if a is None and b is None and e is None else (a or 0) + (b or 0) + (e or 0))(sm("f"), sm("t"), sm("dl")), "pct": pct})
        for key, label in (("f", "foreign"), ("t", "trust"), ("tot", "total")):
            vv = [r for r in rows if r[key] is not None]
            rank[f"{label}_{win}d_buy"] = [{"code": r["code"], "name": r["name"], "lots": r[key], "pct": r["pct"]} for r in sorted(vv, key=lambda r: -r[key])[:30]]
            rank[f"{label}_{win}d_sell"] = [{"code": r["code"], "name": r["name"], "lots": r[key], "pct": r["pct"]} for r in sorted(vv, key=lambda r: r[key])[:30]]
    with open(os.path.join(OUT, "rank.json"), "w", encoding="utf-8") as f:
        json.dump(rank, f, ensure_ascii=False, separators=(",", ":"))
    # 大盤（上市）三大法人買賣金額，單位億元
    mkt = {"date": last, "unit": "億元", "source": "證交所 BFI82U 三大法人買賣金額統計表（上市）", "days": []}
    for ds in days:
        try: v = cached("twse_bfi", ds, g_twse_bfi)
        except Exception as e: log("大盤法人金額抓取失敗", ds, e); v = None
        if v and not v.get("closed"):
            mkt["days"].append({"d": ds, **{k: round(v[k] / 1e8, 2) for k in ("f", "t", "dl", "tot")}})
    with open(os.path.join(OUT, "market.json"), "w", encoding="utf-8") as f:
        json.dump(mkt, f, ensure_ascii=False, separators=(",", ":"))
    meta = {"updated": datetime.datetime.now(TPE).isoformat(timespec="seconds"), "lastDate": last, "dates": days,
            "count": len(keep), "marginPendingDates": margin_missing,
            "sources": {"price": "證交所 MI_INDEX／櫃買中心 上櫃股票行情", "institutional": "證交所 T86／櫃買中心 三大法人買賣明細",
                        "margin": "證交所 MI_MARGN／櫃買中心 融資融券餘額", "foreignRatio": "證交所 MI_QFIIS／櫃買中心 僑外資持股",
                        "valuation": "證交所 BWIBBU_d／櫃買中心 本益比殖利率", "revenue": "證交所／櫃買中心 OpenAPI 月營收", "holders": "集保結算所 股權分散表（每週）"}}
    with open(os.path.join(OUT, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, separators=(",", ":"))
    return meta

# ---------- 驗算：直接重抓官方原始值比對 ----------
def verify(last):
    lines, ok = [], True
    def load(c):
        with open(os.path.join(OUT, "s", c + ".json"), encoding="utf-8") as f: return json.load(f)
    def chk(label, got, want):
        nonlocal ok
        same = (got == want) or (got is not None and want is not None and abs(got - want) < 1e-6)
        if not same: ok = False
        lines.append(f"| {label} | {got} | {want} | {'一致' if same else '不一致'} |")
    # 不走快取，直接打官方
    t_price = g_twse_price(last)["rows"]; t_inst = g_twse_inst(last)["rows"]
    t_m = g_twse_margin(last); o_price = g_tpex_price(last)["rows"]; o_inst = g_tpex_inst(last)["rows"]; o_m = g_tpex_margin(last)
    for c in ("2330", "2317"):
        x = load(c)["days"][-1]
        chk(f"{c} 收盤", x["c"], t_price[c]["c"]); chk(f"{c} 成交張", x["v"], t_price[c]["v"])
        for k in ("f", "t", "dl"): chk(f"{c} 法人 {k}", x[k], t_inst[c][k])
        if t_m: chk(f"{c} 融資餘額", x["mb"], int(t_m["rows"][c]["mb"])); chk(f"{c} 融券餘額", x["ss"], int(t_m["rows"][c]["ss"]))
    x = load("6488")["days"][-1]
    chk("6488 收盤", x["c"], o_price["6488"]["c"]); chk("6488 成交張", x["v"], o_price["6488"]["v"])
    for k in ("f", "t", "dl"): chk(f"6488 法人 {k}", x[k], o_inst["6488"][k])
    if o_m: chk("6488 融資餘額", x["mb"], int(o_m["rows"]["6488"]["mb"])); chk("6488 融券餘額", x["ss"], int(o_m["rows"]["6488"]["ss"]))
    head = [f"## {datetime.datetime.now(TPE):%Y-%m-%d %H:%M}（台北）資料日 {last}：{'全部一致' if ok else '有不一致，未部署'}",
            "| 項目 | 產出檔 | 官方原始值（重抓） | 結果 |", "|---|---|---|---|"]
    with open(os.path.join(BASE, "驗算紀錄.md"), "a", encoding="utf-8") as f:
        f.write("\n".join(head + lines) + "\n\n")
    return ok

def deploy():
    env = dict(os.environ, WRANGLER_HIDE_BANNER="true", PATH=os.environ.get("PATH", "") + ":/opt/homebrew/bin:/usr/local/bin")
    r = subprocess.run(["npx", "wrangler", "deploy"], cwd=REPO, env=env, capture_output=True, text=True, timeout=600)
    log(r.stdout[-400:], r.stderr[-400:])
    return r.returncode == 0

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=60)
    ap.add_argument("--no-deploy", action="store_true")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    now = datetime.datetime.now(TPE)
    log("開始", now.isoformat(timespec="seconds"))
    days = trading_days(a.days)
    if not days: log("找不到交易日，結束"); return 0
    # 排程執行：今天不是交易日（今天無收盤資料）且 meta 已是最新 → 略過
    meta_p = os.path.join(OUT, "meta.json")
    if os.path.exists(meta_p) and "--force" not in sys.argv:
        try:
            old = json.load(open(meta_p, encoding="utf-8"))
            if old.get("lastDate") == days[-1] and not old.get("marginPendingDates") and old.get("count") and not old.get("unverified"):
                log("資料已是最新（", days[-1], "），略過"); return 0
        except Exception: pass
    meta = build(days)
    log("產出", meta["count"], "檔，期間", days[0], "～", days[-1], "，融資待補", meta["marginPendingDates"])
    if not verify(days[-1]):
        # 標記未上線，下次排程不可視為「已是最新」而略過（12/28、12/29 曾因此停更）
        meta["unverified"] = True
        with open(meta_p, "w", encoding="utf-8") as f: json.dump(meta, f, ensure_ascii=False)
        log("驗算不一致，不部署"); return 2
    if a.no_deploy: return 0
    if not deploy(): log("部署失敗"); return 3
    # 讀回正式站
    time.sleep(8)
    try:
        req = urllib.request.Request("https://s.zhuohsin.com/data/meta.json?t=" + str(int(time.time())), headers={"User-Agent": UA})
        live = json.loads(urllib.request.urlopen(req, timeout=30).read().decode())
        log("正式站讀回 lastDate", live.get("lastDate"), "count", live.get("count"))
        if live.get("lastDate") != meta["lastDate"]: log("讀回不一致"); return 4
    except Exception as e:
        log("讀回失敗", e); return 4
    return 0

if __name__ == "__main__":
    sys.exit(main())
