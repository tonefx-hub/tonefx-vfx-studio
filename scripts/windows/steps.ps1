# The installation steps, with no window: install.ps1 runs them in the background and draws what they write in $S.
# Runs in PowerShell 5.1, the one that comes with Windows.

$PY_VERSION = '3.13.12'
$PY_URL = "https://www.python.org/ftp/python/$PY_VERSION/python-$PY_VERSION-amd64.exe"
$PY_SHA = '96159fcb523ae404b707186a75b4104ee23851e476a5e838e14584cf1e03f981'
$PY_ACCEPTED = '3.13', '3.12', '3.14', '3.11', '3.10'      # the ones with every library ready-made, in order of preference

# $S: Log (queue), Steps (id -> waiting|now|ok|warning|error), Note (id -> text), Percent (-1: unknown), Cancel, CanCancel
function New-State([string]$Source, [string]$Target, [bool]$Claude, [bool]$Mcp, [bool]$Desktop) {
    $s = [hashtable]::Synchronized(@{
        Source = $Source; Target = $Target; Claude = $Claude; Mcp = $Mcp; Desktop = $Desktop
        Log = (New-Object 'System.Collections.Concurrent.ConcurrentQueue[string]')
        Percent = -1; Cancel = $false; CanCancel = $true; Finished = $false; Result = ''; Error = ''
        Steps = [hashtable]::Synchronized(@{}); Note = [hashtable]::Synchronized(@{})
    })
    foreach ($id in 'python', 'app', 'libs', 'claude', 'check') { $s.Steps[$id] = 'waiting'; $s.Note[$id] = '' }
    $s
}

function Say([string]$text) { $S.Log.Enqueue($text) }
function Note([string]$text) { $S.Note[$S.Now] = $text }
function Stop-IfCancelled { if ($S.Cancel) { throw 'cancelled' } }

# a program with no window, its output going to the log line by line. Returns the exit code
function Invoke-Program([string]$Exe, [string]$Arguments, [scriptblock]$OnLine, [scriptblock]$OnWait, [string]$Folder) {
    $info = New-Object System.Diagnostics.ProcessStartInfo
    $info.FileName = $Exe; $info.Arguments = $Arguments
    $info.UseShellExecute = $false; $info.CreateNoWindow = $true
    $info.RedirectStandardOutput = $true; $info.RedirectStandardError = $true
    $info.StandardOutputEncoding = [Text.Encoding]::UTF8; $info.StandardErrorEncoding = [Text.Encoding]::UTF8
    if ($Folder) { $info.WorkingDirectory = $Folder }
    $info.EnvironmentVariables['PYTHONUTF8'] = '1'
    $info.EnvironmentVariables['PYTHONNOUSERSITE'] = '1'
    foreach ($name in 'PYTHONHOME', 'PYTHONPATH', 'PIP_REQUIRE_VIRTUALENV', 'PIP_USER') { $info.EnvironmentVariables.Remove($name) }
    $p = [System.Diagnostics.Process]::Start($info)
    $readers = New-Object System.Collections.ArrayList
    foreach ($r in $p.StandardOutput, $p.StandardError) { [void]$readers.Add(@{ From = $r; Task = $r.ReadLineAsync() }) }
    $ended = $null
    while ($readers.Count) {
        if ($S.Cancel -and $S.CanCancel -and -not $p.HasExited) {
            $k = [System.Diagnostics.Process]::Start((New-Object System.Diagnostics.ProcessStartInfo -Property @{
                FileName = 'taskkill.exe'; Arguments = "/PID $($p.Id) /T /F"; UseShellExecute = $false; CreateNoWindow = $true }))
            [void]$k.WaitForExit(10000)
            throw 'cancelled'
        }
        $idle = $true
        foreach ($r in @($readers)) {
            if (-not $r.Task.IsCompleted) { continue }
            $idle = $false
            $line = $r.Task.Result
            if ($null -eq $line) { $readers.Remove($r); continue }
            $r.Task = $r.From.ReadLineAsync()
            $quiet = $false
            if ($OnLine) { $quiet = [bool](& $OnLine $line) }
            if (-not $quiet -and $line.Trim()) { Say $line }
        }
        if ($idle) {
            if ($OnWait) { & $OnWait }
            # a child left running may hold the output open: do not wait for it
            if ($p.HasExited) { if (-not $ended) { $ended = Get-Date } elseif (((Get-Date) - $ended).TotalSeconds -gt 5) { break } }
            Start-Sleep -Milliseconds 60
        }
    }
    $p.WaitForExit()
    $p.ExitCode
}

