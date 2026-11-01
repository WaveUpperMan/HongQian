[CmdletBinding()]
param(
    [switch]$Enable,
    [string]$LogRoot = 'D:\HarmonyTools\host-setup'
)

# Default is read-only diagnosis. -Enable changes only the two supported
# Windows platform features below, requires elevation, and never reboots.
$ErrorActionPreference = 'Stop'
$featureNames = @('HypervisorPlatform', 'VirtualMachinePlatform')
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
New-Item -ItemType Directory -Path $LogRoot -Force | Out-Null
$reportPath = Join-Path $LogRoot ("platforms-$stamp.json")
$transcriptPath = Join-Path $LogRoot ("platforms-$stamp.log")
$principal = [Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()
$isAdmin = $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
$report = [ordered]@{
    mode = $(if ($Enable) { 'enable' } else { 'diagnose' })
    administrator = $isAdmin
    windows = (Get-CimInstance Win32_OperatingSystem).Caption
    hypervisor_present = (Get-CimInstance Win32_ComputerSystem).HypervisorPresent
    before = @()
    operations = @()
    after = @()
    automatic_restart = $false
    status = 'diagnosed'
}
$exitCode = 0
Start-Transcript -Path $transcriptPath | Out-Null
try {
    $report.before = @(Get-CimInstance Win32_OptionalFeature |
        Where-Object { $_.Name -in $featureNames } |
        Select-Object Name, InstallState)
    $report.before | Format-Table -AutoSize
    if ($Enable) {
        if (-not $isAdmin) { throw 'Run this script as administrator to enable Windows features.' }
        foreach ($featureName in $featureNames) {
            $feature = Get-WindowsOptionalFeature -Online -FeatureName $featureName
            if ($feature.State -eq 'Enabled') {
                $report.operations += [ordered]@{ feature = $featureName; result = 'already_enabled' }
                continue
            }
            Write-Output "Enabling $featureName without restarting..."
            $result = Enable-WindowsOptionalFeature -Online -FeatureName $featureName -All -NoRestart
            $report.operations += [ordered]@{
                feature = $featureName
                result = 'enabled'
                restart_needed = [bool]$result.RestartNeeded
            }
        }
        $report.status = 'features_enabled_restart_manually_then_retest'
        Write-Output 'Save your work and restart manually when convenient. No restart was requested by this script.'
        Write-Output 'This does not install the full Hyper-V role or prove that the HarmonyOS emulator can start.'
    }
    $report.after = @(Get-CimInstance Win32_OptionalFeature |
        Where-Object { $_.Name -in $featureNames } |
        Select-Object Name, InstallState)
}
catch {
    $report.status = 'failed'
    $report.error = $_.Exception.Message
    Write-Output ("ERROR: " + $_.Exception.Message)
    $exitCode = 1
}
finally {
    $report | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $reportPath -Encoding UTF8
    Write-Output "Report: $reportPath"
    Stop-Transcript | Out-Null
}
exit $exitCode
