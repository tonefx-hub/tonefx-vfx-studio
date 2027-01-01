# A janela do instalador do ToneFX VFX Studio. As etapas estão em etapas.ps1 e rodam em outra thread.
# -Auto: começa sozinho e fecha no fim; -Releases: outro endereço das versões (testes)
param([switch]$Auto, [string]$Target = (Join-Path $env:LOCALAPPDATA 'Programs\ToneFX VFX Studio'), [string]$Releases)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
[Windows.Forms.Application]::EnableVisualStyles()
$source = Split-Path -Parent $PSScriptRoot
. "$PSScriptRoot\etapas.ps1"
if (-not $Releases) { $Releases = $RELEASES_URL }

function Color([string]$hex) { [Drawing.ColorTranslator]::FromHtml($hex) }
$back = Color '#16181d'; $panel = Color '#20242b'; $text = Color '#eceff4'; $dim = Color '#9aa3b2'
$look = @{                                                  # o sinal e a cor de cada situação
    espera = @([string][char]0x25CB, $dim);   agora = @([string][char]0x25BA, (Color '#ffb454')); ok = @([string][char]0x2713, (Color '#5fd38d'))
    aviso  = @('!', (Color '#ffd166'));       erro  = @([string][char]0x00D7, (Color '#ff6b6b'))
}
$titles = [ordered]@{ package = 'Versão do estúdio'; python = 'Python'; app = 'Arquivos do estúdio'; libs = 'Bibliotecas e compilador'; claude = 'Claude Code (assistente de IA)'; check = 'Conferência' }

$form = New-Object Windows.Forms.Form -Property @{
    Text = 'Instalar o ToneFX VFX Studio'; ClientSize = '620,520'; StartPosition = 'CenterScreen'; FormBorderStyle = 'FixedSingle'
    MaximizeBox = $false; BackColor = $back; ForeColor = $text; Font = (New-Object Drawing.Font 'Segoe UI', 10); AutoScaleMode = 'None'
}
try { $form.Icon = New-Object Drawing.Icon "$PSScriptRoot\tonefx.ico" } catch { }
function Add-Label($value, $x, $y, $w, $h, $color, $size = 10, $style = 'Regular') {
    $l = New-Object Windows.Forms.Label -Property @{ Text = $value; Location = "$x,$y"; Size = "$w,$h"; ForeColor = $color; AutoEllipsis = $true
        Font = (New-Object Drawing.Font 'Segoe UI', $size, ([Drawing.FontStyle]$style)); UseMnemonic = $false }
    $form.Controls.Add($l); $l
}
function Add-Button($value, $x, $w, $primary) {
    $b = New-Object Windows.Forms.Button -Property @{ Text = $value; Location = "$x,472"; Size = "$w,34"; FlatStyle = 'Flat'; BackColor = $panel; ForeColor = $text }
    $b.FlatAppearance.BorderColor = $dim
    if ($primary) { $b.BackColor = Color '#ffb454'; $b.ForeColor = Color '#16181d'; $b.FlatAppearance.BorderSize = 0 }
    $form.Controls.Add($b); $b
}
[void](Add-Label 'ToneFX VFX Studio' 24 16 570 34 $text 16 'Bold')
$status = Add-Label 'Instala só para o seu usuário, sem pedir senha de administrador. Precisa de internet e de cerca de 1,5 GB.' 24 52 572 40 $dim 9.5

$rows = @{}; $y = 100
foreach ($id in $titles.Keys) {
    $rows[$id] = @{ Sign = (Add-Label $look.espera[0] 24 $y 26 24 $dim 12); Title = (Add-Label $titles[$id] 52 $y 230 24 $text); Note = (Add-Label '' 286 $y 310 24 $dim 9) }
    $rows[$id].Sign.Font = New-Object Drawing.Font 'Segoe UI Symbol', 11
    $y += 27
}
$bar = New-Object Windows.Forms.ProgressBar -Property @{ Location = '24,268'; Size = '572,14' }
$form.Controls.Add($bar)
$log = New-Object Windows.Forms.TextBox -Property @{ Location = '24,294'; Size = '572,126'; Multiline = $true; ReadOnly = $true; ScrollBars = 'Vertical'
    BackColor = $panel; ForeColor = $dim; BorderStyle = 'None'; Font = (New-Object Drawing.Font 'Consolas', 8.5); TabStop = $false }
$form.Controls.Add($log)
$boxes = @{}
$x = 24
foreach ($b in @(@('Claude', 'Instalar o Claude Code', 220), @('Desktop', 'Atalho na área de trabalho', 240))) {
    $boxes[$b[0]] = New-Object Windows.Forms.CheckBox -Property @{ Text = $b[1]; Checked = $true; Location = "$x,432"; Size = "$($b[2]),26"; ForeColor = $text }
    $form.Controls.Add($boxes[$b[0]]); $x += $b[2] + 20
}
$copy = Add-Button 'Copiar detalhes' 24 140 $false
$close = Add-Button 'Fechar' 346 110 $false
$go = Add-Button 'Instalar' 466 130 $true
$form.AcceptButton = $go

