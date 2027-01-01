# As etapas da instalação, sem janela: instalar.ps1 as executa em segundo plano e desenha o que elas escrevem em $S.
# Roda no PowerShell 5.1, o que vem com o Windows.

$PY_VERSION = '3.13.12'
$PY_URL = "https://www.python.org/ftp/python/$PY_VERSION/python-$PY_VERSION-amd64.exe"
$PY_SHA = '96159fcb523ae404b707186a75b4104ee23851e476a5e838e14584cf1e03f981'
$PY_ACCEPTED = '3.13', '3.12', '3.14', '3.11', '3.10'      # as que têm todas as bibliotecas prontas, na ordem de preferência

# onde estão as versões publicadas. latest.txt diz qual é a atual: etiqueta, arquivo e SHA-256 (scripts/build_release.sh)
$RELEASES_URL = 'https://github.com/tonefx-hub/tonefx-vfx-studio/releases'

# $S: Log (fila), Steps (id -> espera|agora|ok|aviso|erro), Note (id -> texto), Percent (-1: sem medida), Cancel, CanCancel
function New-State([string]$Source, [string]$Target, [bool]$Claude, [bool]$Desktop, [string]$Releases = $RELEASES_URL) {
    $s = [hashtable]::Synchronized(@{
        Source = $Source; Target = $Target; Claude = $Claude; Desktop = $Desktop; Releases = $Releases
        Log = (New-Object 'System.Collections.Concurrent.ConcurrentQueue[string]')
        Percent = -1; Cancel = $false; CanCancel = $true; Finished = $false; Result = ''; Error = ''
        Steps = [hashtable]::Synchronized(@{}); Note = [hashtable]::Synchronized(@{})
    })
    foreach ($id in 'package', 'python', 'app', 'libs', 'claude', 'check') { $s.Steps[$id] = 'espera'; $s.Note[$id] = '' }
    $s
}

function Say([string]$text) { $S.Log.Enqueue($text) }
function Note([string]$text) { $S.Note[$S.Now] = $text }
function Stop-IfCancelled { if ($S.Cancel) { throw 'cancelado' } }

# um programa sem janela, com a saída linha a linha no registro. Devolve o código de saída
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
            throw 'cancelado'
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
            # um filho que ficou aberto pode segurar a saída: não esperar por ele
            if ($p.HasExited) { if (-not $ended) { $ended = Get-Date } elseif (((Get-Date) - $ended).TotalSeconds -gt 5) { break } }
            Start-Sleep -Milliseconds 60
        }
    }
    $p.WaitForExit()
    $p.ExitCode
}

function Get-Download([string]$Url, [string]$File, [string]$Sha) {
    Say "Baixando $Url"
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
                Note ('baixando: {0:N0} de {1:N0} MB' -f ($got / 1MB), ($answer.ContentLength / 1MB))
            }
        }
    } finally { $to.Dispose(); $from.Dispose(); $answer.Dispose(); $S.Percent = -1 }
    $sha256 = [Security.Cryptography.SHA256]::Create(); $read = [IO.File]::OpenRead($File)
    try { $found = ([BitConverter]::ToString($sha256.ComputeHash($read)) -replace '-', '').ToLower() } finally { $read.Dispose() }
    if ($found -ne $Sha) { Remove-Item -LiteralPath $File -Force; throw 'O arquivo baixado não confere com o oficial. Tente de novo.' }
}

