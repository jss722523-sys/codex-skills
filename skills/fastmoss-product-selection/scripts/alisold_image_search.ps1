param(
    [Parameter(Mandatory = $true)][string]$Session,
    [Parameter(Mandatory = $true)][string[]]$ProductIds,
    [Parameter(Mandatory = $true)][string]$OutputPath,
    [int]$Top = 5,
    [string]$Bsk = ''
)

$ErrorActionPreference = 'Stop'
$env:BSK_AUTO_START = '0'

if (-not $Bsk) {
    $found = Get-Command bsk -ErrorAction SilentlyContinue
    if ($found) {
        $Bsk = $found.Source
    } else {
        throw 'bsk CLI not found. Pass -Bsk <path to bsk.exe>.'
    }
}

$imageScript = @'
(async()=>{
  const sleep=(ms)=>new Promise(r=>setTimeout(r,ms));
  const until=async(fn,ms=10000)=>{const end=Date.now()+ms;while(Date.now()<end){let v=null;try{v=fn()}catch(e){}if(v)return v;await sleep(150)}return null};
  const image=await until(()=>{
    if(!location.pathname.includes(`/detail/__PRODUCT_ID__`)) return null;
    const candidates=Array.from(document.querySelectorAll(`main img`)).map(img=>({
      src:img.currentSrc||img.src,
      w:img.naturalWidth,
      h:img.naturalHeight,
      alt:img.alt||``,
      cls:String(img.className||``)
    })).filter(x=>x.src&&x.w>=180&&x.h>=180&&!x.cls.includes(`dashboardBanner`)&&x.alt!==`#`&&!x.src.includes(`/tt_shop/`));
    const preferred=candidates.find(x=>x.cls.includes(`cursor-pointer`)&&x.cls.includes(`aspect-square`));
    return preferred||null;
  },10000);
  if(!image) return null;
  return image;
})()
'@
$imageScript = ($imageScript -replace "\r?\n", " ")

$offerScript = @'
(async()=>{
  const sleep=(ms)=>new Promise(r=>setTimeout(r,ms));
  const until=async(fn,ms=12000)=>{const end=Date.now()+ms;while(Date.now()<end){let v=null;try{v=fn()}catch(e){}if(v)return v;await sleep(200)}return null};
  const links=await until(()=>{
    const values=Array.from(document.querySelectorAll(`a[href*="detail.1688.com/offer/"]`)).map(a=>({href:a.href,text:a.innerText.trim()})).filter(x=>x.href&&x.text);
    return values.length?values:null;
  });
  return links||[];
})()
'@
$offerScript = ($offerScript -replace "\r?\n", " ")

$results = @()
foreach ($productId in $ProductIds) {
    $record = [ordered]@{
        product_id = $productId
        fastmoss_url = "https://www.fastmoss.com/zh/e-commerce/detail/$productId"
        search_method = 'image'
        detail_opened = $false
        evidence_grade = 'C'
        image_url = $null
        alisold_url = $null
        offers = @()
        error = $null
    }
    try {
        & $Bsk navigate $record.fastmoss_url --session $Session --wait-until domcontentloaded --timeout 15s | Out-Null
        $productImageScript = $imageScript.Replace('__PRODUCT_ID__', $productId)
        $imageRaw = (& $Bsk evaluate --session $Session --json $productImageScript --timeout 20s 2>&1) -join "`n"
        $imageResponse = $imageRaw | ConvertFrom-Json
        if (-not $imageResponse.ok -or -not $imageResponse.value.src) {
            throw "image extraction failed: $imageRaw"
        }
        $record.image_url = $imageResponse.value.src
        $encoded = [uri]::EscapeDataString($record.image_url)
        $record.alisold_url = "https://www.alisold.com/plugin/search-image/result?url=$encoded&from=url"

        & $Bsk navigate $record.alisold_url --session $Session --wait-until domcontentloaded --timeout 15s | Out-Null
        $offerRaw = (& $Bsk evaluate --session $Session --json $offerScript --timeout 20s 2>&1) -join "`n"
        $offerResponse = $offerRaw | ConvertFrom-Json
        if (-not $offerResponse.ok) {
            throw "offer extraction failed: $offerRaw"
        }
        $record.offers = @($offerResponse.value | Select-Object -First $Top | ForEach-Object {
            [pscustomobject]@{
                href = $_.href
                text = $_.text
                search_method = 'image'
                detail_opened = $false
                evidence_grade = 'C'
            }
        })
    } catch {
        $record.error = $_.Exception.Message
    }
    $results += [pscustomobject]$record
    $results | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath $OutputPath -Encoding utf8
    Write-Output ("{0}: image={1} offers={2} err={3}" -f $productId, [bool]$record.image_url, $record.offers.Count, $record.error)
}
