param(
  [string]$Bind = "127.0.0.1:8080",
  [string]$PublicUrl = "",
  [string]$DataDir = "$env:USERPROFILE\.local\state\ezchain",
  [string]$Token = $env:EZCHAIN_API_TOKEN,
  [string]$TlsCertPath = "",
  [string]$TlsKeyPath = "",
  [string]$ArtifactUrl = ""
)

$bindHost = $Bind.Substring(0, $Bind.LastIndexOf(':'))
if ($bindHost -notin @("127.0.0.1", "localhost", "::1", "[::1]")) {
  if (-not $TlsCertPath -or -not $TlsKeyPath) {
    Write-Error "non-loopback bind requires -TlsCertPath and -TlsKeyPath"
    exit 1
  }
  if (-not $Token) {
    Write-Error "non-loopback bind requires -Token"
    exit 1
  }
}

if ($ArtifactUrl) {
  Write-Host "artifact: $ArtifactUrl"
  Write-Host "Download and verify the release artifact before installing it."
}

New-Item -ItemType Directory -Force -Path $DataDir | Out-Null
if ($Token) {
  $configPath = Join-Path $DataDir "gateway.json"
  # Merge the key into the document, as the Python writer does: a re-install must apply
  # the new token instead of silently keeping the old one, and other keys must survive.
  $document = @{}
  if (Test-Path $configPath) {
    try {
      $loaded = Get-Content -Raw -Path $configPath | ConvertFrom-Json -ErrorAction Stop
      foreach ($property in $loaded.PSObject.Properties) {
        $document[$property.Name] = $property.Value
      }
    } catch {
      $document = @{}
    }
  }
  $document["api_token"] = $Token
  $document | ConvertTo-Json -Depth 10 | Set-Content -Path $configPath -Encoding utf8
  # The document holds the deployment token: only this account may read or write it.
  icacls $configPath /inheritance:r /grant:r "$($env:USERNAME):(R,W)" | Out-Null
  Write-Host "token: stored in $configPath (this account only)"
}
Write-Host "ezchain gateway install"
Write-Host "bind: $Bind"
Write-Host "data dir: $DataDir"
if ($PublicUrl) { Write-Host "connect: $PublicUrl (token required)" }
else { Write-Host "connect: http://$Bind (local loopback)" }
Write-Host "Live trading stays off by default."
$next = "ezchain-gateway install-service --data-dir `"$DataDir`" --bind `"$Bind`""
if ($TlsCertPath -and $TlsKeyPath) { $next += " --tls --tls-cert `"$TlsCertPath`" --tls-key `"$TlsKeyPath`"" }
Write-Host "Next: $next"