# o estúdio vem junto (pacote completo) ou é baixado da versão publicada mais recente
function Step-Package {
    if (Test-Path -LiteralPath (Join-Path $S.Source 'app')) { Note 'incluída neste pacote'; return }
    Note 'procurando'
    $file = Join-Path $S.Temp 'latest.txt'
    try { Invoke-WebRequest -UseBasicParsing -TimeoutSec 30 -Uri "$($S.Releases)/latest/download/latest.txt" -OutFile $file }
    catch { Say "$($_.Exception.Message)"; throw 'Não foi possível encontrar a versão mais recente. Verifique a internet e tente de novo.' }
    $latest = [IO.File]::ReadAllText($file).Trim()
    if ($latest -cnotmatch '^(v[0-9][0-9A-Za-z.-]*) ([0-9A-Za-z][0-9A-Za-z._-]*\.zip) ([0-9a-f]{64})$') { throw 'A resposta do GitHub não é a esperada. Tente de novo mais tarde.' }
    $tag = $Matches[1]; $name = $Matches[2]; $sha = $Matches[3]
    $zip = Join-Path $S.Temp 'pacote.zip'; $folder = Join-Path $S.Temp 'pacote'
    Get-Download "$($S.Releases)/download/$tag/$name" $zip $sha
    Note 'extraindo'
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [IO.Compression.ZipFile]::ExtractToDirectory($zip, $folder)
    $root = @(Get-ChildItem -LiteralPath $folder -Directory)
    if ($root.Count -ne 1 -or -not (Test-Path -LiteralPath (Join-Path $root[0].FullName 'app'))) { throw 'O pacote baixado não tem os arquivos do estúdio.' }
    $S.Source = $root[0].FullName
    Note $tag
}

# um Python de 64 bits que serve, entre os registrados no Windows e os do PATH. A versão da loja fica de fora: ela
# guarda os arquivos em pastas próprias, e o atalho "python" do Windows só abre a loja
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
    Note 'procurando'
    $py = Find-Python
    if ($py) { Say "Python $($py.Version) encontrado: $($py.Exe)"; Note "$($py.Version), já instalado" }
    else {
        $file = Join-Path $S.Temp "python-$PY_VERSION-amd64.exe"
        Get-Download $PY_URL $file $PY_SHA
        Note "instalando o Python $PY_VERSION"
        $S.CanCancel = $false                      # interromper o instalador do Python o deixaria pela metade
        try {
            $code = Invoke-Program $file '/quiet InstallAllUsers=0 PrependPath=0 Include_launcher=0 Include_test=0 Include_doc=0 Shortcuts=0 AssociateFiles=0'
        } finally { $S.CanCancel = $true }
        if ($code -ne 0 -and $code -ne 3010) { throw "O instalador do Python terminou com o código $code." }
        $py = Find-Python
        if (-not $py) { throw 'O Python foi instalado, mas não foi encontrado. Reinicie o computador e tente de novo.' }
        Note "$PY_VERSION instalado"
    }
    $S.Python = $py.Exe
}