$run = @{ State = $null; Shell = $null; Closing = $false }
$logFile = Join-Path ([IO.Path]::GetTempPath()) 'tonefx-instalacao.log'

function Show-Rows {
    foreach ($id in $titles.Keys) {
        $st = $run.State.Steps[$id]; $row = $rows[$id]
        if ($row.Sign.Text -ne $look[$st][0]) { $row.Sign.Text = $look[$st][0]; $row.Sign.ForeColor = $look[$st][1] }
        $note = $run.State.Note[$id]
        if ($row.Note.Text -ne $note) { $row.Note.Text = $note; $tips.SetToolTip($row.Note, $note) }
    }
}
$tips = New-Object Windows.Forms.ToolTip

$timer = New-Object Windows.Forms.Timer -Property @{ Interval = 120 }
$timer.Add_Tick({
    $s = $run.State
    $finished = $s.Finished                                  # antes de esvaziar a fila: nada fica para trás
    $line = ''; $new = New-Object Text.StringBuilder
    while ($s.Log.TryDequeue([ref]$line)) { [void]$new.AppendLine($line) }
    if ($new.Length) { $log.AppendText($new.ToString()); [IO.File]::AppendAllText($logFile, $new.ToString()) }
    Show-Rows
    if ($s.Percent -lt 0) { if ($bar.Style -ne 'Marquee') { $bar.Style = 'Marquee' } }
    else { if ($bar.Style -ne 'Continuous') { $bar.Style = 'Continuous' }; $bar.Value = [Math]::Min(100, $s.Percent) }
    if (-not $finished) { $close.Enabled = $s.CanCancel -and -not $s.Cancel; return }
    $timer.Stop()
    $run.Shell.Dispose(); $run.Shell = $null
    $close.Text = 'Fechar'; $close.Enabled = $true; $go.Enabled = $true
    switch ($s.Result) {
        'ok' {
            $status.ForeColor = $look.ok[1]
            $status.Text = 'Instalado. Abra pelo atalho "ToneFX VFX Studio", no menu Iniciar. Esta pasta extraída já pode ser apagada.'
            if (@($s.Steps.Values) -contains 'aviso') { $status.ForeColor = $look.aviso[1]; $status.Text = 'Instalado, com um aviso abaixo. Abra pelo atalho "ToneFX VFX Studio", no menu Iniciar.' }
            $go.Text = 'Abrir o estúdio'
        }
        'cancelado' { $bar.Value = 0; $status.ForeColor = $look.aviso[1]; $status.Text = 'Cancelado. Você pode continuar de onde parou.'; $go.Text = 'Tentar de novo' }
        default { $bar.Value = 0; $status.ForeColor = $look.erro[1]; $status.Text = $s.Error; $go.Text = 'Tentar de novo' }
    }
    foreach ($b in $boxes.Values) { $b.Enabled = $s.Result -ne 'ok' }
    if ($run.Closing -or $Auto) { $form.Close() }
})

$go.Add_Click({
    if ($run.State -and $run.State.Result -eq 'ok') {
        Start-Process -FilePath (Join-Path $run.State.Target 'INICIAR.bat') -WorkingDirectory $run.State.Target -WindowStyle Minimized
        $form.Close(); return
    }
    $go.Enabled = $false; $close.Text = 'Cancelar'; $log.Clear()
    foreach ($b in $boxes.Values) { $b.Enabled = $false }
    $status.ForeColor = $dim; $status.Text = 'Instalando. Pode levar alguns minutos, conforme a internet.'
    [IO.File]::WriteAllText($logFile, "$(Get-Date -Format s) Windows $([Environment]::OSVersion.Version) PowerShell $($PSVersionTable.PSVersion)`r`n")
    $run.State = New-State $source $Target $boxes.Claude.Checked $boxes.Desktop.Checked $Releases
    $run.Shell = [PowerShell]::Create()
    [void]$run.Shell.AddScript('param($S, $file) . $file; Start-Install').AddArgument($run.State).AddArgument("$PSScriptRoot\etapas.ps1")
    [void]$run.Shell.BeginInvoke()
    $timer.Start()
})
$close.Add_Click({ $form.Close() })
$copy.Add_Click({ if ($log.Text) { [Windows.Forms.Clipboard]::SetText($log.Text) } })
$form.Add_FormClosing({
    param($from, $e)
    if (-not $run.Shell) { return }
    $e.Cancel = $true                                        # fecha sozinha quando a etapa parar
    if (-not $run.State.CanCancel -or $run.State.Cancel) { return }
    if ([Windows.Forms.MessageBox]::Show('Cancelar a instalação?', $form.Text, 'YesNo', 'Question') -eq 'Yes') {
        $run.State.Cancel = $true; $status.Text = 'Cancelando...'; $close.Enabled = $false
    }
})
if ($Auto) { $form.Add_Shown({ $go.PerformClick() }) }
[void]$form.ShowDialog()
if ($Auto -and $run.State.Result -ne 'ok') { exit 1 }
