$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$utf8 = New-Object System.Text.UTF8Encoding($false)

function Write-Utf8([string]$Path, [string]$Text) {
    $dir = [System.IO.Path]::GetDirectoryName($Path)
    if ($dir) { [void][System.IO.Directory]::CreateDirectory($dir) }
    [System.IO.File]::WriteAllText($Path, $Text, $utf8)
}

$script:failed = 0
$script:report = New-Object System.Collections.ArrayList
function Check([string]$Name, [bool]$Ok, [string]$Detail) {
    if (-not $Ok) { $script:failed++ }
    $status = if ($Ok) { 'PASS' } else { 'FAIL' }
    [void]$script:report.Add(("{0} {1} :: {2}" -f $status, $Name, $Detail))
    Write-Output ("CHECK {0} {1} :: {2}" -f $status, $Name, $Detail)
}

$app = 'C:\app'
$verifier = 'C:\logs\verifier'
$tests = 'C:\tests'
$expectedEnv = '任务环境变量-值 42'

# 1. Independent recomputation from the task input.
$inputPath = Join-Path $app '资料 目录\输入 数据.txt'
Check 'input-exists' (Test-Path -LiteralPath $inputPath) $inputPath
$inputText = ''
if (Test-Path -LiteralPath $inputPath) {
    $inputText = [System.IO.File]::ReadAllText($inputPath, [System.Text.Encoding]::UTF8)
}
$lines = @($inputText -split "`r?`n" | Where-Object { $_.Trim() -ne '' })
$first = ''
if ($lines.Count -gt 0) { $first = $lines[0] }

# 2. Result file produced by the solution.
$resultPath = Join-Path $app '输出 目录\结果 文件.txt'
Check 'result-exists' (Test-Path -LiteralPath $resultPath) $resultPath
$resultText = ''
if (Test-Path -LiteralPath $resultPath) {
    $resultText = [System.IO.File]::ReadAllText($resultPath, [System.Text.Encoding]::UTF8)
}
$resultLines = @($resultText -split "`r?`n")
Check 'result-chars' ($resultLines -contains "输入字符数=$($inputText.Length)") "expect=$($inputText.Length)"
Check 'result-lines' ($resultLines -contains "非空行数=$($lines.Count)") "expect=$($lines.Count)"
Check 'result-first' ($resultLines -contains "第一行=$first") "expect=$first"
Check 'result-cwd' ($resultLines -contains '工作目录=C:\app') 'expect=C:\app'
Check 'result-env' ($resultLines -contains "任务环境变量=$expectedEnv") "expect=$expectedEnv"
Check 'result-child-exit' ($resultLines -contains '子进程退出码=7') 'expect=7'

# 3. JSON record produced by the solution.
$jsonPath = Join-Path $app '输出 目录\检查 输入.json'
$record = $null
if (Test-Path -LiteralPath $jsonPath) {
    $record = [System.IO.File]::ReadAllText($jsonPath, [System.Text.Encoding]::UTF8) | ConvertFrom-Json
}
Check 'json-exists' ($null -ne $record) $jsonPath
if ($null -ne $record) {
    Check 'json-cwd' ($record.cwd -eq 'C:\app') "actual=$($record.cwd)"
    Check 'json-env' ($record.task_env -eq $expectedEnv) "actual=$($record.task_env)"
    Check 'json-child-exit' ([int]$record.child_exit -eq 7) "actual=$($record.child_exit)"
    Check 'json-chars' ([int]$record.input_chars -eq $inputText.Length) "actual=$($record.input_chars)"
    Check 'json-lines' ([int]$record.input_lines -eq $lines.Count) "actual=$($record.input_lines)"
    Check 'json-first' ($record.input_first -eq $first) "actual=$($record.input_first)"
}

