# Render the ReCut Agent A3 poster.
#   poster.html  : design canvas is 3508 x 4961 px = 297 x 420 mm at 300 DPI (1 px = 1/300 in)
#   output       : recut-agent-poster-A3-300dpi.png  (3508 x 4961, 300 DPI metadata)
#                  recut-agent-poster-A3-print.pdf  (A3 page, 300 DPI bitmap, exact 1:1)
# Chrome needs named pipes, which the sandbox blocks (FATAL mojo), so run this elevated.
param(
  [switch]$SkipPdf,
  [switch]$SkipPng
)

$here   = Split-Path -Parent $MyInvocation.MyCommand.Path
$chrome = "C:\Program Files\Google\Chrome\Application\chrome.exe"
$html   = "file:///" + ($here -replace '\\','/') + "/poster.html"
$png    = Join-Path $here "recut-agent-poster-A3-300dpi.png"
$pdf    = Join-Path $here "recut-agent-poster-A3-print.pdf"
$py     = "C:\Users\cxy\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"

$profile = Join-Path $here ".chrome-profile"
New-Item -ItemType Directory -Force -Path $profile | Out-Null

if (-not $SkipPng) {
  Write-Host "== PNG 3508x4961 =="
  $common = @(
    "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars",
    "--no-first-run", "--no-default-browser-check", "--disable-breakpad",
    "--user-data-dir=$profile"
  )
  & $chrome @common "--force-device-scale-factor=1" "--window-size=3508,4961" `
    "--virtual-time-budget=6000" "--screenshot=$png" $html 2>&1 | Out-Null
}

Write-Host "== DPI metadata, size check, print PDF =="
& $py -c @"
import re
from PIL import Image

png = r'$png'
pdf = r'$pdf'
skip_pdf = '$SkipPdf' == 'True'

im = Image.open(png)
print('pixels :', im.size, im.mode)
assert im.size == (3508, 4961), im.size
im.save(png, dpi=(300, 300), optimize=True)

chk = Image.open(png)
dpi = chk.info.get('dpi')
mm = (chk.size[0] / dpi[0] * 25.4, chk.size[1] / dpi[1] * 25.4)
print('dpi    :', round(dpi[0], 2))
print('size   : %.2f x %.2f mm' % mm)
assert abs(mm[0] - 297) < 0.5 and abs(mm[1] - 420) < 0.5, mm

if not skip_pdf:
    chk.convert('RGB').save(pdf, 'PDF', resolution=300.0)
    raw = open(pdf, 'rb').read()
    pages = len(re.findall(rb'/Type\s*/Page[^s]', raw))
    box = [float(v) for v in re.findall(rb'/MediaBox\s*\[([^\]]*)\]', raw)[0].split()]
    w_pt, h_pt = box[2] - box[0], box[3] - box[1]
    print('pdf    :', len(raw), 'bytes,', pages, 'page(s)')
    print('pdf box: %.2f x %.2f mm' % (w_pt / 72 * 25.4, h_pt / 72 * 25.4))
    assert pages == 1, pages
    assert abs(w_pt - 841.89) < 1 and abs(h_pt - 1190.55) < 1, (w_pt, h_pt)
print('OK')
"@
Get-ChildItem $png, $pdf -ErrorAction SilentlyContinue | Select-Object Name, Length | Format-Table -AutoSize
