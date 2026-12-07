param(
    [Parameter(Mandatory = $true)][string]$Session,
    [Parameter(Mandatory = $true)][string]$InputJson,
    [Parameter(Mandatory = $true)][string]$OutputPath,
    [string]$Bsk = ''
)

$ErrorActionPreference = 'Stop'
$env:BSK_AUTO_START = '0'
if (-not $Bsk) {
    $found = Get-Command bsk -ErrorAction SilentlyContinue
    if (-not $found) { throw 'bsk CLI not found. Pass -Bsk <path to bsk.exe>.' }
    $Bsk = $found.Source
}

$items = Get-Content -Raw -LiteralPath $InputJson | ConvertFrom-Json
$script = @'
(async()=>{
  const sleep=(ms)=>new Promise(r=>setTimeout(r,ms));
  const until=async(fn,ms=12000)=>{const end=Date.now()+ms;while(Date.now()<end){let v=null;try{v=fn()}catch(e){}if(v)return v;await sleep(200)}return null};
  const moqPattern=/(\d+(?:\.\d+)?)\s*(件|个|只|双|条|副|套|包|盒|袋|箱|支|片|张|卷|瓶|罐|把|台|对|组|pcs?|pieces?|sets?|packs?)\s*(?:起批|起订)/i;
  const opened=await until(()=>{
    const body=document.body?.innerText||``;
    const hasProduct=body.length>500&&(/[¥￥]/.test(body)||moqPattern.test(body));
    return hasProduct?body:null;
  },12000);
  const body=opened||document.body?.innerText||``;
  const captcha=location.href.includes(`/_____tmd_____/punish`)||/验证码|安全验证|滑动验证/.test(document.title||``)||!!document.querySelector(`#nc_1_wrapper,.nc-container,.J_MIDDLEWARE_FRAME_WIDGET,iframe[src*="punish"]`);
  const moqMatch=body.match(moqPattern);
  if(captcha){
    return {blocked:true,detail_opened:false,url:location.href,title:document.title};
  }
  const images=Array.from(document.querySelectorAll(`img`)).map(i=>({src:i.currentSrc||i.src,w:i.naturalWidth,h:i.naturalHeight,alt:i.alt||``})).filter(x=>x.src.includes(`cbu01.alicdn.com`)&&x.w>=300&&x.h>=300).slice(0,8);
  const shopLink=Array.from(document.querySelectorAll(`a`)).find(a=>(a.innerText||``).includes(`主营：`)||(a.innerText||``).includes(`入驻`));
  const h1=document.querySelector(`h1`);
  const invalid=/商品不存在|已下架|页面不存在/.test(body);
  const detailOpened=location.hostname.includes(`1688.com`)&&location.pathname.includes(`/offer/`)&&body.length>500&&!invalid&&(moqMatch||/[¥￥]/.test(body));
  return {
    blocked:false,
    detail_opened:detailOpened,
    url:location.href,
    title:(h1?.innerText||document.title||``).trim(),
    shop:(shopLink?.innerText||``).trim(),
    moq:moqMatch?moqMatch[0]:``,
    moq_value:moqMatch?Number(moqMatch[1]):null,
    moq_unit:moqMatch?moqMatch[2]:``,
    images,
    body:body.slice(0,12000)
  };
})()
'@
$script = ($script -replace "\r?\n", " ")

$results = @()
foreach ($item in $items) {
    $record = [ordered]@{
        product_id = $item.product_id
        candidate_title = $item.candidate_title
        offer_url = $item.offer_url
        blocked = $false
        detail_opened = $false
        evidence_grade = $null
        offer_id = $null
        final_url = $null
        title = $null
        shop = $null
        moq = $null
        moq_value = $null
        moq_unit = $null
        images = @()
        body = $null
        error = $null
    }
    try {
        if ([string]::IsNullOrWhiteSpace([string]$item.offer_url)) {
            $record.error = 'no matching 1688 offer selected'
            $results += [pscustomobject]$record
            $results | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath $OutputPath -Encoding utf8
            Write-Output ("{0}: no offer url selected" -f $record.product_id)
            continue
        }
        & $Bsk navigate $item.offer_url --session $Session --wait-until domcontentloaded --timeout 15s | Out-Null
        $raw = (& $Bsk evaluate --session $Session --json $script --timeout 20s 2>&1) -join "`n"
        $response = $raw | ConvertFrom-Json
        if (-not $response.ok) { throw "detail extraction failed: $raw" }
        $value = $response.value
        $record.blocked = [bool]$value.blocked
        $record.detail_opened = [bool]$value.detail_opened
        $record.evidence_grade = if ($value.detail_opened) { 'A' } else { $null }
        $record.final_url = $value.url
        $record.title = $value.title
        $record.shop = $value.shop
        $record.moq = $value.moq
        $record.moq_value = $value.moq_value
        $record.moq_unit = $value.moq_unit
        if ([string]$value.url -match '/offer/(\d+)\.html') { $record.offer_id = $Matches[1] }
        $record.images = @($value.images)
        $record.body = $value.body
        if ($record.blocked) { $record.error = '1688 security verification required' }
    } catch {
        $record.error = $_.Exception.Message
    }
    $results += [pscustomobject]$record
    $results | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath $OutputPath -Encoding utf8
    Write-Output ("{0}: opened={1} blocked={2} moq={3} title={4} err={5}" -f $record.product_id, $record.detail_opened, $record.blocked, $record.moq, $record.title, $record.error)
    if ($record.blocked) { break }
}
