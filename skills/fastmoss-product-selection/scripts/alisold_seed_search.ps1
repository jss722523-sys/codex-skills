param(
    [Parameter(Mandatory = $true)][string]$Session,
    [Parameter(Mandatory = $true)][string]$ImageUrl,
    [int]$Top = 5,
    [string]$Bsk = ''
)

$ErrorActionPreference = 'Stop'
$env:BSK_AUTO_START = '0'
if (-not $Bsk) {
    $found = Get-Command bsk -ErrorAction SilentlyContinue
    if (-not $found) { throw 'bsk CLI not found. Pass -Bsk <path to bsk.exe>.' }
    $Bsk = $found.Source
}

$encoded = [uri]::EscapeDataString($ImageUrl)
$url = "https://www.alisold.com/plugin/search-image/result?url=$encoded&from=url"
& $Bsk navigate $url --session $Session --wait-until domcontentloaded --timeout 15s | Out-Null

$script = @'
(async()=>{
  const sleep=(ms)=>new Promise(r=>setTimeout(r,ms));
  const until=async(fn,ms=12000)=>{const end=Date.now()+ms;while(Date.now()<end){let v=null;try{v=fn()}catch(e){}if(v)return v;await sleep(200)}return null};
  return await until(()=>{
    const values=Array.from(document.querySelectorAll(`a[href*="detail.1688.com/offer/"]`)).map(a=>({href:a.href,text:a.innerText.trim()})).filter(x=>x.href&&x.text);
    return values.length?values:null;
  })||[];
})()
'@
$script = ($script -replace "\r?\n", " ")
$raw = (& $Bsk evaluate --session $Session --json $script --timeout 20s 2>&1) -join "`n"
$response = $raw | ConvertFrom-Json
if (-not $response.ok) { throw "evaluate failed: $raw" }
$result = [ordered]@{
    image_url = $ImageUrl
    search_method = 'alternate-image'
    detail_opened = $false
    evidence_grade = 'C'
    offers = @($response.value | Select-Object -First $Top | ForEach-Object {
        [pscustomobject]@{
            href = $_.href
            text = $_.text
            search_method = 'alternate-image'
            detail_opened = $false
            evidence_grade = 'C'
        }
    })
}
$result | ConvertTo-Json -Depth 8
