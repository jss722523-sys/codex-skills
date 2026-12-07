# -*- coding: utf-8 -*-
"""详情核验（接口版·单次往返）：导航 -> 注入 -> 一次页面内异步 evaluate。

页面内完成：等 overview(d_type=7) 接口 -> 解析日销量 -> 读 DOM 评分/商品卡 -> 返回小 JSON。
不传大报文、不逐轮询 CLI。

用法：OUTDIR=... python fm_detail_api.py <session> [start] [count]
"""
import json
import os
import subprocess
import sys
import time

for stream in (sys.stdout, sys.stderr):
    try:
        stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

BSK = os.environ.get("BSK_BIN") or "bsk"
SESSION = sys.argv[1]
START = int(sys.argv[2]) if len(sys.argv) > 2 else 0
COUNT = int(sys.argv[3]) if len(sys.argv) > 3 else 35
OUT_DIR = os.environ.get("OUTDIR", "D:/codex/TK分析/_work/th_run")
POOL = os.path.join(OUT_DIR, "pool.json")
OUT = os.path.join(OUT_DIR, "details.json")

INJECT = r"""
(function(){
  if (window.__capD) return 'ALREADY';
  window.__capD = [];
  var grab = function(u, b){ if (u.indexOf('/api/goods/v3/overview') >= 0) { window.__capD.push({url: u, body: b}); } };
  var of = window.fetch;
  window.fetch = function(){
    var a = arguments;
    var u = (typeof a[0] === 'string') ? a[0] : (a[0] && a[0].url) || '';
    return of.apply(this, a).then(function(r){ try{ var c=r.clone(); c.text().then(function(t){ grab(u,t); }).catch(function(){}); }catch(e){} return r; });
  };
  var oo = XMLHttpRequest.prototype.open, os = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.open = function(m,u){ this.__u=u; return oo.apply(this,arguments); };
  XMLHttpRequest.prototype.send = function(){
    var x=this; x.addEventListener('load', function(){ try{ grab(x.__u||'', x.responseText); }catch(e){} });
    return os.apply(this,arguments);
  };
  return 'OK';
})()
"""

EXTRACT = r"""
(async function(){
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const PID = '__PRODUCT_ID__';
  if (!location.pathname.includes('/detail/' + PID)) return JSON.stringify({error: 'wrong-product-page', days: []});
  const find7 = () => {
    const c = window.__capD || [];
    for (let i = c.length - 1; i >= 0; i--) {
      if (c[i] && String(c[i].url).indexOf('d_type=7') >= 0) return c[i].body;
    }
    return null;
  };
  const click7 = () => {
    const r = Array.from(document.querySelectorAll('input[type=radio]')).find(x => String(x.value) === '7');
    if (r) { const l = r.closest('label') || r.parentElement; if (l) { l.click(); return true; } }
    return false;
  };

  let body = find7();
  if (!body) {
    click7();
    for (let i = 0; i < 30; i++) { await sleep(200); body = find7(); if (body) break; }
  }

  const out = {rating: null, card_share: null, reviews: null, launch_dom: null, days: [], api_7d: null, error: null};

  const m = document.querySelector('main') || document.body;
  const t = String(m.innerText || '').replace(/\s+/g, ' ');
  const rt = t.match(/(\d(?:\.\d)?)\s*\/\s*5/);
  if (rt) out.rating = Number(rt[1]);
  const cd = t.match(/商品卡\s*(\d+(?:\.\d+)?)%/);
  if (cd) out.card_share = Number(cd[1]) / 100;
  const rv = t.match(/评论数：?\s*([\d,]+)/);
  if (rv) out.reviews = Number(String(rv[1]).replace(/,/g, ''));
  const ln = t.match(/预估上架日期：?\s*([0-9-]+)/);
  if (ln) out.launch_dom = ln[1];

  if (body) {
    try {
      const j = JSON.parse(body);
      const d = j.data || {};
      const ov = d.overview || {};
      out.api_7d = ov.sold_count;
      const ch = ((d.channel_distribution || {}).units_sold || {}).list || [];
      for (const it of ch) {
        if (String(it.source).indexOf('product_card') >= 0) {
          out.card_share_api = Number(String(it.propotion || '0').replace('%', '')) / 100;
        }
      }
      out.days = (d.chart_list || []).map(x => ({date: x.dt, units: x.inc_sold_count}));
    } catch (e) { out.error = 'api-json-fail'; }
  } else {
    out.error = 'no-api';
  }
  if (!out.days.length) out.error = (out.error || '') + '|no-days';
  if (out.card_share_api != null) out.card_share = out.card_share_api;
  return JSON.stringify(out);
})()
"""


def run(args, timeout=120):
    try:
        p = subprocess.run(
            [BSK] + args + ["--json"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return {"_error": "timeout", "_raw": ""}
    except Exception as exc:
        return {"_error": type(exc).__name__, "_raw": str(exc)[:200]}
    try:
        return json.loads(p.stdout.strip())
    except Exception:
        return {"_raw": p.stdout[:200]}


def ev(js, timeout=90):
    r = run(["evaluate", "--session", SESSION, js], timeout=timeout)
    return r.get("value", r.get("_raw", ""))


def main():
    with open(POOL, encoding="utf-8") as handle:
        pool_data = json.load(handle)
    pool = pool_data.get("items", []) if isinstance(pool_data, dict) else pool_data
    todo = pool[START:START + COUNT]
    done = {}
    if os.path.exists(OUT):
        for r in json.load(open(OUT, encoding="utf-8")):
            done[str(r["product_id"])] = r

    t0 = time.time()
    n = 0
    for idx, c in enumerate(todo, start=START):
        pid = str(c["id"])
        if pid in done and not done[pid].get("error"):
            continue
        rec = None
        for attempt in range(1, 4):
            run([
                "navigate",
                "https://www.fastmoss.com/zh/e-commerce/detail/%s" % pid,
                "--session",
                SESSION,
                "--wait-until",
                "domcontentloaded",
                "--timeout",
                "15s",
            ])
            ev(INJECT)
            payload = ev(EXTRACT.replace("__PRODUCT_ID__", pid), timeout=45)
            try:
                d = json.loads(payload)
            except Exception:
                d = {"error": "parse-fail", "days": []}
            rec = {"product_id": pid, "title": c.get("title"),
                   "total_units": c.get("total_sold_count"), "period_units": c.get("period_units"),
                   "launch_time": c.get("launch_time"), "author_count": c.get("author_count"),
                   "categories": c.get("categories"), "cover": c.get("cover")}
            rec.update(d)
            if d.get("days"):
                break
            time.sleep(1)
        done[pid] = rec
        n += 1
        json.dump(list(done.values()), open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("[%d/%d] %s 评=%s 卡=%s 天=%d 均%.1fs/品 err=%s" % (
            idx + 1, len(pool), pid, rec.get("rating"), rec.get("card_share"),
            len(rec.get("days") or []), (time.time() - t0) / n, rec.get("error")))
    print("saved:", OUT, "records:", len(done), "| 总耗时 %.0fs" % (time.time() - t0))


if __name__ == "__main__":
    main()