function Step-App {
    $app = Join-Path $S.Target 'app'
    $open = @(Get-Process python, pythonw -ErrorAction SilentlyContinue | Where-Object { $_.Path -and $_.Path.StartsWith($S.Target + '\', 'OrdinalIgnoreCase') })
    # o python do venv pode ser só um iniciador: o estúdio aberto também segura a pasta
    if ($open.Count) { throw 'O ToneFX Studio está aberto. Feche-o e tente de novo.' }
    [void](New-Item -ItemType Directory -Force -Path $S.Target)
    if (Test-Path -LiteralPath $app) { Remove-Item -LiteralPath $app -Recurse -Force }
    Say "Copiando o estúdio para $app"
    Copy-Item -LiteralPath (Join-Path $S.Source 'app') -Destination $app -Recurse -Force
    foreach ($f in 'INICIAR.bat', 'tonefx.ico') { Copy-Item -LiteralPath (Join-Path $S.Source "instalador\$f") -Destination $S.Target -Force }
    Note $S.Target
}

function Step-Libs {
    $venv = Join-Path $S.Target 'venv'; $python = Join-Path $venv 'Scripts\python.exe'
    $works = $false
    if (Test-Path -LiteralPath $python) { try { $works = (Invoke-Program $python '-m pip --version') -eq 0 } catch { if ($S.Cancel) { throw } } }
    if (-not $works) {
        Note 'criando o ambiente'
        if (Test-Path -LiteralPath $venv) { Remove-Item -LiteralPath $venv -Recurse -Force }
        if ((Invoke-Program $S.Python "-m venv `"$venv`"") -ne 0) { throw 'Não foi possível criar o ambiente do Python.' }
    }
    $script:pip = ''
    [void](Invoke-Program $python '-m pip --version' { param($line) $script:pip += $line; $true })
    $bar = 'off'
    if ($script:pip -match '^pip (\d+)\.(\d+)' -and ([int]$Matches[1] * 100 + [int]$Matches[2]) -ge 2401) { $bar = 'raw' }
    $list = Join-Path $S.Source 'instalador\requirements.txt'
    $total = @(Get-Content -LiteralPath $list | Where-Object { $_ -match '^[a-zA-Z0-9].*==' }).Count
    $script:seen = 0
    $common = "-m pip install --disable-pip-version-check --no-input --progress-bar $bar"
    Note 'baixando as bibliotecas'
    $code = Invoke-Program $python "$common --only-binary :all: --require-hashes -r `"$list`"" {
        param($line)
        if ($line -match '^Progress (\d+) of (\d+)') {
            if ([int64]$Matches[2] -gt 5MB) { Note ('{0} de até {1}: {2:N0} de {3:N0} MB' -f $script:seen, $total, ([int64]$Matches[1] / 1MB), ([int64]$Matches[2] / 1MB)) }
            return $true
        }
        if ($line -match '^(Collecting|Requirement already satisfied)') {
            $script:seen++; $S.Percent = [Math]::Min(95, [int](95 * $script:seen / $total)); Note "$($script:seen) de até $total"
        }
        if ($line -match '^Installing collected') { $S.Percent = -1; Note 'instalando as bibliotecas' }
    }
    if ($code -ne 0) { throw 'Não foi possível instalar as bibliotecas. Verifique a internet e tente de novo.' }
    $sdk = @(Get-ChildItem -LiteralPath (Join-Path $S.Source 'instalador') -Filter 'tonefx_vfx_sdk-*.whl')[0].FullName
    if ((Invoke-Program $python "$common --no-deps --no-index --force-reinstall `"$sdk`"") -ne 0) { throw 'Não foi possível instalar o SDK.' }
    [IO.File]::WriteAllText((Join-Path $venv 'Lib\site-packages\tonefx-studio.pth'), "../../../app/backend`n")
    Note 'prontas'
}

function Find-Claude {
    $native = Join-Path $env:USERPROFILE '.local\bin\claude.exe'
    if (Test-Path -LiteralPath $native) { return $native }
    $inPath = Get-Command claude.exe, claude.cmd -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($inPath) { return $inPath.Path }
}

function Step-Claude {
    $claude = Find-Claude
    if ($claude) { Say "Claude Code encontrado: $claude"; Note 'já instalado'; return }
    if (-not $S.Claude) { Note 'não instalado, como você escolheu'; $S.Steps['claude'] = 'aviso'; return }
    Note 'baixando'
    $script:folder = Join-Path $env:USERPROFILE '.claude\downloads'
    # o comando oficial: ele confere o arquivo que baixa, e não mostra o andamento
    $shell = (Get-Process -Id $PID).Path
    $command = "`$ErrorActionPreference='Stop'; [Net.ServicePointManager]::SecurityProtocol='Tls12'; Invoke-RestMethod https://claude.ai/install.ps1 | Invoke-Expression"
    $code = Invoke-Program $shell "-NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -Command `"$command`"" $null {
        $f = Get-ChildItem -LiteralPath $script:folder -Filter 'claude-*.exe' -ErrorAction SilentlyContinue | Sort-Object LastWriteTime | Select-Object -Last 1
        if ($f) { $f.Refresh(); Note ('baixando e instalando: {0:N0} MB' -f ($f.Length / 1MB)) }
    }
    if ($code -ne 0 -or -not (Find-Claude)) { throw 'O Claude Code não foi instalado. O estúdio funciona sem ele, só o assistente de IA fica desligado.' }
    Note 'instalado; entre na sua conta pelo estúdio'
}

# compila um efeito de verdade, em uma pasta temporária: é o que mostra que o compilador funciona neste computador
function Step-Check {
    $python = Join-Path $S.Target 'venv\Scripts\python.exe'
    Note 'abrindo os módulos do estúdio'
    if ((Invoke-Program $python '-c "import tonefx_studio.__main__, tonefx_studio.app, tonefx_studio.window, fastapi, uvicorn, mcp, numpy, tonefx_vfx"') -ne 0) { throw 'O estúdio foi instalado, mas não abre. Veja os detalhes.' }
    Note 'compilando um efeito de teste'
    $work = Join-Path $S.Temp 'efeito'; [void](New-Item -ItemType Directory -Force -Path $work)
    foreach ($c in 'init .', 'new teste --template gain', 'build teste') {
        if ((Invoke-Program $python "-m tonefx_vfx $c" $null $null $work) -ne 0) {
            $S.Steps['check'] = 'aviso'; Note 'o estúdio abre, mas o efeito de teste não compilou: veja os detalhes'; return
        }
    }
    Note 'um efeito de teste compilou'
}

function New-Shortcuts {
    $places = @([Environment]::GetFolderPath('Programs'))
    if ($S.Desktop) { $places += [Environment]::GetFolderPath('DesktopDirectory') }
    $wsh = New-Object -ComObject WScript.Shell
    foreach ($place in $places) {
        $link = $wsh.CreateShortcut((Join-Path $place 'ToneFX VFX Studio.lnk'))
        $link.TargetPath = Join-Path $S.Target 'INICIAR.bat'
        $link.WorkingDirectory = $S.Target
        $link.IconLocation = (Join-Path $S.Target 'tonefx.ico') + ',0'
        $link.WindowStyle = 7                      # a janela preta fica minimizada
        $link.Save()
    }
}

function Start-Install {
    $ErrorActionPreference = 'Stop'; $ProgressPreference = 'SilentlyContinue'
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    $S.Temp = Join-Path ([IO.Path]::GetTempPath()) ('tonefx-' + [Guid]::NewGuid().ToString('N').Substring(0, 8))
    try {
        if (-not [Environment]::Is64BitOperatingSystem) { throw 'O estúdio precisa do Windows de 64 bits.' }
        [void](New-Item -ItemType Directory -Force -Path $S.Temp)
        $steps = [ordered]@{ package = ${function:Step-Package}; python = ${function:Step-Python}; app = ${function:Step-App}; libs = ${function:Step-Libs}; claude = ${function:Step-Claude}; check = ${function:Step-Check} }
        foreach ($id in $steps.Keys) {
            Stop-IfCancelled
            $S.Now = $id; $S.Percent = -1; $S.Steps[$id] = 'agora'
            try {
                [void](& $steps[$id])
                if ($S.Steps[$id] -eq 'agora') { $S.Steps[$id] = 'ok' }
            } catch {
                if ($id -ne 'claude' -or $S.Cancel) { throw }
                $S.Steps[$id] = 'aviso'; Note 'não foi instalado: veja os detalhes'; Say "$($_.Exception.Message)"      # opcional
            }
        }
        try { New-Shortcuts } catch { $S.Steps['app'] = 'aviso'; $S.Note['app'] = "sem atalho: abra INICIAR.bat em $($S.Target)"; Say "Atalho: $($_.Exception.Message)" }
        $S.Result = 'ok'
    } catch {
        if ($S.Now) { $S.Steps[$S.Now] = 'erro' }
        if ($S.Cancel) { $S.Result = 'cancelado'; if ($S.Now) { Note 'cancelado' } }
        else { $S.Result = 'erro'; $S.Error = $_.Exception.Message; Say "ERRO: $($_.Exception.Message)"; Say $_.ScriptStackTrace }
    } finally {
        Remove-Item -LiteralPath $S.Temp -Recurse -Force -ErrorAction SilentlyContinue
        $S.Percent = 100; $S.Finished = $true
    }
}
