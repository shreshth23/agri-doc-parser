# Renders every figure in diagrams.html to png/<name>.png at 2x with headless Chrome.
# Run: powershell -File docs/final/diagrams/render_diagrams.ps1
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$chrome = "C:\Program Files\Google\Chrome\Application\chrome.exe"
$png = Join-Path $here "png"
New-Item -ItemType Directory -Force $png | Out-Null
$url = "file:///" + ((Join-Path $here "diagrams.html") -replace '\\', '/')
$figs = [ordered]@{ formulation = 285; arch = 520; pdf = 306; climate = 425; match = 440; coverage = 470;
                    soilflow = 98; soilvec = 436; gm = 395; traits = 395; funnel = 470 }
foreach ($name in $figs.Keys) {
    $out = Join-Path $png "$name.png"
    if (Test-Path $out) { Remove-Item $out -Confirm:$false }
    # headless Chrome now and then exits without writing the file, so retry
    for ($try = 1; $try -le 4 -and -not (Test-Path $out); $try++) {
        & $chrome --headless=new --disable-gpu --hide-scrollbars --force-device-scale-factor=2 `
            "--window-size=1180,$($figs[$name])" "--screenshot=$out" "$url#$name" 2>$null | Out-Null
    }
    if (Test-Path $out) { Write-Output "$name -> $out" } else { Write-Output "$name FAILED" }
}
