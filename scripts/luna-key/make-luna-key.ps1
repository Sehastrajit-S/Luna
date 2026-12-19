<#
.SYNOPSIS
  Turns a USB stick into a Luna key: plug it into a Luna device phone and the phone opens Luna.

.DESCRIPTION
  Writes <drive>\luna\key (a random secret) and <drive>\luna\config.json (where the
  phone finds the Luna server). The phone pairs with the first key it sees.

  By default the server URL is the Tailscale address of the machine named -ServerHost
  (required unless you give -ServerUrl) on port 8899, where Luna is shared with `tailscale serve --https=8899`.
  A phone signed in to the same Tailscale account needs no token, so none is written unless
  you pass -IncludeToken. Anyone holding a stick with the token has full access to that Luna.

.EXAMPLE
  .\scripts\luna-key\make-luna-key.ps1 -Drive G
.EXAMPLE
  .\scripts\luna-key\make-luna-key.ps1 -Drive G -ServerUrl http://192.168.0.20:8899 -IncludeToken
#>
param(
  [Parameter(Mandatory)] [string] $Drive,
  [string] $ServerUrl,
  # Tailnet machine that runs Luna; used when -ServerUrl is not given.
  [string] $ServerHost,
  [switch] $IncludeToken,
  # Replace an existing key. The phone then has to be unpaired before it accepts the new one.
  [switch] $NewKey
)

$ErrorActionPreference = 'Stop'
$repo = Resolve-Path (Join-Path $PSScriptRoot '..\..')
$letter = $Drive.TrimEnd(':', '\').ToUpper()

$vol = Get-Volume -DriveLetter $letter -ErrorAction SilentlyContinue
if (-not $vol) { throw "No drive $letter`:" }
if ($vol.DriveType -ne 'Removable') { throw "$letter`: is not a removable USB drive ($($vol.DriveType)). Refusing." }

if (-not $ServerUrl) {
  if (-not $ServerHost) { throw 'Pass -ServerHost (the tailnet machine running Luna) or -ServerUrl.' }
  $ts ='C:\Program Files\Tailscale\tailscale.exe'
  if (-not (Test-Path $ts)) { throw 'Tailscale not found. Pass -ServerUrl.' }
  $status = & $ts status --json | ConvertFrom-Json
  $nodes = @($status.Self) + @($status.Peer.PSObject.Properties.Value)
  $node = $nodes | Where-Object { $_.HostName -eq $ServerHost -or $_.DNSName -like "$ServerHost.*" } | Select-Object -First 1
  if (-not $node) { throw "No machine named $ServerHost on your tailnet. Pass -ServerHost or -ServerUrl." }
  $dns = $node.DNSName.TrimEnd('.')
  $ServerUrl = "https://$dns`:8899"
}

$dir = "$letter`:\luna"
New-Item -ItemType Directory -Force $dir | Out-Null
$keyFile = Join-Path $dir 'key'

if ((Test-Path $keyFile) -and -not $NewKey) {
  Write-Host "Keeping the existing key on $letter`: (pass -NewKey to replace it)."
} else {
  $bytes = New-Object byte[] 32
  [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
  [IO.File]::WriteAllText($keyFile, (($bytes | ForEach-Object { $_.ToString('x2') }) -join ''))
  Write-Host "Wrote a new key to $keyFile"
}

$config = [ordered]@{ serverUrl = $ServerUrl.TrimEnd('/') }
if ($IncludeToken) {
  # The token lives in the server's data/local_api_token (on a Docker install: inside the container).
  $tokenFile = Join-Path $repo 'data\local_api_token'
  if (-not (Test-Path $tokenFile)) { throw "No access token at $tokenFile. Copy it from the server's data/local_api_token." }
  $config.token = (Get-Content $tokenFile -Raw).Trim()
}
[IO.File]::WriteAllText((Join-Path $dir 'config.json'), ($config | ConvertTo-Json))

Write-Host "Luna key ready on $letter`: -> $($config.serverUrl)$(if ($IncludeToken) { ' (with access token)' })"
