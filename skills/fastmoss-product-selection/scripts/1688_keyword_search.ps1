param(
    [Parameter(Mandatory = $true)][string]$Session,
    [Parameter(Mandatory = $true)][string]$Query,
    [Parameter(Mandatory = $true)][string]$OutputPath,
    [int]$Top = 10,
    [string]$Bsk = ''
)

$ErrorActionPreference = 'Stop'
$env:BSK_AUTO_START = '0'
if (-not $Bsk) {
    $found = Get-Command bsk -ErrorAction SilentlyContinue
    if (-not $found) { throw 'bsk CLI not found. Pass -Bsk <path to bsk.exe>.' }
    $Bsk = $found.Source
}

$encoded = [uri]::EscapeDataString($Query)
$url = "https://s.1688.com/selloffer/offer_search.htm?keywords=$encoded&charset=utf8"
& $Bsk navigate $url --session $Session --wait-until domcontentloaded --timeout 15s | Out-Null

$script = @'
(async()=>{
  const sleep=(ms)=>new Promise(r=>setTimeout(r,ms));
  const until=async(fn,ms=12000)=>{const end=Date.now()+ms;while(Date.now()<end){let v=null;try{v=fn()}catch(e){}if(v)return v;await sleep(200)}return null};
  const values=await until(()=>{
    const values=Array.from(document.querySelectorAll(`a[href*="detail.1688.com/offer/"]`))
      .map(a=>({href:a.href,text:a.innerText.trim()}))
      .filter(x=>x.href&&x.text);
    return values.length?values:null;
  },15000)||[];
  const blocked=location.href.includes(`/_____tmd_____/punish`)||/验证码|安全验证|滑动验证/.test(document.title||``)||!!document.querySelector(`#nc_1_wrapper,.nc-container,.J_MIDDLEWARE_FRAME_WIDGET`);
  return {blocked, final_url:location.href, offers:values};
})()
'@
$script = ($script -replace "\r?\n", " ")
$raw = (& $Bsk evaluate --session $Session --json $script --timeout 20s 2>&1) -join "`n"
$response = $raw | ConvertFrom-Json
if (-not $response.ok) { throw "keyword search failed: $raw" }

$result = [ordered]@{
    query = $Query
    search_url = $url
    search_method = 'keyword_utf8'
    detail_opened = $false
    evidence_grade = 'C'
    blocked = [bool]$response.value.blocked
    final_url = $response.value.final_url
    offers = @($response.value.offers | Select-Object -First $Top | ForEach-Object {
        [pscustomobject]@{
            href = $_.href
            text = $_.text
            search_method = 'keyword_utf8'
            detail_opened = $false
            evidence_grade = 'C'
        }
    })
}
$result | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $OutputPath -Encoding utf8
Write-Output ("query={0} offers={1}" -f $Query, $result.offers.Count)
