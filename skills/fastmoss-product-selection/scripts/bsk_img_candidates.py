#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bsk 版 1688 以图搜款：上传种子图，抓货源卡片。

与 ego_1688_imgsearch.mjs 输出同一结构：
  {pid, img, n, cap, c:[{id, txt, img}...], url, error, ms}

差异：ego 用 data-ego-upload 标记文件输入后 setInputFiles；
bsk 用 `bsk upload`，先标记可用的 input[type=file]，失败再按文字找上传按钮。
连续 3 次图搜必出滑块，撞到就返回 cap=true，由上层停批并叫人工。
"""
from __future__ import annotations

import os
import time
from typing import Any

from bsk_driver import Bsk, BskError

SELECTOR = "[data-bsk-upload='1']"

# 上传后页面只把图挂到待搜区，必须再点「搜索图片」才会真正发起图搜
CLICK_SEARCH_JS = """(() => {
  const want = ['搜索图片', '搜索'];
  const nodes = Array.from(document.querySelectorAll('button,a,div,span'));
  for (const text of want) {
    const hit = nodes.find(n => n.children.length === 0 && n.offsetParent !== null
      && String(n.textContent || '').trim() === text);
    if (hit) { hit.click(); return text; }
  }
  return 'NONE';
})()"""

ENTRY = "https://air.1688.com/kapp/1688-search/pc-image-search/?tab=imageSearch"

MARK_INPUT_JS = """(() => {
  const ins = Array.from(document.querySelectorAll('input[type=file]'));
  if (!ins.length) return 'NONE';
  const v = ins.find(i => i.offsetParent !== null) || ins[0];
  v.setAttribute('data-bsk-upload', '1');
  return 'OK:' + ins.length;
})()"""

READ_JS = """(() => {
  const body = document.body ? document.body.innerText : '';
  const punish = location.href.indexOf('_____tmd_____') >= 0 || location.href.indexOf('/punish') >= 0;
  const cap = punish || body.indexOf('安全验证') >= 0 || body.indexOf('验证码拦截') >= 0 || body.indexOf('拖动滑块') >= 0;
  // 未登录时上传按钮可用、上传也“成功”，但结果区永远是空的；必须单独识别，否则会误判成“无同款”
  const loginWall = body.indexOf('立即登录') >= 0 || body.indexOf('登录之后可以') >= 0;
  const empty = body.indexOf('空空如也') >= 0;
  const cards = [];
  for (const c of document.querySelectorAll('[data-renderkey]')) {
    const rk = c.getAttribute('data-renderkey') || '';
    const m = rk.match(/_(\\d{9,})/);
    if (!m) continue;
    const im = c.querySelector('img');
    cards.push({
      id: m[1],
      txt: String(c.innerText || '').replace(/\\s+/g, ' ').slice(0, 400),
      img: im ? String(im.src).slice(0, 150) : ''
    });
  }
  const offerLinks = document.querySelectorAll('a[href*="detail.1688.com/offer"]').length;
  return { cap, loginWall, empty, offers: offerLinks, n: cards.length,
           c: cards.slice(0, 15), url: location.href.slice(0, 120) };
})()"""


def _upload_seed(bsk: Bsk, img_path: str) -> str:
    """返回提交方式，便于排查：input / button / none"""
    marked = bsk.js(MARK_INPUT_JS)
    if isinstance(marked, str) and marked.startswith("OK"):
        bsk.upload(img_path, selector=SELECTOR)
        return "input"
    # 退路：按文字找上传入口（点开后再标一次）
    for label in ("上传图片", "上传图片搜索", "点击上传"):
        if bsk.click_text(label):
            time.sleep(0.8)
            marked = bsk.js(MARK_INPUT_JS)
            if isinstance(marked, str) and marked.startswith("OK"):
                bsk.upload(img_path, selector=SELECTOR)
                return "button"
    return "none"


def search_one(bsk: Bsk, pid: str, img_path: str) -> dict[str, Any]:
    rec: dict[str, Any] = {"pid": pid, "img": img_path, "n": 0, "cap": False,
                           "c": [], "url": "", "error": None}
    t0 = time.time()
    try:
        bsk.navigate(ENTRY)
        mode = _upload_seed(bsk, img_path)
        rec["upload_mode"] = mode
        if mode == "none":
            rec["error"] = "upload-not-dispatched"
            return rec

        # 上传只把图挂到待搜区，必须再点「搜索图片」才会真正发起图搜
        time.sleep(1.2)
        rec["submit"] = bsk.js(CLICK_SEARCH_JS)
        time.sleep(1.2)

        result: dict[str, Any] = {}
        end = time.time() + 40
        while time.time() < end:
            result = bsk.js(READ_JS) or {}
            if result.get("cap") or result.get("loginWall") or result.get("empty"):
                break
            if int(result.get("n") or 0) > 0 or int(result.get("offers") or 0) > 0:
                break
            time.sleep(1.5)
        rec.update({k: result.get(k) for k in ("cap", "n", "c", "url", "loginWall", "empty", "offers")})
        if not rec["n"] and rec.get("offers"):
            # 页面结构变化时按 offer 链接兜底取卡片
            extra = bsk.js("""(() => {const out=[];
for (const a of document.querySelectorAll('a[href*="detail.1688.com/offer"]')) {
  const m = String(a.getAttribute('href')||'').match(/offer\\/(\\d+)/);
  if (!m) continue;
  const box = a.closest('div[class]') || a;
  const im = box.querySelector('img');
  out.push({id: m[1], txt: String(box.innerText||'').replace(/\\s+/g,' ').slice(0,300),
            img: im ? String(im.src).slice(0,150) : ''});
} return out.slice(0, 15);})()""") or []
            if isinstance(extra, list) and extra:
                rec["c"] = extra
                rec["n"] = len(extra)
        if rec["cap"]:
            rec["error"] = "captcha"
            bsk.request_help("1688 captcha")
        elif rec.get("loginWall"):
            rec["error"] = "login-required"
            bsk.request_help("1688 需要登录")
        elif not rec["n"]:
            rec["error"] = "empty-result" if rec.get("empty") else "no-cards"
    except BskError as exc:
        rec["error"] = ("%s:%s" % (exc.code, str(exc)[:100]))
    except Exception as exc:  # noqa: BLE001
        rec["error"] = ("%s:%s" % (type(exc).__name__, str(exc)[:100]))
    finally:
        rec["ms"] = int((time.time() - t0) * 1000)
    return rec


def search_many(bsk: Bsk, pairs: list[tuple[str, str]], gap_ms: int = 12000,
                progress: bool = True) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for index, (pid, img) in enumerate(pairs, start=1):
        if not os.path.exists(img):
            rows.append({"pid": pid, "img": img, "n": 0, "cap": False, "c": [],
                         "url": "", "error": "image-missing"})
            continue
        rec = search_one(bsk, pid, img)
        rows.append(rec)
        if progress:
            print("[imgsearch] %d/%d %s n=%s cap=%s %sms %s" % (
                index, len(pairs), pid, rec.get("n"), rec.get("cap"),
                rec.get("ms"), rec.get("error") or "ok"), flush=True)
        if rec.get("cap"):
            print("  命中 1688 风控：停批，人工拖滑块后重跑剩余的品", flush=True)
            break
        if rec.get("error") == "login-required":
            print("  1688 未登录：图搜结果为空，停批；登录后重跑剩余的品", flush=True)
            break
        if index < len(pairs):
            time.sleep(max(gap_ms, 0) / 1000.0)
    return rows
