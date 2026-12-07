#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bsk 版 1688 offer 详情核验：逐条打开取标题 / 价格 / 起批 / 供应商文本。

与 ego_1688_offer.mjs 输出同一结构：{pid, url, title, h1, blocked, imgs, text, error, ms}
bsk 0.6 差异：navigate 要走 sync 上下文（驱动已封装），页面文本用 evaluate 取。
"""
from __future__ import annotations

import time
from typing import Any

from bsk_driver import Bsk, BskError

EXTRACT_JS = """(() => {
  const body = document.body ? document.body.innerText : '';
  const t = String(body).replace(/\\s+/g, ' ');
  const h1 = document.querySelector('h1');
  const imgs = Array.prototype.slice.call(document.images || [])
    .filter(i => i.naturalWidth >= 300).length;
  const blocked = /验证码|安全验证|拖动滑块|访问受限/.test(t);
  return JSON.stringify({
    title: String(document.title || '').slice(0, 200),
    h1: h1 ? String(h1.innerText).slice(0, 200) : '',
    blocked: blocked,
    imgs: imgs,
    text: t.slice(0, 3000),
    url: location.href.slice(0, 300)
  });
})()"""


def fetch_one(bsk: Bsk, pid: str, url: str, wait_ms: int = 2500) -> dict[str, Any]:
    rec: dict[str, Any] = {"pid": pid, "url": url, "blocked": None, "error": None}
    t0 = time.time()
    try:
        bsk.navigate(url)
        time.sleep(max(wait_ms, 0) / 1000.0)
        raw = bsk.js(EXTRACT_JS)
        import json
        data = json.loads(raw) if isinstance(raw, str) else (raw or {})
        rec.update(data)
    except BskError as exc:
        rec["error"] = "%s:%s" % (exc.code, str(exc)[:120])
    finally:
        rec["ms"] = int((time.time() - t0) * 1000)
    return rec


def fetch_many(bsk: Bsk, pairs: "list[dict[str, str]]", gap_ms: int = 1500,
               progress: bool = True) -> "list[dict[str, Any]]":
    rows: "list[dict[str, Any]]" = []
    for i, item in enumerate(pairs, start=1):
        rec = fetch_one(bsk, str(item["pid"]), str(item["url"]))
        rows.append(rec)
        if progress:
            print("[offer] %d/%d %s blocked=%s imgs=%s %s" % (
                i, len(pairs), rec["pid"], rec.get("blocked"), rec.get("imgs"),
                rec.get("error") or ""), flush=True)
        if i < len(pairs):
            time.sleep(max(gap_ms, 0) / 1000.0)
    return rows
