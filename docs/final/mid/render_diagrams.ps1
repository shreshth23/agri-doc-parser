# Renders every figure in diagrams.html to png/<name>.png at 2x, transparent background, with headless Chrome.
# Run: powershell -File docs/final/mid/render_diagrams.ps1
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$chrome = "C:\Program Files\Google\Chrome\Application\chrome.exe"
$png = Join-Path $here "png"
New-Item -ItemType Directory -Force $png | Out-Null
$url = "file:///" + ((Join-Path $here "diagrams.html") -replace '\\', '/')
# name = (width, height) in CSS px
$figs = [ordered]@{ formulation = @(1180, 285); arch = @(1180, 520); pdf = @(1180, 306); climate = @(1180, 425);
                    climsim = @(1180, 470); soilflow = @(1180, 98); soilvec = @(800, 452); gm = @(640, 470); kcurve = @(1180, 470); rulechain = @(1180, 390) }
foreach ($name in $figs.Keys) {
    $out = Join-Path $png "$name.png"
    if (Test-Path $out) { Remove-Item $out -Confirm:$false }
    $w, $h = $figs[$name][0], $figs[$name][1]
    # headless Chrome now and then exits without writing the file, so retry
    for ($try = 1; $try -le 4 -and -not (Test-Path $out); $try++) {
        & $chrome --headless=new --disable-gpu --hide-scrollbars --force-device-scale-factor=2 `
            --default-background-color=00000000 "--window-size=$w,$h" "--screenshot=$out" "$url#$name" 2>$null | Out-Null
    }
    if (Test-Path $out) { Write-Output "$name -> $out" } else { Write-Output "$name FAILED" }
}
