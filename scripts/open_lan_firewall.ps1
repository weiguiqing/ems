# 以管理员身份运行：放行 EMS 局域网访问（TCP 8888）
# 右键 PowerShell → 以管理员身份运行，然后：
#   Set-ExecutionPolicy -Scope Process Bypass -Force
#   & "e:\惠州市景立创电子科技有限公司\EMS\scripts\open_lan_firewall.ps1"

$ErrorActionPreference = "Stop"
$RuleName = "EMS HTTP 8888"
$Port = 8888

$isAdmin = ([Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()).
    IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    Write-Host "请右键「以管理员身份运行」本脚本。"
    exit 1
}

$existing = Get-NetFirewallRule -DisplayName $RuleName -ErrorAction SilentlyContinue
if ($existing) {
    Enable-NetFirewallRule -DisplayName $RuleName
    Write-Host "已启用规则: $RuleName"
} else {
    New-NetFirewallRule -DisplayName $RuleName -Direction Inbound -Protocol TCP -LocalPort $Port -Action Allow -Profile Any | Out-Null
    Write-Host "已创建规则: $RuleName"
}

Write-Host ""
Write-Host "同事访问地址:"
Get-NetIPAddress -AddressFamily IPv4 |
    Where-Object { $_.IPAddress -like '192.168.*' } |
    ForEach-Object { Write-Host ("  http://{0}:{1}" -f $_.IPAddress, $Port) }
