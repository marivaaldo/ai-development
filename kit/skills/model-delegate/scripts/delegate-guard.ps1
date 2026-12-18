# Harness-neutral pre-tool guard for the model-delegate skill.
# PowerShell port of delegate-guard.sh: keep the two in sync.
#
# Blocks an unbounded read of a large text file and tells the agent to delegate
# the read to the worker model (or to read a line range). Works as a pre-tool
# hook in any harness that runs a command, passes the tool call as JSON on
# stdin, and treats exit code 2 (or a JSON deny) as "block".
#
# Usage (as a hook command):
#   powershell -NoProfile -ExecutionPolicy Bypass -File delegate-guard.ps1 [--style exit2|json-deny]
#
#   --style exit2      (default) reason on stderr, exit 2. Claude Code, Gemini CLI, Windsurf/Devin.
#   --style json-deny  deny JSON on stdout, exit 0. Codex.
#
# Environment:
#   MODEL_DELEGATE_GUARD=off        disable the guard (always allow)
#   MODEL_DELEGATE_MIN_LINES=350    line threshold
#   MODEL_DELEGATE_MIN_BYTES=40000  size threshold (catches minified single-line files)
#
# Input is read tolerantly: the file path, shell command, and range arguments
# are looked up under the key names used by each supported harness.
#
# Calls made by a subagent (the hook input carries a non-empty agent_id, as in
# Claude Code) are always allowed: the guard protects the main context, and the
# worker must be able to read the files delegated to it. A headless worker has
# no such marker, so launch it with MODEL_DELEGATE_GUARD=off.
#
# This is a token-saving heuristic, NOT a security control. It only inspects
# plain `cat`-style commands (including Get-Content, gc, and type) and fails
# open on anything it cannot parse. Runs on Windows PowerShell 5.1 and
# PowerShell 7+, with no external dependency.

$ErrorActionPreference = 'Stop'

if ($env:MODEL_DELEGATE_GUARD -eq 'off') { exit 0 }

$MinLines = 350
$MinBytes = 40000
if ($env:MODEL_DELEGATE_MIN_LINES -match '^\d+$') { $MinLines = [long]$env:MODEL_DELEGATE_MIN_LINES }
if ($env:MODEL_DELEGATE_MIN_BYTES -match '^\d+$') { $MinBytes = [long]$env:MODEL_DELEGATE_MIN_BYTES }

$Style = 'exit2'
for ($i = 0; $i -lt $args.Count; $i++) {
    if ($args[$i] -eq '--style' -and ($i + 1) -lt $args.Count) { $Style = $args[$i + 1] }
}

# -- helpers -------------------------------------------------------------------

function Get-FirstString {
    param([object[]]$Values)
    foreach ($v in $Values) { if ($v -is [string]) { return $v } }
    return ''
}

function Test-BoundedRead {
    param($ToolInput)
    if ($ToolInput -isnot [System.Management.Automation.PSCustomObject]) { return $false }
    $limit = $ToolInput.limit
    if (($limit -is [int] -or $limit -is [long] -or $limit -is [double] -or $limit -is [decimal]) -and $limit -gt $MinLines) {
        return $false
    }
    foreach ($key in 'offset', 'limit', 'start_line', 'end_line', 'line_start', 'line_end') {
        if ($null -ne $ToolInput.$key) { return $true }
    }
    return $false
}

