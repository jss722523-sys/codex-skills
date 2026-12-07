import fs from 'node:fs/promises';
import { classifySourcePage, mayResume, gateRecord, offerIdFromUrl, evidenceUrl } from './source-access-guard.mjs';

const readJson=async path=>{try{return JSON.parse(await fs.readFile(path,'utf8'));}catch(e){if(e.code==='ENOENT')return null;throw e;}};
const writeJson=(path,value)=>fs.writeFile(path,JSON.stringify(value,null,2));

// The caller supplies the existing Ego TaskSpace/Page; this module never launches another browser.
export async function runSourceBatch({root,task,page,extractSource,maxItems=5}) {
  if(!Number.isInteger(maxItems)||maxItems<1||maxItems>5)throw Error('Use a bounded batch of 1-5 items');
  const scope=await readJson(root+'/scope.json');
  if(!scope?.items?.length||scope.count!==scope.items.length||new Set(scope.items.map(r=>r.id)).size!==scope.items.length)
    throw Error('Locked scope mismatch');
  const scopeCount=scope.items.length;
  const allowed=new Set(scope.items.map(r=>String(r.sourceId)));
  const statePath=root+'/source-access-state.json';
  let block=await readJson(statePath);
  if(!block){const previous=await readJson(root+'/browser-block-current.json');
    if(previous){const kind=classifySourcePage(previous).kind;
      if(['access_denied','captcha','login_required'].includes(kind))block=gateRecord(previous,{kind},previous);}}
  const observe=()=>page.evaluate('('+extractSource.toString()+')()');
  let current=await observe();
  const decision=mayResume(block,current,allowed);
  let sourceNavigationAttempts=0,processed=0,usable=0,homeNavigationAttempts=0;
  async function finishBlocked(record,reason){
    await writeJson(statePath,record);
    // A denial page has no solvable slider. Park on the normal home page, retaining the block.
    if(record.kind==='access_denied'&&classifySourcePage(current).kind==='access_denied'){
      homeNavigationAttempts++;
      try{await page.goto('https://www.1688.com/',{waitUntil:'domcontentloaded',timeout:20000});}catch{}
    }
    const result={status:'blocked',reason,gate:record.kind,sourceId:record.sourceId,
      sourceNavigationAttempts,homeNavigationAttempts,processed,usable,scopeCount,
      currentUrl:evidenceUrl(await page.url()),spaceId:task.spaceId,page:page.label,
      handoff:true,updated_at:new Date().toISOString()};
    await writeJson(root+'/source-batch-result.json',result);
    await task.handOff();return result;
  }
  if(!decision.allowed){
    const state=classifySourcePage(current);
    const record=['access_denied','captcha','login_required'].includes(state.kind)
      ?gateRecord(current,state,block||{}):block;
    return finishBlocked(record,decision.reason);
  }
  if(decision.clearSavedBlock){await writeJson(statePath,{kind:'restored',blocked:false,
    restoredSourceId:offerIdFromUrl(current.url),verified_at:new Date().toISOString()});}
  if(classifySourcePage(current).ready&&allowed.has(offerIdFromUrl(current.url))){
    current.url=evidenceUrl(current.url);
    await writeJson(root+'/source/'+offerIdFromUrl(current.url)+'.json',current);
  }
  for(const row of scope.items){
    if(processed>=maxItems)break;
    if(await readJson(root+'/stop-request.json'))return {status:'stopped',sourceNavigationAttempts,processed};
    const existing=await readJson(root+'/source/'+row.sourceId+'.json');
    if(existing&&classifySourcePage(existing,row.sourceId).ready)continue;
    if(offerIdFromUrl(row.sourceLink)!==row.sourceId)throw Error('Source URL identity mismatch');
    sourceNavigationAttempts++;
    try{
      await page.goto(row.sourceLink,{waitUntil:'domcontentloaded',timeout:20000});
      current=await observe();
      let state=classifySourcePage(current,row.sourceId);
      if(['access_denied','captcha','login_required'].includes(state.kind))
        return finishBlocked(gateRecord(current,state,row),state.kind);
      if(!state.ready){
        await page.waitForFunction(()=>/验证码|验证拦截|安全验证|请登录/.test(document.title)||document.body?.innerText?.length>700,
          undefined,{timeout:12000});
        current=await observe();state=classifySourcePage(current,row.sourceId);
      }
      if(['access_denied','captcha','login_required'].includes(state.kind))
        return finishBlocked(gateRecord(current,state,row),state.kind);
      current.url=evidenceUrl(current.url);
      await writeJson(root+'/source/'+row.sourceId+'.json',current);
      processed++;usable+=Number(state.ready);
    }catch(e){
      current=await observe();const state=classifySourcePage(current,row.sourceId);
      if(['access_denied','captcha','login_required'].includes(state.kind))
        return finishBlocked(gateRecord(current,state,row),state.kind);
      await writeJson(root+'/source/'+row.sourceId+'.json',{url:evidenceUrl(current.url),title:current.title,
        status:'read_failed',failure_type:e.name,captured_at:new Date().toISOString()});processed++;
    }
  }
  const result={status:'batch_finished',sourceNavigationAttempts,processed,usable,scopeCount,
    fullFieldVerified:false,updated_at:new Date().toISOString()};
  await writeJson(root+'/source-batch-result.json',result);return result;
}
