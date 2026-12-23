# Run by start.bat when a tool is missing: offers to install it with one click.
# Exits with 1 when the program cannot start afterwards.
Add-Type -AssemblyName System.Windows.Forms
$zh = (Get-UICulture).Name -like 'zh*'
function Say($c, $e) { if ($zh) { $c } else { $e } }
function Tell($text, $buttons, $icon) {
    # An invisible topmost owner, or the message opens behind other windows.
    $top = New-Object System.Windows.Forms.Form -Property @{ TopMost = $true }
    [System.Windows.Forms.MessageBox]::Show($top, $text, (Say '日本直播即時翻譯' 'Japan Live Translate'), $buttons, $icon)
}
function Get-Missing {
    # Tools installed a moment ago are only on the PATH that new programs get.
    $env:Path += ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
    # MB: download size in December 2026; it changes a little with each version.
    foreach ($t in @(
        @{ Name = 'uv'; Command = 'uv'; Id = 'astral-sh.uv'; MB = 16 },
        @{ Name = 'llama.cpp'; Command = 'llama-server'; Id = 'ggml.llamacpp'; MB = 31 }
    )) { if (-not (Get-Command $t.Command -ErrorAction SilentlyContinue)) { $t } }
}

$missing = @(Get-Missing)
if (-not $missing) { exit 0 }
$names = ($missing | ForEach-Object { '  - ' + $_.Name }) -join "`n"
if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
    [void](Tell ((Say "缺少以下工具：`n$names`n`n這台電腦沒有 winget，無法自動安裝。請先從 Microsoft Store 安裝「應用程式安裝程式」，再重新開啟 start.bat。" `
        "These tools are missing:`n$names`n`nThis PC has no winget to install them with. Get App Installer from the Microsoft Store, then open start.bat again.")) 'OK' 'Warning')
    exit 1
}
$sizes = ($missing | ForEach-Object { "  - $($_.Name) ($($_.MB) MB)" }) -join "`n"
$total = ($missing | ForEach-Object { $_.MB } | Measure-Object -Sum).Sum
$answer = Tell ((Say "需要先安裝以下工具：`n$sizes`n`n共需下載約 $total MB。`n按「確定」自動下載並安裝，並同意它們的授權條款。" `
    "These tools are needed first:`n$sizes`n`nAbout $total MB to download in total.`nPress OK to download and install them and to accept their licence terms.")) 'OKCancel' 'Information'
if ($answer -ne 'OK') { exit 1 }

foreach ($t in $missing) {
    Write-Host (Say "正在安裝 $($t.Name)…" "Installing $($t.Name)...")
    winget install --id $t.Id --exact --source winget --accept-source-agreements --accept-package-agreements
}
$missing = @(Get-Missing)
if ($missing) {
    $names = ($missing | ForEach-Object { '  - ' + $_.Name }) -join "`n"
    [void](Tell ((Say "以下工具沒有安裝成功：`n$names`n`n請確認網路連線，再重新開啟 start.bat。" `
        "These tools could not be installed:`n$names`n`nCheck the internet connection, then open start.bat again.")) 'OK' 'Error')
    exit 1
}