function Get-Download([string]$Url, [string]$File, [string]$Sha) {
    Say "Downloading $Url"
    $request = [Net.WebRequest]::Create($Url)
    $request.Timeout = 30000; $request.ReadWriteTimeout = 30000
    $answer = $request.GetResponse()
    $from = $answer.GetResponseStream(); $to = [IO.File]::Create($File)
    try {
        $buffer = New-Object byte[] 262144; $got = 0
        while (($n = $from.Read($buffer, 0, $buffer.Length)) -gt 0) {
            Stop-IfCancelled
            $to.Write($buffer, 0, $n); $got += $n
            if ($answer.ContentLength -gt 0) {
                $S.Percent = [int](100 * $got / $answer.ContentLength)
                Note ('downloading: {0:N0} of {1:N0} MB' -f ($got / 1MB), ($answer.ContentLength / 1MB))
            }
        }
    } finally { $to.Dispose(); $from.Dispose(); $answer.Dispose(); $S.Percent = -1 }
    $sha256 = [Security.Cryptography.SHA256]::Create(); $read = [IO.File]::OpenRead($File)
    try { $found = ([BitConverter]::ToString($sha256.ComputeHash($read)) -replace '-', '').ToLower() } finally { $read.Dispose() }
    if ($found -ne $Sha) { Remove-Item -LiteralPath $File -Force; throw 'The downloaded file does not match the official one. Try again.' }
}

