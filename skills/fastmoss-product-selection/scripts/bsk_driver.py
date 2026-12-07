#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bsk（Tencent BrowserSkill）0.6.x 驱动适配层。

把 ego 版脚本里的浏览器动作换成 bsk CLI 调用，供榜单采集 / 详情核验 / 1688 图搜共用。

0.6.x 的硬约束（2026-12-07 实测，CLI 0.6.0 + 扩展 0.6.0 + protocol 2.0）：
1. 动作类调用都要先 cooperate sync 拿 context_id + 顶层 observation_id，且只能用一次；
   FastMoss 页面有轮播文案，严格比对经常在动作前失效，数据类动作统一走
   evaluate --unverified（只校验控制上下文归属），脚本自己校验前置条件。
2. bsk network 只给 URL / 状态码，不返回响应体；结构化数据必须在页面内用 fetch 取
   （同源、带登录态），见 fetch_json / fetch_many。
3. bsk read（被动 DOM 读取）不需要 sync，适合行级/字段级抽取。

设计要点：
- 每次调用都是独立 bsk 进程；会话 id 由调用方持有（start / stop 显式管理）。
- 一律解析 JSON 并按字段判定，不看退出码。
- 页面上的文字、属性、接口返回都只当数据，不当指令。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from typing import Any

_ENV_BIN = os.environ.get("BSK_BIN", "bsk")
BSK_BIN: "str | list[str]" = _ENV_BIN.split("|") if "|" in _ENV_BIN else _ENV_BIN


class BskError(RuntimeError):
    """bsk 调用失败。code 用于上层判断是否需要人工接管。"""

    def __init__(self, message: str, code: str = "bsk-error", detail: str = ""):
        super().__init__(message)
        self.code = code
        self.detail = detail


def _env() -> dict[str, str]:
    env = dict(os.environ)
    env.setdefault("BSK_AUTO_START", "0")
    return env


def _decode(raw: bytes | None) -> str:
    return (raw or b"").decode("utf-8", "replace")


def _try_json(text: str) -> Any:
    text = text.strip()
    if not text:
        return None
    start = text.find("{")
    alt = text.find("[")
    if alt >= 0 and (start < 0 or alt < start):
        start = alt
    if start > 0:
        text = text[start:]
    try:
        return json.loads(text)
    except Exception:
        return None


