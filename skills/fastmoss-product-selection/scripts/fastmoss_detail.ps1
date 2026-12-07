param(
    [Parameter(Mandatory = $true)][string]$Session,
    [Parameter(Mandatory = $true)][string[]]$ProductIds,
    [Parameter(Mandatory = $true)][string]$OutputPath,
    [string]$Bsk = ''
)

# FastMoss 详情页单脚本核验。
# 把切周期、展开表格、读每日销量合并成一次页面内 evaluate，
# 内部用轮询等待替代固定 sleep，避免多次 CLI 往返。
#
# 注意（2026-10-26 修复）：JS 字符串一律用反引号，不含双引号；
# 传入 bsk 前把换行压成一行。原因是 PowerShell 5.1 向原生 exe 传参时
# 不转义内层双引号，bsk/clap 的 argv 解析会被 JS 里的 "main table" 之类炸开。

$ErrorActionPreference = 'Stop'
$env:BSK_AUTO_START = '0'
$results = @()

if (-not $Bsk) {
    $found = Get-Command bsk -ErrorAction SilentlyContinue
    if ($found) {
        $Bsk = $found.Source
    } else {
        $candidates = @(
            "$env:LOCALAPPDATA\.local\bin\bsk.exe",
            "$env:USERPROFILE\.local\bin\bsk.exe",
            "$env:USERPROFILE\.bsk\bin\bsk.exe"
        ) | Where-Object { Test-Path -LiteralPath $_ }
        if ($candidates.Count -eq 0) {
            throw 'bsk CLI not found. Install BrowserSkill CLI (https://github.com/Tencent/BrowserSkill) or pass -Bsk <path to bsk.exe>.'
        }
        $Bsk = $candidates[0]
    }
}

$script = @'
(async()=>{
  const sleep=(ms)=>new Promise(r=>setTimeout(r,ms));
  const until=async(fn,ms=12000)=>{const end=Date.now()+ms;while(Date.now()<end){let v=null;try{v=fn()}catch(e){}if(v)return v;await sleep(150)}return null};
  const main=()=>document.querySelector(`main`);
  const txt=()=>main()?main().innerText:``;
  const readRows=()=>{const t=document.querySelector(`main table`);if(!t)return[];return Array.from(t.querySelectorAll(`tbody tr`)).map(r=>Array.from(r.querySelectorAll(`td`)).map(c=>c.innerText.trim())).filter(r=>r.length>1&&/^20\d\d-\d\d-\d\d$/.test(r[0]))};
  const findByText=(label)=>{const w=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);let n;while(n=w.nextNode()){if(n.textContent.trim()===label){const p=n.parentElement;if(p&&p.offsetParent)return p}}return null};

  const info=await until(()=>{const t=txt();const m=t.match(/\u5546\u54c1\u5361\s*(\d+(?:\.\d+)?)%/);if(!m)return null;return{card:Number(m[1]),rating:(t.match(/\n(\d(?:\.\d)?)\n\/\n5\n/)||[])[1]||null,launch:(t.match(/\u9884\u4f30\u4e0a\u67b6\u65e5\u671f\uff1a\s*([0-9-]+)/)||[])[1]||null,reviews:(t.match(/\u8bc4\u8bba\u6570\uff1a\s*(\d+)/)||[])[1]||null,pageTitle:document.title||null}},25000);
  if(!info) return {error:`no-detail`};

  const radio7=document.querySelector(`input[type=radio][value='7']`);
  if(radio7&&!radio7.checked){const lbl=radio7.closest(`label`)||radio7.parentElement;if(lbl)lbl.click();}
  await until(()=>{const r=document.querySelector(`input[type=radio][value='7']`);return r&&r.checked},5000);
  await sleep(600);

  const toggle=findByText(`\u67e5\u770b\u8868\u683c`)||findByText(`\u67e5\u770b\u56fe\u8868`);
  if(toggle){toggle.click();await sleep(500);}

  let rows=await until(()=>{const r=readRows();return r&&r.length?r:null},8000);
  rows=rows||[];
  if(!rows.length) return {error:`no-daily-rows`,card:info.card,rating:info.rating,launch:info.launch};
  if(rows.length<7){
    const next=document.querySelector(`.ant-pagination-next button`)||document.querySelector(`.ant-pagination-next`);
    if(next&&!String(next.className).includes(`disabled`)){next.click();await sleep(700);const more=readRows()||[];rows=rows.concat(more.filter(r=>!rows.some(x=>x[0]===r[0])))}
  }
  return {card:info.card,rating:info.rating,launch:info.launch,days:rows.map(r=>({date:r[0],units:r[1]}))};
})()
'@

# 压成一行再传：原生 exe 传参对含引号/换行的字符串不可靠
$script = ($script -replace "\r?\n", " ")

foreach ($productId in $ProductIds) {
    $record = [ordered]@{ product_id = $productId; error = $null; rating = $null; reviews = $null; card_share = $null; days = @(); launch = $null; page_title = $null }
    for ($attempt = 1; $attempt -le 3; $attempt++) {
        try {
            $url = "https://www.fastmoss.com/zh/e-commerce/detail/$productId"
            & $Bsk navigate $url --session $Session | Out-Null
            $raw = (& $Bsk evaluate --session $Session --json $script --timeout 40s 2>&1) -join "`n"
            $response = $raw | ConvertFrom-Json
            if (-not $response.ok) { throw "evaluate failed: $raw" }
            $value = $response.value
            if ($value.error) { throw $value.error }
            $record.rating = $value.rating
            $record.reviews = $value.reviews
            $record.card_share = $value.card
            $record.launch = $value.launch
            $record.page_title = $value.pageTitle
            $record.days = @($value.days)
            $record.error = $null
            break
        } catch {
            $record.error = $_.Exception.Message
            if ($attempt -lt 3) {
                Write-Output ("{0}: attempt {1} failed ({2}), retrying..." -f $productId, $attempt, ($record.error -replace '\s+', ' '))
                Start-Sleep -Seconds (2 * $attempt)
            }
        }
    }
    $results += [pscustomobject]$record
    $results | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $OutputPath -Encoding utf8
    Write-Output ("{0}: rating={1} share={2} days={3} err={4}" -f $productId, $record.rating, $record.card_share, $record.days.Count, $record.error)
}
