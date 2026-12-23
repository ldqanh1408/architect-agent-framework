# PowerShell entry point for the one installer (task M16-01). It only locates a Python interpreter, translates
# PowerShell-style flags to the installer's flags, and hands over. Nothing is installed here, so this file
# stays a stub and cannot drift from the real installer.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1 -Agent claude -Workspace C:\projects\my-project
#   pwsh -NoProfile -File ./install.ps1 -Agent claude -Workspace ./my-project
#
# Both -Agent/-Workspace/-Dest/-Bundle/-Lock and --agent/--workspace/... are accepted, because a person in
# PowerShell reaches for the first spelling and the installer only understands the second.
#
# Exit status is install.py's: 0 installed, 2 refused by preflight, 3 already installed, 1 failed.
#
# Windows PowerShell 5.1 compatible: no ternary operator, no pipeline chain operators.

$ErrorActionPreference = 'Stop'

# PowerShell flag -> installer flag. A switch (no value) maps to $null.
$switches = @('-Force', '--force', '-DryRun', '--dry-run', '--dry_run')
$valued = @{
    '-Agent' = '--agent'; '--agent' = '--agent'
    '-Workspace' = '--workspace'; '--workspace' = '--workspace'
    '-Dest' = '--dest'; '--dest' = '--dest'
    '-Bundle' = '--bundle'; '--bundle' = '--bundle'
    '-Lock' = '--lock'; '--lock' = '--lock'
}

$forward = New-Object System.Collections.Generic.List[string]
$index = 0
while ($index -lt $args.Count) {
    $token = [string]$args[$index]
    if ($switches -contains $token) {
        if ($token -in @('-Force', '--force')) { $forward.Add('--force') }
        if ($token -in @('-DryRun', '--dry-run', '--dry_run')) { $forward.Add('--dry-run') }
        $index += 1
        continue
    }
    if ($valued.ContainsKey($token)) {
        if ($index + 1 -ge $args.Count) {
            [Console]::Error.WriteLine("install.ps1: $token needs a value")
            exit 2
        }
        $forward.Add($valued[$token])
        $forward.Add([string]$args[$index + 1])
        $index += 2
        continue
    }
    $forward.Add($token)
    $index += 1
}

$here = Split-Path -Parent $MyInvocation.MyCommand.Path

$python = $null
foreach ($candidate in @('python', 'python3')) {
    $matches = Get-Command $candidate -CommandType Application -All -ErrorAction SilentlyContinue
    foreach ($found in $matches) {
        if ($found.Source -like '*\Microsoft\WindowsApps\*') {
            continue
        }
        $python = $found.Source
        break
    }
    if ($python) {
        break
    }
}

if (-not $python) {
    $pyLauncher = Get-Command 'py' -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($pyLauncher) {
        $resolved = & $pyLauncher.Source -3 -c "import sys; print(sys.executable)" 2>$null
        if ($LASTEXITCODE -eq 0 -and $resolved) {
            $python = ($resolved | Select-Object -First 1).Trim()
        }
    }
}

if (-not $python) {
    [Console]::Error.WriteLine('install.ps1: no python or python3 on PATH. Install Python 3.12 or newer, then run this again.')
    [Console]::Error.WriteLine('install.ps1: the installer itself needs nothing beyond the Python standard library.')
    exit 2
}

$ErrorActionPreference = 'Continue'
& $python (Join-Path $here 'install.py') @forward
exit $LASTEXITCODE
