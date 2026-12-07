// ego 版 1688 offer 详情核验：逐条打开取标题/价格/起批/供应商文本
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
  console.log("[offer] 使用页面 " + pick);
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const rows = [];

  const EXTRACT = `(function(){
    var b = document.body ? document.body.innerText : '';
    var t = String(b).replace(/\\s+/g, ' ');
    var h1 = document.querySelector('h1');
    var imgs = Array.prototype.slice.call(document.images || []).filter(function(i){ return i.naturalWidth >= 300; }).length;
    var blocked = /验证码|安全验证|拖动滑块|访问受限/.test(t);
    return {
      title: String(document.title || '').slice(0, 200),
      h1: h1 ? String(h1.innerText).slice(0, 200) : '',
      blocked: blocked,
      imgs: imgs,
      text: t.slice(0, 3000)
    };
  })()`;

  for (let i = 0; i < cfg.pairs.length; i++) {
    const { pid, url } = cfg.pairs[i];
    const rec = { pid, url, blocked: null, error: null };
    for (let attempt = 1; attempt <= 3; attempt++) {
      try {
        await page.goto(url, { waitUntil: "commit", timeout: 40000 });
        await sleep(cfg.waitMs || 3000);
        const d = await page.evaluate(EXTRACT);
        Object.assign(rec, d);
        rec.attempt = attempt;
        if (!rec.blocked) break;
        await sleep(2500);
      } catch (e) {
        rec.error = String(e).slice(0, 120);
        await sleep(1500);
      }
    }
    rows.push(rec);
    if (cfg.progress) {
      console.log("[offer] " + (i + 1) + "/" + cfg.pairs.length + " " + pid + " blocked=" + rec.blocked + " imgs=" + rec.imgs + " " + (rec.error || ""));
    }
    if (i < cfg.pairs.length - 1) await sleep(cfg.gapMs || 1200);
  }

  await page.goto("https://www.fastmoss.com/zh/e-commerce/saleslist");
  return { rows };
}
