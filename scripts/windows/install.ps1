# The window of the ToneFX VFX Studio installer. The steps are in steps.ps1 and run in another thread.
# -Auto: starts by itself and closes at the end (tests)
param([switch]$Auto, [string]$Target = (Join-Path $env:LOCALAPPDATA 'Programs\ToneFX VFX Studio'))
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
[Windows.Forms.Application]::EnableVisualStyles()
$source = Split-Path -Parent $PSScriptRoot
. "$PSScriptRoot\steps.ps1"

function Color([string]$hex) { [Drawing.ColorTranslator]::FromHtml($hex) }
$back = Color '#16181d'; $panel = Color '#20242b'; $text = Color '#eceff4'; $dim = Color '#9aa3b2'
$look = @{                                                  # the sign and the color of each state
    waiting = @([string][char]0x25CB, $dim);   now = @([string][char]0x25BA, (Color '#ffb454')); ok = @([string][char]0x2713, (Color '#5fd38d'))
    warning = @('!', (Color '#ffd166'));       error = @([string][char]0x00D7, (Color '#ff6b6b'))
}
$titles = [ordered]@{ python = 'Python'; app = 'Studio files'; libs = 'Libraries and compiler'; claude = 'Claude Code (AI assistant)'; check = 'Final check' }

$form = New-Object Windows.Forms.Form -Property @{
    Text = 'Install ToneFX VFX Studio'; ClientSize = '620,520'; StartPosition = 'CenterScreen'; FormBorderStyle = 'FixedSingle'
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
$status = Add-Label 'Installs for your user only, with no administrator password. Needs an internet connection and about 1.5 GB.' 24 52 572 40 $dim 9.5

$rows = @{}; $y = 100
foreach ($id in $titles.Keys) {
    $rows[$id] = @{ Sign = (Add-Label $look.waiting[0] 24 $y 26 24 $dim 12); Title = (Add-Label $titles[$id] 52 $y 230 24 $text); Note = (Add-Label '' 286 $y 310 24 $dim 9) }
    $rows[$id].Sign.Font = New-Object Drawing.Font 'Segoe UI Symbol', 11
    $y += 32
}
$bar = New-Object Windows.Forms.ProgressBar -Property @{ Location = '24,268'; Size = '572,14' }
$form.Controls.Add($bar)
$log = New-Object Windows.Forms.TextBox -Property @{ Location = '24,294'; Size = '572,126'; Multiline = $true; ReadOnly = $true; ScrollBars = 'Vertical'
    BackColor = $panel; ForeColor = $dim; BorderStyle = 'None'; Font = (New-Object Drawing.Font 'Consolas', 8.5); TabStop = $false }
$form.Controls.Add($log)
$boxes = @{}
$x = 24
foreach ($b in @(@('Claude', 'Install Claude Code', 172), @('Mcp', 'Connect Claude Code (MCP)', 218), @('Desktop', 'Desktop shortcut', 150))) {
    $boxes[$b[0]] = New-Object Windows.Forms.CheckBox -Property @{ Text = $b[1]; Checked = $true; Location = "$x,432"; Size = "$($b[2]),26"; ForeColor = $text }
    $form.Controls.Add($boxes[$b[0]]); $x += $b[2] + 14
}
$copy = Add-Button 'Copy details' 24 140 $false
$close = Add-Button 'Close' 346 110 $false
$go = Add-Button 'Install' 466 130 $true
$form.AcceptButton = $go

$run = @{ State = $null; Shell = $null; Closing = $false }
$logFile = Join-Path ([IO.Path]::GetTempPath()) 'tonefx-install.log'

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
    $finished = $s.Finished                                  # before emptying the queue: nothing is left behind
    $line = ''; $new = New-Object Text.StringBuilder
    while ($s.Log.TryDequeue([ref]$line)) { [void]$new.AppendLine($line) }
    if ($new.Length) { $log.AppendText($new.ToString()); [IO.File]::AppendAllText($logFile, $new.ToString()) }
    Show-Rows
    if ($s.Percent -lt 0) { if ($bar.Style -ne 'Marquee') { $bar.Style = 'Marquee' } }
    else { if ($bar.Style -ne 'Continuous') { $bar.Style = 'Continuous' }; $bar.Value = [Math]::Min(100, $s.Percent) }
    if (-not $finished) { $close.Enabled = $s.CanCancel -and -not $s.Cancel; return }
    $timer.Stop()
    $run.Shell.Dispose(); $run.Shell = $null
    $close.Text = 'Close'; $close.Enabled = $true; $go.Enabled = $true
    switch ($s.Result) {
        'ok' {
            $status.ForeColor = $look.ok[1]
            $status.Text = 'Installed. Open it from the "ToneFX VFX Studio" shortcut in the Start menu. You can now delete this extracted folder.'
            if (@($s.Steps.Values) -contains 'warning') { $status.ForeColor = $look.warning[1]; $status.Text = 'Installed, with a warning below. Open it from the "ToneFX VFX Studio" shortcut in the Start menu.' }
            $go.Text = 'Open the studio'
        }
        'cancelled' { $bar.Value = 0; $status.ForeColor = $look.warning[1]; $status.Text = 'Cancelled. You can pick up where you left off.'; $go.Text = 'Try again' }
        default { $bar.Value = 0; $status.ForeColor = $look.error[1]; $status.Text = $s.Error; $go.Text = 'Try again' }
    }
    foreach ($b in $boxes.Values) { $b.Enabled = $s.Result -ne 'ok' }
    if ($run.Closing -or $Auto) { $form.Close() }
})

$go.Add_Click({
    if ($run.State -and $run.State.Result -eq 'ok') {
        Start-Process -FilePath (Join-Path $run.State.Target 'venv\Scripts\pythonw.exe') -ArgumentList '-m tonefx_studio.launcher' -WorkingDirectory $run.State.Target
        $form.Close(); return
    }
    $go.Enabled = $false; $close.Text = 'Cancel'; $log.Clear()
    foreach ($b in $boxes.Values) { $b.Enabled = $false }
    $status.ForeColor = $dim; $status.Text = 'Installing. It may take a few minutes, depending on your connection.'
    [IO.File]::WriteAllText($logFile, "$(Get-Date -Format s) Windows $([Environment]::OSVersion.Version) PowerShell $($PSVersionTable.PSVersion)`r`n")
    $run.State = New-State $source $Target $boxes.Claude.Checked $boxes.Mcp.Checked $boxes.Desktop.Checked
    $run.Shell = [PowerShell]::Create()
    [void]$run.Shell.AddScript('param($S, $file) . $file; Start-Install').AddArgument($run.State).AddArgument("$PSScriptRoot\steps.ps1")
    [void]$run.Shell.BeginInvoke()
    $timer.Start()
})
$close.Add_Click({ $form.Close() })
$copy.Add_Click({ if ($log.Text) { [Windows.Forms.Clipboard]::SetText($log.Text) } })
$form.Add_FormClosing({
    param($from, $e)
    if (-not $run.Shell) { return }
    $e.Cancel = $true                                        # it closes by itself when the step stops
    if (-not $run.State.CanCancel -or $run.State.Cancel) { return }
    if ([Windows.Forms.MessageBox]::Show('Cancel the installation?', $form.Text, 'YesNo', 'Question') -eq 'Yes') {
        $run.State.Cancel = $true; $status.Text = 'Cancelling...'; $close.Enabled = $false
    }
})
if ($Auto) { $form.Add_Shown({ $go.PerformClick() }) }
[void]$form.ShowDialog()
if ($Auto -and $run.State.Result -ne 'ok') { exit 1 }
