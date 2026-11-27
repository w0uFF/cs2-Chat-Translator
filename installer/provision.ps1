# Per-user runtime provisioning. Existing V18 environments and model storage are never deleted.
param([Parameter(Mandatory=$true)][string]$DataDir)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$env:PYTHONUTF8 = '1'
$env:PYTHONNOUSERSITE = '1'
$env:PIP_CONFIG_FILE = 'NUL'
$runtime = Join-Path $DataDir 'runtime-v19'
$venv = Join-Path $runtime 'venv'
$vp = Join-Path $venv 'Scripts\python.exe'
$stage = 'Preparing components'
function Stage([int]$n,[string]$s) {
    $script:stage = $s
    Write-Output ("STAGE:{0}:{1}" -f $n,$s)
}
function Test-Tool([string]$exe,[string[]]$argv) {
    if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) { return $false }
    try {
        & $exe @argv 2>$null | Out-Null
        return ($LASTEXITCODE -eq 0)
    } catch { return $false }
}
function Run-Tool([string]$exe,[string[]]$argv) {
    & $exe @argv
    if ($LASTEXITCODE -ne 0) { throw "Required component exited with code $LASTEXITCODE." }
}
function Find-Python {
    $candidates = @(
        (Join-Path $runtime 'python\python.exe'),
        (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python311\python.exe')
    )
    if ($env:ProgramFiles) { $candidates += Join-Path $env:ProgramFiles 'Python311\python.exe' }
    foreach ($key in @('HKCU:\Software\Python\PythonCore\3.11\InstallPath','HKLM:\Software\Python\PythonCore\3.11\InstallPath')) {
        $p = Get-ItemProperty -LiteralPath $key -ErrorAction SilentlyContinue
        if ($p -and $p.ExecutablePath) { $candidates += $p.ExecutablePath }
    }
    foreach ($p in $candidates) {
        if (Test-Tool $p @((Join-Path $PSScriptRoot 'check_python.py'))) { return $p }
    }
    return $null
}
try {
    Stage 5 'Checking installed components'
    New-Item -ItemType Directory -Force -Path $runtime | Out-Null
    if (-not (Test-Tool $vp @((Join-Path $PSScriptRoot 'check_python.py')))) {
        if (Test-Path -LiteralPath $venv) {
            # Never recursively delete a pre-existing directory. Let the user retain it for repair.
            $backup = Join-Path $runtime ('venv-backup-' + [Guid]::NewGuid().ToString('N'))
            Move-Item -LiteralPath $venv -Destination $backup
        }
        $python = Find-Python
        if (-not $python) {
            Stage 15 'Downloading Python runtime'
            $download = Join-Path $PSScriptRoot 'python-3.11.9-amd64.exe'
            [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
            Invoke-WebRequest -UseBasicParsing -Uri 'https://www.python.org/ftp/python/3.11.9/python-3.11.9-amd64.exe' -OutFile $download
            $sig = Get-AuthenticodeSignature -LiteralPath $download
            if ($sig.Status -ne 'Valid' -or -not $sig.SignerCertificate -or $sig.SignerCertificate.Subject -notmatch '(^|,\s*)(CN|O)=Python Software Foundation(,|$)') { throw 'Python publisher verification failed.' }
            Stage 25 'Installing Python runtime'
            $p = Start-Process -FilePath $download -ArgumentList @('/quiet','InstallAllUsers=0',('TargetDir="' + (Join-Path $runtime 'python') + '"'),'Include_launcher=0','Include_test=0','Include_pip=1','Include_tcltk=1','PrependPath=0','Shortcuts=0','AssociateFiles=0') -Wait -PassThru
            if ($p.ExitCode -ne 0) { throw 'Python installation failed or requires a restart.' }
            $python = Find-Python
        }
        if (-not $python) { throw 'Compatible Python 3.11 x64 runtime not found.' }
        Stage 35 'Preparing translator environment'
        Run-Tool $python @('-m','venv',$venv)
    }
    Stage 45 'Checking translation dependencies'
    $check = "import importlib.metadata as m; assert m.version('argostranslate')=='1.11.0' and m.version('langdetect')=='1.0.9'; import tkinter, pystray, PIL; assert m.version('pystray')=='0.19.5'"
    if (-not (Test-Tool $vp @('-I','-c',$check)) -or -not (Test-Tool $vp @('-m','pip','check'))) {
        Stage 50 'Installing translation dependencies'
        Run-Tool $vp @('-m','pip','--isolated','install','--disable-pip-version-check','--no-input','--index-url','https://pypi.org/simple','-r',(Join-Path $PSScriptRoot 'requirements.txt'))
    }
    Run-Tool $vp @('-m','pip','check')
    Stage 60 'Checking existing offline language models'
    if (-not (Test-Tool $vp @((Join-Path $PSScriptRoot 'local_translate.py'),'--verify-offline'))) {
        Stage 65 'Downloading missing models and checking translations'
        Run-Tool $vp @((Join-Path $PSScriptRoot 'local_translate.py'),'--setup')
    }
    Stage 90 'Verifying offline translation'
    Run-Tool $vp @((Join-Path $PSScriptRoot 'local_translate.py'),'--verify-offline')
    $old = Join-Path $DataDir 'settings.json'
    $new = Join-Path $DataDir 'settings-v19.json'
    if ((Test-Path -LiteralPath $old -PathType Leaf) -and -not (Test-Path -LiteralPath $new)) {
        [IO.File]::Copy($old,$new,$false)
    }
    Stage 100 'Components ready'
    exit 0
} catch {
    Write-Output "Setup failed during $stage"
    Write-Output $_.Exception.Message
    exit 1
}
