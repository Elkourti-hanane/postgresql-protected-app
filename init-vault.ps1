$ErrorActionPreference = "Stop"

Write-Host "Waiting for OpenBao..."
for ($i = 0; $i -lt 30; $i++) {
    docker exec -e BAO_ADDR=http://127.0.0.1:8200 openbao-server bao status *> $null
    if ($LASTEXITCODE -eq 0) { break }
    Start-Sleep -Seconds 2
}

$baoExec = "docker exec -e BAO_ADDR=http://127.0.0.1:8200 -e BAO_TOKEN=root openbao-server bao"

$authList = docker exec -e BAO_ADDR=http://127.0.0.1:8200 -e BAO_TOKEN=root openbao-server bao auth list
if ($authList -notmatch "approle/") {
    Write-Host "Enabling AppRole..."
    Invoke-Expression "$baoExec auth enable approle"
}

Write-Host "Writing policy..."
"path ""secret/data/db-creds"" {`n  capabilities = [""read""]`n}" | docker exec -i -e BAO_ADDR=http://127.0.0.1:8200 -e BAO_TOKEN=root openbao-server bao policy write pinger-policy -

Write-Host "Writing secret..."
Invoke-Expression "$baoExec kv put secret/db-creds username=""appuser"" password=""apppass123"""

Write-Host "Creating role..."
Invoke-Expression "$baoExec write auth/approle/role/pinger-role token_policies=""pinger-policy"" token_ttl=1h token_max_ttl=4h"

$roleId = (Invoke-Expression "$baoExec read -field=role_id auth/approle/role/pinger-role/role-id").Trim()
$secretId = (Invoke-Expression "$baoExec write -f -field=secret_id auth/approle/role/pinger-role/secret-id").Trim()

$envContent = @"
DB_HOST=postgres
POLL_INTERVAL_SECONDS=5
LOG_FILE=

VAULT_ADDR=http://openbao:8200
VAULT_SECRET_PATH=db-creds
VAULT_SECRET_MOUNT=secret
VAULT_ROLE_ID=$roleId
VAULT_SECRET_ID=$secretId
"@
Set-Content -Path ".env" -Value $envContent -Encoding ASCII

Write-Host "ROLE_ID=$roleId"
Write-Host "SECRET_ID=$secretId"
Write-Host ".env updated automatically."