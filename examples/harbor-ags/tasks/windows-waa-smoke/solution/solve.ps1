$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$utf8 = New-Object System.Text.UTF8Encoding($false)

function Write-Utf8([string]$Path, [string]$Text) {
    $dir = [System.IO.Path]::GetDirectoryName($Path)
    if ($dir) { [void][System.IO.Directory]::CreateDirectory($dir) }
    [System.IO.File]::WriteAllText($Path, $Text, $utf8)
}

$app = 'C:\app'
$agent = 'C:\logs\agent'
$cwd = (Get-Location).Path
$os = Get-CimInstance Win32_OperatingSystem
$proc = Get-Process -Id $PID

$info = @(
    "os=$($os.Caption)"
    "version=$($os.Version)"
    "build=$($os.BuildNumber)"
    "user=$([Environment]::UserName)"
    "session=$($proc.SessionId)"
    "interactive=$([Environment]::UserInteractive)"
    "powershell=$($PSVersionTable.PSVersion)"
    "cwd=$cwd"
    "task_env=$($env:HARBOR_TASK_ENV)"
)
Write-Utf8 (Join-Path $agent '系统信息.txt') (($info -join "`r`n") + "`r`n")
foreach ($line in $info) { Write-Output "system: $line" }

# Exit code propagation from a child process.
& cmd.exe /d /c "exit /b 7"
$childExit = $LASTEXITCODE

Write-Output 'stdout-marker: 中文标准输出 OK'
[Console]::Error.WriteLine('stderr-marker: 中文标准错误 OK')

# Read the input uploaded from environment/ (Unicode + space path).
$inputPath = Join-Path $app '资料 目录\输入 数据.txt'
$inputText = [System.IO.File]::ReadAllText($inputPath, [System.Text.Encoding]::UTF8)
$lines = @($inputText -split "`r?`n" | Where-Object { $_.Trim() -ne '' })
$first = $lines[0]

$record = [ordered]@{
    cwd = $cwd
    task_env = $env:HARBOR_TASK_ENV
    child_exit = $childExit
    input_chars = $inputText.Length
    input_lines = $lines.Count
    input_first = $first
}
Write-Utf8 (Join-Path $app '输出 目录\检查 输入.json') ($record | ConvertTo-Json)

$resultText = @(
    "输入字符数=$($inputText.Length)"
    "非空行数=$($lines.Count)"
    "第一行=$first"
    "工作目录=$cwd"
    "任务环境变量=$($env:HARBOR_TASK_ENV)"
    "子进程退出码=$childExit"
) -join "`r`n"
Write-Utf8 (Join-Path $app '输出 目录\结果 文件.txt') ($resultText + "`r`n")

# Interactive desktop: Notepad, clipboard paste of Chinese text, Ctrl+S, screenshots.
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
Add-Type @"
using System; using System.Runtime.InteropServices;
public class HarborNative { [DllImport("user32.dll")] public static extern void mouse_event(uint f, uint dx, uint dy, uint d, UIntPtr e); }
"@

function Save-Screen([string]$Path) {
    $bounds = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
    $bmp = New-Object System.Drawing.Bitmap($bounds.Width, $bounds.Height)
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.CopyFromScreen(0, 0, 0, 0, $bmp.Size)
    $dir = [System.IO.Path]::GetDirectoryName($Path)
    if ($dir) { [void][System.IO.Directory]::CreateDirectory($dir) }
    $bmp.Save($Path, [System.Drawing.Imaging.ImageFormat]::Png)
    $g.Dispose()
    $bmp.Dispose()
}

$guiText = "Harbor Windows GUI 验收`r`n中文粘贴: 第一行，第二行，标点符号。`r`nEnglish line 123"
$notePath = Join-Path $app '记事本 笔记.txt'
if (Test-Path -LiteralPath $notePath) { Remove-Item -LiteralPath $notePath -Force }
Get-Process notepad -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Milliseconds 500

Start-Process -FilePath 'notepad.exe'
Start-Sleep -Seconds 3
$np = Get-Process notepad -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowHandle -ne 0 } | Select-Object -First 1
$ws = New-Object -ComObject WScript.Shell
$activated = $false
if ($np) { $activated = $ws.AppActivate($np.Id) }
Write-Output "notepad-activated=$activated title=$($np.MainWindowTitle)"
Start-Sleep -Milliseconds 800

[System.Windows.Forms.Cursor]::Position = New-Object System.Drawing.Point(500, 350)
Start-Sleep -Milliseconds 200
[HarborNative]::mouse_event(2, 0, 0, 0, [UIntPtr]::Zero)
[HarborNative]::mouse_event(4, 0, 0, 0, [UIntPtr]::Zero)
Start-Sleep -Milliseconds 300

Set-Clipboard -Value $guiText
Start-Sleep -Milliseconds 300
[System.Windows.Forms.SendKeys]::SendWait('^v')
Start-Sleep -Seconds 1
Save-Screen (Join-Path $agent '桌面 截图-输入.png')

[System.Windows.Forms.SendKeys]::SendWait('^s')
Start-Sleep -Seconds 2
Set-Clipboard -Value $notePath
Start-Sleep -Milliseconds 300
[System.Windows.Forms.SendKeys]::SendWait('^v')
Start-Sleep -Milliseconds 500
[System.Windows.Forms.SendKeys]::SendWait('{ENTER}')
Start-Sleep -Seconds 2
Save-Screen (Join-Path $agent '桌面 截图-已保存.png')

$saved = Test-Path -LiteralPath $notePath
$title = ''
$after = Get-Process notepad -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowTitle } | Select-Object -First 1
if ($after) { $title = $after.MainWindowTitle }
Write-Output "notepad-saved=$saved title=$title path=$notePath"
Get-Process notepad -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue

Write-Output 'solve-done'
exit 0
