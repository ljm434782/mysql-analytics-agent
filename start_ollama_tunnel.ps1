param(
    [string]$HostName,
    [string[]]$Hosts = @("192.168.1.125", "192.168.1.117", "192.168.1.114"),
    [string]$User = "root",
    [int]$LocalPort = 11435,
    [int]$RemotePort = 11435,
    [int]$ProbePort = 22,
    [int]$ProbeTimeoutMs = 1500
)

function Test-TcpPort {
    param(
        [string]$Address,
        [int]$Port,
        [int]$TimeoutMs
    )

    try {
        $client = New-Object System.Net.Sockets.TcpClient
        $iar = $client.BeginConnect($Address, $Port, $null, $null)
        $ok = $iar.AsyncWaitHandle.WaitOne($TimeoutMs)
        if (-not $ok) {
            $client.Close()
            return $false
        }
        $client.EndConnect($iar)
        $client.Close()
        return $true
    } catch {
        return $false
    }
}

if (-not $HostName) {
    $HostName = $Hosts | Where-Object { Test-TcpPort -Address $_ -Port $ProbePort -TimeoutMs $ProbeTimeoutMs } | Select-Object -First 1
}

if (-not $HostName) {
    Write-Error "No reachable host found on port $ProbePort. Checked: $($Hosts -join ', ')"
    exit 1
}

$target = "$User@$HostName"
$forward = "$LocalPort`:127.0.0.1`:$RemotePort"

Write-Host "Forwarding http://127.0.0.1:$LocalPort to $target via 127.0.0.1:$RemotePort"
& ssh -o ServerAliveInterval=30 -o ServerAliveCountMax=3 -N -L $forward $target