# a 64-bit Python that will do, among the ones registered in Windows and in PATH. The Store version is left out: it keeps
# its files in folders of its own, and the "python" alias of Windows only opens the Store
function Find-Python {
    $found = @()
    foreach ($root in 'HKCU:\Software\Python\PythonCore', 'HKLM:\Software\Python\PythonCore') {
        foreach ($key in @(Get-ChildItem $root -ErrorAction SilentlyContinue)) {
            $folder = (Get-Item "$($key.PSPath)\InstallPath" -ErrorAction SilentlyContinue)
            if ($folder) { $folder = $folder.GetValue('') }
            if ($folder) { $found += (Join-Path $folder 'python.exe') }
        }
    }
    foreach ($folder in "$env:PATH".Split(';')) { if ($folder.Trim()) { $found += ($folder.Trim().Trim('"').TrimEnd('\') + '\python.exe') } }
    $good = @{}
    foreach ($exe in ($found | Select-Object -Unique)) {
        if ($exe -match '\\WindowsApps\\' -or -not (Test-Path -LiteralPath $exe -ErrorAction SilentlyContinue)) { continue }
        $script:answer = ''
        try {
            [void](Invoke-Program $exe '-I -c "import sys,sysconfig,venv,ensurepip;print(''%d.%d''%sys.version_info[:2],sysconfig.get_platform())"' {
                param($line) $script:answer += $line; $true })
        } catch { if ($S.Cancel) { throw }; continue }
        if ($script:answer -match '^(\d+\.\d+) win-amd64$' -and -not $good[$Matches[1]]) { $good[$Matches[1]] = $exe }
    }
    foreach ($v in $PY_ACCEPTED) { if ($good[$v]) { return @{ Version = $v; Exe = $good[$v] } } }
}

function Step-Python {
    Note 'searching'
    $py = Find-Python
    if ($py) { Say "Python $($py.Version) found: $($py.Exe)"; Note "$($py.Version), already installed" }
    else {
        $file = Join-Path $S.Temp "python-$PY_VERSION-amd64.exe"
        Get-Download $PY_URL $file $PY_SHA
        Note "installing Python $PY_VERSION"
        $S.CanCancel = $false                      # stopping the Python installer would leave it half done
        try {
            $code = Invoke-Program $file '/quiet InstallAllUsers=0 PrependPath=0 Include_launcher=0 Include_test=0 Include_doc=0 Shortcuts=0 AssociateFiles=0'
        } finally { $S.CanCancel = $true }
        if ($code -ne 0 -and $code -ne 3010) { throw "The Python installer ended with code $code." }
        $py = Find-Python
        if (-not $py) { throw 'Python was installed but could not be found. Restart the computer and try again.' }
        Note "$PY_VERSION installed"
    }
    $S.Python = $py.Exe
}

function Step-App {
    $app = Join-Path $S.Target 'app'
    $open = @(Get-Process python, pythonw -ErrorAction SilentlyContinue | Where-Object { $_.Path -and $_.Path.StartsWith($S.Target + '\', 'OrdinalIgnoreCase') })
    # the venv's python may be only a launcher: an open studio holds the folder too
    if ($open.Count) { throw 'ToneFX Studio is open. Close it and try again.' }
    [void](New-Item -ItemType Directory -Force -Path $S.Target)
    if (Test-Path -LiteralPath $app) { Remove-Item -LiteralPath $app -Recurse -Force }
    Say "Copying the studio to $app"
    Copy-Item -LiteralPath (Join-Path $S.Source 'app') -Destination $app -Recurse -Force
    foreach ($f in 'OPEN.bat', 'tonefx.ico') { Copy-Item -LiteralPath (Join-Path $S.Source "setup\$f") -Destination $S.Target -Force }
    Remove-Item -LiteralPath (Join-Path $S.Target 'INICIAR.bat') -Force -ErrorAction SilentlyContinue      # its name up to 0.0.3
    Note $S.Target
}

function Step-Libs {
    $venv = Join-Path $S.Target 'venv'; $python = Join-Path $venv 'Scripts\python.exe'
    $works = $false
    if (Test-Path -LiteralPath $python) { try { $works = (Invoke-Program $python '-m pip --version') -eq 0 } catch { if ($S.Cancel) { throw } } }
    if (-not $works) {
        Note 'creating the environment'
        if (Test-Path -LiteralPath $venv) { Remove-Item -LiteralPath $venv -Recurse -Force }
        if ((Invoke-Program $S.Python "-m venv `"$venv`"") -ne 0) { throw 'Could not create the Python environment.' }
    }
    $script:pip = ''
    [void](Invoke-Program $python '-m pip --version' { param($line) $script:pip += $line; $true })
    $bar = 'off'
    if ($script:pip -match '^pip (\d+)\.(\d+)' -and ([int]$Matches[1] * 100 + [int]$Matches[2]) -ge 2401) { $bar = 'raw' }
    $list = Join-Path $S.Source 'setup\requirements.txt'
    $total = @(Get-Content -LiteralPath $list | Where-Object { $_ -match '^[a-zA-Z0-9].*==' }).Count
    $script:seen = 0
    $common = "-m pip install --disable-pip-version-check --no-input --progress-bar $bar"
    Note 'downloading the libraries'
    $code = Invoke-Program $python "$common --only-binary :all: --require-hashes -r `"$list`"" {
        param($line)
        if ($line -match '^Progress (\d+) of (\d+)') {
            if ([int64]$Matches[2] -gt 5MB) { Note ('{0} of up to {1}: {2:N0} of {3:N0} MB' -f $script:seen, $total, ([int64]$Matches[1] / 1MB), ([int64]$Matches[2] / 1MB)) }
            return $true
        }
        if ($line -match '^(Collecting|Requirement already satisfied)') {
            $script:seen++; $S.Percent = [Math]::Min(95, [int](95 * $script:seen / $total)); Note "$($script:seen) of up to $total"
        }
        if ($line -match '^Installing collected') { $S.Percent = -1; Note 'installing the libraries' }
    }
    if ($code -ne 0) { throw 'Could not install the libraries. Check the internet connection and try again.' }
    $sdk = @(Get-ChildItem -LiteralPath (Join-Path $S.Source 'setup') -Filter 'tonefx_vfx_sdk-*.whl')[0].FullName
    if ((Invoke-Program $python "$common --no-deps --no-index --force-reinstall `"$sdk`"") -ne 0) { throw 'Could not install the SDK.' }
    [IO.File]::WriteAllText((Join-Path $venv 'Lib\site-packages\tonefx-studio.pth'), "../../../app/backend`n")
    Note 'ready'
}

function Find-Claude {
    $native = Join-Path $env:USERPROFILE '.local\bin\claude.exe'
    if (Test-Path -LiteralPath $native) { return $native }
    $inPath = Get-Command claude.exe, claude.cmd -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($inPath) { return $inPath.Path }
}

function Install-Claude {
    $claude = Find-Claude
    if ($claude) { Say "Claude Code found: $claude"; Note 'already installed'; return }
    if (-not $S.Claude) { Note 'not installed, as you chose'; $S.Steps['claude'] = 'warning'; return }
    Note 'downloading'
    $script:folder = Join-Path $env:USERPROFILE '.claude\downloads'
    # the official command: it checks the file it downloads, and shows no progress
    $shell = (Get-Process -Id $PID).Path
    $command = "`$ErrorActionPreference='Stop'; [Net.ServicePointManager]::SecurityProtocol='Tls12'; Invoke-RestMethod https://claude.ai/install.ps1 | Invoke-Expression"
    $code = Invoke-Program $shell "-NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -Command `"$command`"" $null {
        $f = Get-ChildItem -LiteralPath $script:folder -Filter 'claude-*.exe' -ErrorAction SilentlyContinue | Sort-Object LastWriteTime | Select-Object -Last 1
        if ($f) { $f.Refresh(); Note ('downloading and installing: {0:N0} MB' -f ($f.Length / 1MB)) }
    }
    if ($code -ne 0 -or -not (Find-Claude)) { throw 'Claude Code was not installed. The studio works without it, only the AI assistant stays off.' }
    Note 'installed'
}

# the studio's tools in the person's own Claude Code, in any folder (user scope). The studio's AI assistant does not need it.
# An entry that is already there is left as it is: the person may have changed it
function Connect-Claude {
    $claude = Find-Claude
    if (-not $claude) { return }
    $before = $S.Note['claude']; $script:said = ''
    Note 'connecting to the studio (MCP)'
    $code = Invoke-Program $claude 'mcp add --transport http --scope user tonefx-studio http://127.0.0.1:8160/mcp/ --header "x-tonefx-studio: 1"' {
        param($line) $script:said += $line; $false }
    if ($code -eq 0 -or $script:said -match 'already exists') { Note "$before; connected (MCP)" }
    else { $S.Steps['claude'] = 'warning'; Note "$before; not connected (MCP): see the details" }
}

function Step-Claude {
    Install-Claude
    if ($S.Mcp) { Connect-Claude }
}

# builds a real effect in a temporary folder: it is what shows that the compiler works on this computer
function Step-Check {
    $python = Join-Path $S.Target 'venv\Scripts\python.exe'
    Note 'loading the studio'
    if ((Invoke-Program $python '-c "import tonefx_studio.__main__, tonefx_studio.app, tonefx_studio.window, tonefx_studio.launcher, fastapi, uvicorn, mcp, numpy, tonefx_vfx"') -ne 0) { throw 'The studio was installed but does not open. See the details.' }
    Note 'building a test effect'
    $work = Join-Path $S.Temp 'effect'; [void](New-Item -ItemType Directory -Force -Path $work)
    foreach ($c in 'init .', 'new test --template gain', 'build test') {
        if ((Invoke-Program $python "-m tonefx_vfx $c" $null $null $work) -ne 0) {
            $S.Steps['check'] = 'warning'; Note 'the studio opens, but the test effect did not build: see the details'; return
        }
    }
    Note 'a test effect was built'
}

function New-Shortcuts {
    $places = @([Environment]::GetFolderPath('Programs'))
    if ($S.Desktop) { $places += [Environment]::GetFolderPath('DesktopDirectory') }
    $wsh = New-Object -ComObject WScript.Shell
    foreach ($place in $places) {
        $link = $wsh.CreateShortcut((Join-Path $place 'ToneFX VFX Studio.lnk'))
        $link.TargetPath = Join-Path $S.Target 'venv\Scripts\pythonw.exe'      # straight to it: a .bat would flash a console window
        $link.Arguments = '-m tonefx_studio.launcher'
        $link.WorkingDirectory = $S.Target
        $link.IconLocation = (Join-Path $S.Target 'tonefx.ico') + ',0'
        $link.Save()
    }
}

function Start-Install {
    $ErrorActionPreference = 'Stop'; $ProgressPreference = 'SilentlyContinue'
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    $S.Temp = Join-Path ([IO.Path]::GetTempPath()) ('tonefx-' + [Guid]::NewGuid().ToString('N').Substring(0, 8))
    try {
        if (-not [Environment]::Is64BitOperatingSystem) { throw 'The studio needs 64-bit Windows.' }
        [void](New-Item -ItemType Directory -Force -Path $S.Temp)
        $steps = [ordered]@{ python = ${function:Step-Python}; app = ${function:Step-App}; libs = ${function:Step-Libs}; claude = ${function:Step-Claude}; check = ${function:Step-Check} }
        foreach ($id in $steps.Keys) {
            Stop-IfCancelled
            $S.Now = $id; $S.Percent = -1; $S.Steps[$id] = 'now'
            try {
                [void](& $steps[$id])
                if ($S.Steps[$id] -eq 'now') { $S.Steps[$id] = 'ok' }
            } catch {
                if ($id -ne 'claude' -or $S.Cancel) { throw }
                $S.Steps[$id] = 'warning'; Note 'not installed: see the details'; Say "$($_.Exception.Message)"      # optional
            }
        }
        try { New-Shortcuts } catch { $S.Steps['app'] = 'warning'; $S.Note['app'] = "no shortcut: open OPEN.bat in $($S.Target)"; Say "Shortcut: $($_.Exception.Message)" }
        $S.Result = 'ok'
    } catch {
        if ($S.Now) { $S.Steps[$S.Now] = 'error' }
        if ($S.Cancel) { $S.Result = 'cancelled'; if ($S.Now) { Note 'cancelled' } }
        else { $S.Result = 'error'; $S.Error = $_.Exception.Message; Say "ERROR: $($_.Exception.Message)"; Say $_.ScriptStackTrace }
    } finally {
        Remove-Item -LiteralPath $S.Temp -Recurse -Force -ErrorAction SilentlyContinue
        $S.Percent = 100; $S.Finished = $true
    }
}
