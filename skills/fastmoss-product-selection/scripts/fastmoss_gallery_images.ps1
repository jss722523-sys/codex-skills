param(
    [Parameter(Mandatory = $true)][string]$Session,
    [Parameter(Mandatory = $true)][string[]]$ProductIds,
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

$script = @'
(async()=>{
  const sleep=(ms)=>new Promise(r=>setTimeout(r,ms));
  const until=async(fn,ms=10000)=>{const end=Date.now()+ms;while(Date.now()<end){let v=null;try{v=fn()}catch(e){}if(v)return v;await sleep(200)}return null};
  const images=await until(()=>{
    if(!location.pathname.includes(`/detail/__PRODUCT_ID__`)) return null;
    const values=Array.from(document.querySelectorAll(`main img`)).map(img=>({
      alt:img.alt||``,
      src:img.currentSrc||img.src,
      w:img.naturalWidth,
      h:img.naturalHeight
    })).filter(x=>x.src&&x.src.includes(`/tt_product/`)&&x.w>=250&&x.h>=250);
    return values.length?values:null;
  })||[];
  const seen=new Set();
  return images.filter(x=>{if(seen.has(x.src))return false;seen.add(x.src);return true});
})()
'@
$script = ($script -replace "\r?\n", " ")

$results = @()
foreach ($productId in $ProductIds) {
    $record = [ordered]@{ product_id = $productId; images = @(); error = $null }
    try {
        & $Bsk navigate "https://www.fastmoss.com/zh/e-commerce/detail/$productId" --session $Session --wait-until domcontentloaded --timeout 15s | Out-Null
        $productScript = $script.Replace('__PRODUCT_ID__', $productId)
        $raw = (& $Bsk evaluate --session $Session --json $productScript --timeout 20s 2>&1) -join "`n"
        $response = $raw | ConvertFrom-Json
        if (-not $response.ok) { throw "gallery extraction failed: $raw" }
        $record.images = @($response.value)
    } catch {
        $record.error = $_.Exception.Message
    }
    $results += [pscustomobject]$record
    $results | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $OutputPath -Encoding utf8
    Write-Output ("{0}: images={1} err={2}" -f $productId, $record.images.Count, $record.error)
}