# Returns a size description when the file is a large text file, otherwise $null.
function Get-LargeFileSize {
    param([string]$Path)
    if (-not $Path) { return $null }
    try {
        # Git Bash style /c/dir/file -> c:/dir/file
        $native = $Path
        if ($env:OS -eq 'Windows_NT') { $native = $native -replace '^/([A-Za-z])/', '$1:/' }
        $full = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($native)
        if (-not [System.IO.File]::Exists($full)) { return $null }

        $stream = [System.IO.File]::Open($full, 'Open', 'Read', 'ReadWrite')
        try {
            $buffer = New-Object byte[] 65536
            $lines = 0L
            $bytes = 0L
            $hasText = $false
            while (($read = $stream.Read($buffer, 0, $buffer.Length)) -gt 0) {
                if ([Array]::IndexOf($buffer, [byte]0, 0, $read) -ge 0) { return $null }  # binary: never block
                $bytes += $read
                $pos = 0
                while (($hit = [Array]::IndexOf($buffer, [byte]10, $pos, $read - $pos)) -ge 0) {
                    if ($hit -gt $pos) { $hasText = $true }
                    $lines++
                    $pos = $hit + 1
                }
                if ($pos -lt $read) { $hasText = $true }
            }
        } finally {
            $stream.Dispose()
        }
    } catch {
        return $null
    }
    if (-not $hasText) { return $null }
    if ($lines -gt $MinLines) { return "$lines lines" }
    if ($bytes -gt $MinBytes) { return "$bytes bytes" }
    return $null
}

function Stop-Read {
    param([string]$Path, [string]$Size)
    $msg = "Blocked by model-delegate: $Path is large ($Size; limit $MinLines lines). To understand it, delegate the read to the worker model (see the model-delegate skill). To edit it, read only the line range you need (offset/limit or Get-Content -TotalCount). Do not retry the same full read."
    if ($Style -eq 'json-deny') {
        $deny = @{ hookSpecificOutput = @{
            hookEventName            = 'PreToolUse'
            permissionDecision       = 'deny'
            permissionDecisionReason = $msg
        } }
        [Console]::Out.WriteLine((ConvertTo-Json $deny -Compress))
        exit 0
    }
    [Console]::Error.WriteLine($msg)
    exit 2
}

# -- input parsing -------------------------------------------------------------

try {
    $reader = New-Object System.IO.StreamReader([Console]::OpenStandardInput(), [System.Text.Encoding]::UTF8)
    $raw = $reader.ReadToEnd()
    if (-not $raw.Trim()) { exit 0 }
    $data = ConvertFrom-Json $raw
} catch {
    exit 0  # cannot parse: fail open
}

# -- decision ------------------------------------------------------------------

# Subagent (worker) calls are never blocked.
if ($data.agent_id) { exit 0 }

$ti = $data.tool_input
$tf = $data.tool_info
$file = Get-FirstString @($ti.file_path, $ti.absolute_path, $ti.path, $tf.file_path)
$cmd = Get-FirstString @($ti.command, $ti.cmd, $tf.command_line)

# Direct file-read tool call.
if ($file -and -not (Test-BoundedRead $ti)) {
    $size = Get-LargeFileSize $file
    if ($size) { Stop-Read $file $size }
    exit 0
}

# Shell command: only plain `cat`-style reads are inspected.
if (-not $cmd) { exit 0 }

# Drop harmless fd redirections so `cat f 2>&1` is still seen as a plain read.
$plain = $cmd -replace '[0-9]*>&[0-9-]', '' -replace '[0-9]*> */dev/null', '' -replace '[0-9]*> *\$null', ''
if ($plain -match '[|&;<>`\r\n]|\$\(') { exit 0 }  # compound: fail open

$words = @($plain -split '\s+' | Where-Object { $_ })
if ($words.Count -lt 2) { exit 0 }

$program = ($words[0] -split '[\\/]')[-1]
if (@('cat', 'bat', 'batcat', 'less', 'more', 'nl', 'get-content', 'gc', 'type') -notcontains $program) { exit 0 }

# A small -TotalCount / -Head / -First / -Tail / -Last is already a bounded read.
for ($i = 1; $i -lt ($words.Count - 1); $i++) {
    if ($words[$i] -match '^-(TotalCount|Head|First|Tail|Last)$' -and
        $words[$i + 1] -match '^\d+$' -and [long]$words[$i + 1] -le $MinLines) {
        exit 0
    }
}

foreach ($word in $words[1..($words.Count - 1)]) {
    if ($word.StartsWith('-')) { continue }
    $size = Get-LargeFileSize $word
    if ($size) { Stop-Read $word $size }
}

exit 0