# 4. Oracle stdout/stderr captured by Harbor and system information.
$oraclePath = 'C:\logs\agent\oracle.txt'
Check 'oracle-exists' (Test-Path -LiteralPath $oraclePath) $oraclePath
$oracle = ''
if (Test-Path -LiteralPath $oraclePath) {
    $oracle = [System.IO.File]::ReadAllText($oraclePath, [System.Text.Encoding]::UTF8)
}
Check 'oracle-stdout' ($oracle.Contains('stdout-marker: 中文标准输出 OK')) 'stdout marker'
Check 'oracle-stderr' ($oracle.Contains('stderr-marker: 中文标准错误 OK')) 'stderr marker'
Check 'oracle-cwd' ($oracle.Contains('system: cwd=C:\app')) 'system cwd line'
$sysPath = 'C:\logs\agent\系统信息.txt'
$sys = ''
if (Test-Path -LiteralPath $sysPath) {
    $sys = [System.IO.File]::ReadAllText($sysPath, [System.Text.Encoding]::UTF8)
}
Check 'system-os' ($sys -match 'os=Microsoft Windows Server 2025') 'Windows Server 2025'
Check 'system-interactive' ($sys.Contains('interactive=True')) 'interactive desktop'
Check 'system-session' ($sys -match 'session=[1-9]') 'non-zero session'
Check 'system-env' ($sys.Contains("task_env=$expectedEnv")) 'task env visible'

# 5. Notepad saved file compared with the verifier's own expected text.
$notePath = Join-Path $app '记事本 笔记.txt'
$expectedPath = Join-Path $tests 'expected\记事本 期望.txt'
$expected = [System.IO.File]::ReadAllText($expectedPath, [System.Text.Encoding]::UTF8)
$expectedNorm = $expected.Replace("`r`n", "`n").TrimEnd("`n")
Check 'notepad-exists' (Test-Path -LiteralPath $notePath) $notePath
$noteNorm = ''
if (Test-Path -LiteralPath $notePath) {
    $note = [System.IO.File]::ReadAllText($notePath, [System.Text.Encoding]::UTF8)
    $noteNorm = $note.Replace("`r`n", "`n").TrimEnd("`n")
}
Check 'notepad-content' ($noteNorm -eq $expectedNorm) ("actual=" + ($noteNorm -replace "`n", ' / '))

# 6. Screenshots are real PNG files.
$shots = @(
    'C:\logs\agent\桌面 截图-输入.png',
    'C:\logs\agent\桌面 截图-已保存.png'
)
foreach ($shot in $shots) {
    $ok = $false
    $size = 0
    if (Test-Path -LiteralPath $shot) {
        $bytes = [System.IO.File]::ReadAllBytes($shot)
        $size = $bytes.Length
        $ok = ($size -gt 5000) -and ($bytes[0] -eq 0x89) -and ($bytes[1] -eq 0x50) -and ($bytes[2] -eq 0x4E) -and ($bytes[3] -eq 0x47)
    }
    Check ("screenshot:" + [System.IO.Path]::GetFileName($shot)) $ok "bytes=$size"
}

# 7. Exit code propagation inside the verifier itself.
& cmd.exe /d /c "exit /b 7"
Check 'verifier-child-exit' ($LASTEXITCODE -eq 7) "actual=$LASTEXITCODE"

# 8. Verifier outputs (including Unicode paths) and reward.
$reportPath = Join-Path $verifier '检查 结果\详情 中文.txt'
$reportText = (@("checks=$($script:report.Count) failed=$($script:failed)") + $script:report) -join "`r`n"
Write-Utf8 $reportPath ($reportText + "`r`n")
if (Test-Path -LiteralPath $shots[1]) {
    $copyDir = Join-Path $verifier '截图 目录'
    [void][System.IO.Directory]::CreateDirectory($copyDir)
    Copy-Item -LiteralPath $shots[1] -Destination (Join-Path $copyDir '记事本 截图.png') -Force
}
Write-Utf8 'C:\logs\artifacts\中文 附件\验收 附件.txt' "附件：$($script:failed) 项失败`r`n"

if ($script:failed -eq 0) {
    Write-Utf8 (Join-Path $verifier 'reward.txt') "1`n"
    Write-Output 'REWARD 1'
} else {
    Write-Utf8 (Join-Path $verifier 'reward.txt') "0`n"
    Write-Output "REWARD 0 failed=$($script:failed)"
}
exit 0
