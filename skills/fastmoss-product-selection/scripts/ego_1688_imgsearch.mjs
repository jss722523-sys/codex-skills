// ego 版 1688 以图搜款：上传本地图片 → 点「搜索图片」→ 抓货源卡片
export async function run(cfg) {
  let task;
  if (cfg.spaceId == null) {
    task = await taskSpace("workbuddy");
  } else {
    const id = Number(cfg.spaceId);
    const entry = (await listTaskSpaces()).find((s) => Number(s.id) === id);
    if (!entry || entry.ownership === "user") task = await claimTaskSpace(id);
    else if (entry.ownership === "agentDelegatedToUser") task = await takeOverTaskSpace(id);
    else task = await taskSpace(id);
  }
  const managed = (await task.pages()).map((x) => x.label);
  const pick = cfg.page && managed.indexOf(cfg.page) >= 0 ? cfg.page : managed[managed.length - 1];
  const page = task.page(pick);
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const out = [];
  const ENTRY = cfg.entry || "https://air.1688.com/kapp/1688-search/pc-image-search/?tab=imageSearch";

  const pickFileInput = `(function(){
    var ins = Array.prototype.slice.call(document.querySelectorAll('input[type=file]'));
    if (!ins.length) return 'NONE';
    var v = ins.find(function(i){ return i.offsetParent !== null; }) || ins[0];
    v.setAttribute('data-ego-upload', '1');
    return 'OK:' + ins.length;
  })()`;

  const clickByText = (txt) => `(function(){
    var want = ${JSON.stringify(txt)};
    var els = Array.prototype.slice.call(document.querySelectorAll('button, div, span, a'));
    var hit = els.filter(function(e){
      return e.children.length === 0 && e.offsetParent && String(e.textContent).trim() === want;
    });
    if (!hit.length) return 'NO-BUTTON';
    hit[0].click();
    return 'CLICKED';
  })()`;

  const READ = `(function(){
    var body = document.body ? document.body.innerText : '';
    var punish = location.href.indexOf('_____tmd_____') >= 0 || location.href.indexOf('/punish') >= 0;
    var cap = punish || body.indexOf('安全验证') >= 0 || body.indexOf('验证码拦截') >= 0 || body.indexOf('拖动滑块') >= 0;
    var cards = [];
    Array.prototype.slice.call(document.querySelectorAll('[data-renderkey]')).forEach(function(c){
      var rk = c.getAttribute('data-renderkey') || '';
      var m = rk.match(/_(\\d{9,})/);
      if (!m) return;
      var im = c.querySelector('img');
      cards.push({
        id: m[1],
        txt: String(c.innerText || '').replace(/\\s+/g, ' ').slice(0, 400),
        img: im ? String(im.src).slice(0, 150) : ''
      });
    });
    return { cap: cap, n: cards.length, c: cards.slice(0, 15), url: location.href.slice(0, 120) };
  })()`;

  for (let i = 0; i < cfg.pairs.length; i++) {
    const { pid, img } = cfg.pairs[i];
    const rec = { pid, img, n: 0, cap: false, c: [], error: null };
    const t0 = Date.now();
    try {
      // 撞到滑块时 goto 会超时，先兜住再判风控
      try {
        await page.goto(ENTRY, { waitUntil: "commit", timeout: 40000 });
      } catch (e) { rec.gotoError = String(e).slice(0, 80); }
      await sleep(2500);

      const pre = await page.evaluate(`(function(){
        return { punish: location.href.indexOf('_____tmd_____') >= 0 || location.href.indexOf('/punish') >= 0,
                 files: document.querySelectorAll('input[type=file]').length };
      })()`);
      if (pre.punish) {
        rec.cap = true;
        rec.error = "punish-page";
        out.push(rec);
        if (cfg.progress) console.log("[1688] %s 撞到 1688 滑块验证页，停止", pid);
        break;
      }

      let found = "NONE";
      for (let k = 0; k < 4; k++) {
        found = await page.evaluate(pickFileInput);
        if (found !== "NONE") break;
        // 兜底：点上传引导文案，可能动态创建 input
        await page.evaluate(`(function(){
          var els = Array.prototype.slice.call(document.querySelectorAll('div,span,a,button'));
          var hit = els.filter(function(e){ return e.children.length === 0 && e.offsetParent && /从本地上传图片|上传图片|本地上传/.test(String(e.textContent).trim()); });
          if (hit.length) { hit[0].click(); return 'clicked'; }
          return 'none';
        })()`);
        await sleep(1200);
      }
      if (found === "NONE") {
        rec.error = "no_file_input";
      } else {
        await page.setInputFiles('input[data-ego-upload="1"]', img);
        await sleep(1200);
        const clicked = await page.evaluate(clickByText("搜索图片"));
        rec.clicked = clicked;

        let data = null;
        const end = Date.now() + 24000;
        while (Date.now() < end) {
          await sleep(1500);
          data = await page.evaluate(READ);
          if (data && (data.n > 0 || data.cap)) break;
        }
        if (data) { rec.n = data.n; rec.cap = data.cap; rec.c = data.c; rec.url = data.url; }
        else rec.error = "read_failed";
      }
    } catch (e) {
      rec.error = String(e).slice(0, 120);
    }
    rec.ms = Date.now() - t0;
    out.push(rec);
    if (cfg.progress) console.log("[1688] " + (i + 1) + "/" + cfg.pairs.length + " " + pid + " n=" + rec.n + " cap=" + rec.cap + " " + (rec.error || ""));
    if (rec.cap) { console.log("触发风控，停止跑批"); break; }
    if (i < cfg.pairs.length - 1) await sleep(cfg.gapMs || 3000);
  }

  await page.goto("https://www.fastmoss.com/zh/e-commerce/saleslist");
  return { rows: out };
}