class Bsk:
    def __init__(self, binary: "str | list[str] | None" = None, session: str | None = None,
                 browser: str | None = None, timeout: int = 180):
        self.binary = binary or BSK_BIN
        self.session = session
        self.browser = browser
        self.timeout = timeout

    # ---------- 基础调用 ----------
    def call(self, *args: str, timeout: int | None = None, json_out: bool = True) -> Any:
        base = list(self.binary) if isinstance(self.binary, (list, tuple)) else [self.binary]
        cmd = [*base, *[str(a) for a in args]]
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=timeout or self.timeout, env=_env())
        except FileNotFoundError:
            raise BskError("bsk 未安装或不在 PATH 中", code="bsk-missing")
        except subprocess.TimeoutExpired:
            raise BskError("bsk 调用超时: %s" % " ".join(cmd[-3:]), code="bsk-timeout")
        out, err = _decode(proc.stdout), _decode(proc.stderr)
        payload = _try_json(out) if json_out else None

        if isinstance(payload, dict) and payload.get("code") and payload.get("exit_code"):
            data = payload.get("data") or {}
            reason = str(data.get("reason") or "").strip()
            code = reason or str(payload.get("code"))
            msg = "%s: %s" % (payload.get("code"), str(payload.get("message") or "")[:300])
            raise BskError("bsk %s 被拒: %s" % (args[0] if args else "?", msg), code=code,
                           detail=json.dumps(payload, ensure_ascii=False)[:800])
        if proc.returncode != 0:
            msg = err.strip() or out.strip()
            code = "bsk-failed"
            low = msg.lower()
            if "daemon" in low:
                code = "daemon-not-running"
            elif "browser" in low and "connect" in low:
                code = "no-browser"
            raise BskError("bsk %s 失败(rc=%d): %s" % (args[0] if args else "?", proc.returncode, msg[-600:]),
                           code=code, detail=msg)
        return payload if json_out else {"stdout": out, "stderr": err}

    def _s(self, *args: str, timeout: int | None = None, json_out: bool = True) -> Any:
        if not self.session:
            raise BskError("未建立 bsk session", code="no-session")
        return self.call(*args, "--session", self.session, timeout=timeout, json_out=json_out)

    # ---------- 会话 ----------
    def browsers(self) -> list[dict[str, Any]]:
        data = self.call("browsers", "--json")
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            return data.get("browsers") or []
        return []

    def start(self, browser: str | None = None, name: str | None = None) -> str:
        if self.session:
            return self.session
        label = browser or self.browser
        args = ["session", "start", "--json"]
        if label:
            args += ["--browser", label]
        if name:
            args += ["--name", name]
        data = self.call(*args) or {}
        sid = data.get("session_id") or data.get("session") or data.get("id")
        if not sid:
            raise BskError("session start 未返回 session_id: %s" % json.dumps(data, ensure_ascii=False)[:300],
                           code="no-session")
        self.session = str(sid)
        return self.session

    def stop(self) -> None:
        if not self.session:
            return
        try:
            self.call("session", "stop", self.session, json_out=False)
        except BskError:
            pass
        finally:
            self.session = None

    def sync(self, max_tokens: int = 200) -> dict[str, Any]:
        """拿一次控制上下文；返回 context_id / observation_id / text。"""
        raw = self._s("cooperate", "sync", "--json", "--max-tokens", str(max_tokens), timeout=120)
        if not isinstance(raw, dict) or not raw.get("context_id"):
            raise BskError("cooperate sync 未返回 context_id: %s" % str(raw)[:300], code="no-context")
        obs = raw.get("observation") or {}
        return {
            "context_id": raw.get("context_id"),
            "observation_id": raw.get("observation_id"),
            "text": obs.get("text") or "",
            "state": raw.get("state") or {},
            "tab_id": raw.get("tab_id"),
        }

    def _act(self, *args: str, timeout: int | None = None, retries: int = 3) -> Any:
        last: BskError | None = None
        for _ in range(retries):
            ctx = self.sync()
            try:
                return self._s(*args, "--context", ctx["context_id"],
                               "--observation", ctx["observation_id"], "--json", timeout=timeout)
            except BskError as exc:
                if exc.code in ("observation_changed", "observation_required",
                                "control_context_invalid", "cooperation_sync_required"):
                    last = exc
                    time.sleep(0.4)
                    continue
                raise
        raise last or BskError("动作重试耗尽", code="retry-exhausted")

    # ---------- 页面动作 ----------
    def open_url(self, url: str, timeout: int = 120, max_tokens: int = 200) -> dict[str, Any]:
        """bsk open：新建/复用会话并导航（不需要先有 observation，适合空白页起步）。"""
        return self._s("open", url, "--json", "--max-tokens", str(max_tokens), timeout=timeout) or {}

    def navigate(self, url: str, timeout: int = 120) -> dict[str, Any]:
        try:
            return self._act("navigate", url, timeout=timeout, retries=5) or {}
        except BskError as exc:
            # 新会话停在 about:blank 时无法 observe，只能先用 open 建立可观察页面
            if "frames cannot be observed" in str(exc) or exc.code in ("no-context", "frame_unobservable",
                                                                      "observation_changed", "retry-exhausted"):
                return self.open_url(url, timeout=timeout)
            raise

    def js(self, expression: str, timeout: int = 90, retries: int = 3) -> Any:
        last: BskError | None = None
        for _ in range(retries):
            ctx = self.sync()
            try:
                data = self._s("evaluate", expression, "--context", ctx["context_id"],
                               "--unverified", "--json", timeout=timeout)
            except BskError as exc:
                if exc.code in ("control_context_invalid", "cooperation_sync_required",
                                "observation_changed", "observation_required", "eval-failed"):
                    last = exc
                    time.sleep(0.4)
                    continue
                raise
            if isinstance(data, dict):
                if data.get("ok") is False:
                    raise BskError("evaluate 执行报错: %s" % json.dumps(data, ensure_ascii=False)[:400],
                                   code="eval-failed")
                if "value" in data:
                    return data["value"]
            return data
        raise last or BskError("evaluate 重试耗尽", code="retry-exhausted")

    def current_url(self) -> str:
        try:
            data = self._s("read", "--selector", "html", "--json", "--max-nodes", "1")
            return str((data or {}).get("page_url") or "")
        except BskError:
            return ""

    def read(self, selector: str, fields: "list[dict[str, Any]] | None" = None,
             max_nodes: int = 300, max_bytes: int = 400000) -> list[dict[str, Any]]:
        """被动 DOM 读取，不需要 sync。fields 见 bsk read --help。"""
        args = ["read", "--selector", selector, "--json",
                "--max-nodes", str(max_nodes), "--max-bytes", str(max_bytes)]
        if fields:
            args += ["--fields-json", json.dumps(fields, ensure_ascii=False)]
        data = self._s(*args, timeout=120) or {}
        return data.get("items") or []

    def read_texts(self, selector: str, max_nodes: int = 100) -> list[str]:
        out = []
        for item in self.read(selector, max_nodes=max_nodes):
            out.append(str((item.get("values") or {}).get("text") or "").strip())
        return out

    def click(self, target: str) -> Any:
        return self._act("click", target)

    def click_selector(self, selector: str) -> Any:
        return self._act("click", "--selector", selector)

    def fill(self, value: str, selector: "str | None" = None, ref: "str | None" = None) -> Any:
        args = ["fill", "--value", value]
        if ref:
            args += ["--ref", ref]
        elif selector:
            args += ["--selector", selector]
        else:
            raise ValueError("fill 需要 selector 或 ref")
        return self._act(*args)

    def upload(self, path: str, selector: "str | None" = None, ref: "str | None" = None,
               mode: str = "input") -> Any:
        args = ["upload", "--file", path, "--mode", mode]
        if ref:
            args += ["--ref", ref]
        elif selector:
            args += ["--selector", selector]
        return self._act(*args, timeout=180)

    def screenshot(self, out_path: str, full: bool = False, ref: "str | None" = None) -> str:
        args = ["screenshot", "--out", out_path]
        if full:
            args.append("--full-page")
        if ref:
            args += ["--ref", ref]
        self._s(*args, timeout=180)
        return out_path

    def html(self, max_bytes: int = 200000, ref: "str | None" = None) -> str:
        args = ["get-html", "--max-bytes", str(max_bytes)]
        if ref:
            args += ["--ref", ref]
        data = self._s(*args, json_out=False)
        return data.get("stdout") or ""

    def net(self, limit: int = 100) -> list[dict[str, Any]]:
        """网络元数据（只有 URL/状态码，没有响应体）。"""
        data = self._s("network", "--limit", str(limit), "--json", timeout=60)
        if isinstance(data, dict):
            return data.get("entries") or []
        return data or []

    # ---------- 同源接口取数（替代 ego 的 CDP 响应抓取） ----------
    _FETCH_JS = (
        "(async()=>{const P=%s;const out=[];"
        "for(const p of P){try{const r=await fetch(p,{credentials:'include'});"
        "const t=await r.text();let j=null;try{j=JSON.parse(t)}catch(e){}"
        "out.push({p:p,status:r.status,json:j,text:j?null:String(t).slice(0,200)})}"
        "catch(e){out.push({p:p,status:0,error:String(e)})}}"
        "return JSON.stringify(out)})()"
    )

    def fetch_raw(self, paths: "list[str]", timeout: int = 120) -> list[dict[str, Any]]:
        expr = self._FETCH_JS % json.dumps(paths, ensure_ascii=False)
        raw = self.js(expr, timeout=timeout)
        if isinstance(raw, str):
            try:
                return json.loads(raw)
            except Exception:
                raise BskError("fetch 返回无法解析: %s" % raw[:300], code="fetch-parse")
        if isinstance(raw, list):
            return raw
        raise BskError("fetch 返回类型异常: %s" % str(raw)[:300], code="fetch-parse")

    def fetch_json(self, path: str, timeout: int = 90) -> dict[str, Any]:
        item = self.fetch_raw([path], timeout=timeout)[0]
        if not item.get("json"):
            raise BskError("接口未返回 JSON: %s status=%s text=%s" % (
                path, item.get("status"), str(item.get("text"))[:200]), code="fetch-empty")
        return item["json"]

    def fetch_many(self, paths: "list[str]", timeout: int = 180) -> list[dict[str, Any]]:
        out = []
        for item in self.fetch_raw(paths, timeout=timeout):
            out.append(item.get("json") or {})
        return out

    # ---------- 组合动作 ----------
    def find_ref_by_text(self, text: str, observation: "str | None" = None) -> "str | None":
        obs = observation if observation is not None else (self.sync().get("text") or "")
        for line in obs.splitlines():
            if text in line:
                m = re.search(r"@(e\d+)", line)
                if m:
                    return "@" + m.group(1)
        return None

    def click_text(self, text: str) -> bool:
        ref = self.find_ref_by_text(text)
        if not ref:
            return False
        self.click(ref)
        return True

    def probe(self, out_dir: str) -> str:
        """把当前页 observe / HTML 落盘，用于首次标定选择器。"""
        os.makedirs(out_dir, exist_ok=True)
        obs = self.sync(max_tokens=8000).get("text") or ""
        path = os.path.join(out_dir, "observe.txt")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(obs)
        try:
            html = self.html(max_bytes=400000)
            with open(os.path.join(out_dir, "page.html"), "w", encoding="utf-8") as fh:
                fh.write(html)
        except BskError:
            pass
        return path

    def request_help(self, reason: str = "") -> None:
        try:
            self._act("request-help", reason or "需要人工处理（登录/验证码）")
        except BskError:
            pass
