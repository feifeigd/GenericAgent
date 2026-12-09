[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [string]$TargetDirectory
)

# Windows PowerShell may evaluate parameter defaults before PSScriptRoot is set.
# Resolve the default in the script body instead of in the param block.
if ([string]::IsNullOrWhiteSpace($TargetDirectory)) {
    $TargetDirectory = $PSScriptRoot
}

# Keep PATH manipulation independent of the registry so it can be tested safely.
function Get-PathComparisonKey {
    param([AllowNull()][AllowEmptyString()][string]$Entry)

    if ([string]::IsNullOrWhiteSpace($Entry)) {
        return ''
    }
    $value = [Environment]::ExpandEnvironmentVariables($Entry.Trim().Trim('"'))
    return $value.Replace('/', '\').TrimEnd([char[]]@('\', '/'))
}

function Get-UpdatedUserPath {
    param(
        [AllowNull()][AllowEmptyString()][string]$CurrentPath,
        [Parameter(Mandatory = $true)][string]$TargetDirectory
    )

    if ([string]::IsNullOrWhiteSpace($TargetDirectory) -or $TargetDirectory.Contains(';')) {
        throw 'The command directory must be nonempty and cannot contain a semicolon.'
    }
    $targetKey = Get-PathComparisonKey -Entry $TargetDirectory
    foreach ($entry in ($CurrentPath -split ';')) {
        if ([string]::Equals((Get-PathComparisonKey -Entry $entry), $targetKey,
                [StringComparison]::OrdinalIgnoreCase)) {
            return $CurrentPath
        }
    }

    if ([string]::IsNullOrEmpty($CurrentPath)) {
        return $TargetDirectory
    }
    if ($CurrentPath.EndsWith(';')) {
        return $CurrentPath + $TargetDirectory
    }
    return $CurrentPath + ';' + $TargetDirectory
}

function Send-EnvironmentChangeNotification {
    if (-not ('GaCli.EnvironmentNotification' -as [type])) {
        Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
namespace GaCli {
    public static class EnvironmentNotification {
        [DllImport("user32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        public static extern IntPtr SendMessageTimeout(
            IntPtr hWnd, uint msg, UIntPtr wParam, string lParam,
            uint flags, uint timeout, out UIntPtr result);
    }
}
'@
    }
    $result = [UIntPtr]::Zero
    $sent = [GaCli.EnvironmentNotification]::SendMessageTimeout(
        [IntPtr]0xffff, 0x001a, [UIntPtr]::Zero, 'Environment', 2, 2000, [ref]$result)
    if ($sent -eq [IntPtr]::Zero) {
        Write-Warning 'Windows did not acknowledge the environment change notification.'
    }
}

function Install-GaUserPath {
    [CmdletBinding(SupportsShouldProcess = $true)]
    param([Parameter(Mandatory = $true)][string]$TargetDirectory)

    $commandDirectory = (Get-Item -LiteralPath $TargetDirectory -ErrorAction Stop).FullName
    $projectDirectory = (Get-Item -LiteralPath (Join-Path $commandDirectory '..\..') -ErrorAction Stop).FullName
    $launcher = Join-Path $commandDirectory 'ga.cmd'
    $python = Join-Path $projectDirectory '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $launcher -PathType Leaf)) {
        throw "Command launcher not found: $launcher"
    }
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
        throw "Project Python not found: $python. Run uv sync in the project directory first."
    }
    if ($commandDirectory.Contains(';')) {
        throw 'Cannot install a PATH entry whose directory contains a semicolon.'
    }

    # -WhatIf exercises the real entry and validation, without prompting or writing.
    if (-not $PSCmdlet.ShouldProcess('HKCU\Environment\Path', "Add $commandDirectory to user PATH")) {
        return
    }

    Write-Host 'GenericAgent command installer (current user; no administrator rights needed)'
    Write-Host "Command directory: $commandDirectory"
    $answer = Read-Host 'Add this directory to your user PATH? [y/N]'
    if ($answer -notmatch '^(?i:y|yes)$') {
        Write-Host 'Cancelled. No environment settings were changed.'
        return
    }

    $key = $null
    $changed = $false
    try {
        $key = [Microsoft.Win32.Registry]::CurrentUser.CreateSubKey('Environment')
        if ($null -eq $key) {
            throw 'Cannot open the current user environment registry key.'
        }
        # Do not expand %VARIABLES% or replace user PATH with the merged process PATH.
        $currentPath = $key.GetValue('Path', $null,
            [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames)
        $kind = [Microsoft.Win32.RegistryValueKind]::ExpandString
        if ($null -ne $currentPath) {
            $kind = $key.GetValueKind('Path')
            if ($kind -ne [Microsoft.Win32.RegistryValueKind]::String -and
                    $kind -ne [Microsoft.Win32.RegistryValueKind]::ExpandString) {
                throw 'User PATH is not a string registry value; refusing to overwrite it.'
            }
        }
        $updatedPath = Get-UpdatedUserPath -CurrentPath $currentPath -TargetDirectory $commandDirectory
        if ($updatedPath -cne $currentPath) {
            $key.SetValue('Path', $updatedPath, $kind)
            $changed = $true
        }
    }
    finally {
        if ($null -ne $key) {
            $key.Dispose()
        }
    }

    if ($changed) {
        Write-Host 'User PATH updated. Existing entries and the registry value type were preserved.'
    }
    else {
        Write-Host 'The command directory is already in your user PATH; no duplicate was added.'
    }
    try {
        Send-EnvironmentChangeNotification
    }
    catch {
        Write-Warning "PATH was saved, but the environment notification failed: $($_.Exception.Message)"
    }
    Write-Host 'Restart your terminal application, then run: ga list'
    Write-Host 'Already running terminals and their parent applications keep their old environment.'
    Write-Host 'If another ga command takes priority, use where.exe ga to check command resolution.'
}

# Dot-sourcing loads only the functions; it never changes environment settings.
if ($MyInvocation.InvocationName -ne '.') {
    try {
        Install-GaUserPath -TargetDirectory $TargetDirectory -ErrorAction Stop
        exit 0
    }
    catch {
        Write-Error "Installation failed: $($_.Exception.Message)" -ErrorAction Continue
        exit 1
    }
}
