# provisioning/endpoint/windows/nawari_nem_probe.ps1
# Nawari End-User Network Experience Monitoring (EU-NEM) - Windows 10/11 Probe
# Lightweight, non-privileged PowerShell diagnostic script for Zabbix Agent 2 Active Checks.
# Discovers hardware identity, network adapters, Wi-Fi radio metrics, and passive application
# connections correlated with the Windows DNS client cache.
# Windows x64 target; Windows 11 ARM64 x64 emulation requires runtime validation.

[CmdletBinding()]
param (
    [string]$Action = "all",
    [string]$CorporateDnsHost = "corp.kenya-airways.com",
    [string]$PublicDnsHost = "google.com",
    [string]$CorporateServiceHost = "10.2.1.10",
    [int]$CorporateServicePort = 389,
    [int]$MaxConnectionSamples = 40
)

$ErrorActionPreference = "SilentlyContinue"

function Get-EndpointIdentity {
    $computerName = $env:COMPUTERNAME
    if (-not $computerName) { $computerName = [System.Environment]::MachineName }
    $domain = ""
    $manufacturer = ""
    $model = ""
    $serialNumber = ""
    $chassisUuid = ""
    $osCaption = ""
    $osVersion = ""
    $osBuild = ""
    $machineGuid = ""
    $intuneDeviceId = ""

    # 1. Native Architecture Detection
    # On Windows 11 ARM64 running an x64 binary under Prism emulation:
    # - $env:PROCESSOR_ARCHITECTURE is "AMD64"
    # - $env:PROCESSOR_ARCHITEW6432 is empty (only set for 32-bit processes)
    # We inspect system registry, Win32_Processor CIM, .NET RuntimeInformation, and CentralProcessor Identifier.
    $processArch = if ($env:PROCESSOR_ARCHITECTURE) { $env:PROCESSOR_ARCHITECTURE } else { "Unknown" }
    $nativeArch = $processArch

    # Strategy 1A: Non-virtualized System Environment Registry
    try {
        $regSysEnv = Get-ItemProperty "HKLM:\SYSTEM\CurrentControlSet\Control\Session Manager\Environment" -ErrorAction SilentlyContinue
        if ($regSysEnv -and $regSysEnv.PROCESSOR_ARCHITECTURE) {
            $regArch = $regSysEnv.PROCESSOR_ARCHITECTURE.ToString().ToUpper()
            if ($regArch -match "ARM64") { $nativeArch = "ARM64" }
            elseif ($regArch -match "AMD64|X64") { $nativeArch = "AMD64" }
        }
    } catch {}

    # Strategy 1B: CIM Win32_Processor (12 = ARM64, 9 = x64, 5 = ARM, 0 = x86)
    try {
        $proc = Get-CimInstance Win32_Processor -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($proc) {
            if ($proc.Architecture -eq 12) { $nativeArch = "ARM64" }
            elseif ($proc.Architecture -eq 9 -and $nativeArch -ne "ARM64") { $nativeArch = "AMD64" }
        }
    } catch {}

    # Strategy 1C: .NET RuntimeInformation (if available in .NET Framework / Core)
    try {
        $rtType = [System.Type]::GetType("System.Runtime.InteropServices.RuntimeInformation")
        if ($rtType) {
            $runtimeOsArch = [System.Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString().ToUpper()
            if ($runtimeOsArch -match "ARM64") { $nativeArch = "ARM64" }
            elseif ($runtimeOsArch -match "X64|AMD64" -and $nativeArch -ne "ARM64") { $nativeArch = "AMD64" }
        }
    } catch {}

    # Strategy 1D: CentralProcessor Identifier Check
    try {
        $cpuId = (Get-ItemProperty "HKLM:\HARDWARE\DESCRIPTION\System\CentralProcessor\0" -ErrorAction SilentlyContinue).Identifier
        if ($cpuId -and $cpuId -match "ARMv8|ARM64|Qualcomm|Apple") {
            $nativeArch = "ARM64"
        }
    } catch {}

    # Prefer the native OS API even when this PowerShell process is emulated.
    try {
        if (-not ('NawariNativeMachine' -as [type])) {
            Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class NawariNativeMachine {
    [DllImport("kernel32.dll", SetLastError=true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    public static extern bool IsWow64Process2(IntPtr process, out ushort processMachine, out ushort nativeMachine);
}
'@
        }
        [UInt16]$processMachine = 0; [UInt16]$nativeMachine = 0
        if ([NawariNativeMachine]::IsWow64Process2([IntPtr](-1), [ref]$processMachine, [ref]$nativeMachine)) {
            if ($nativeMachine -eq 0xAA64) { $nativeArch = 'ARM64' }
            elseif ($nativeMachine -eq 0x8664) { $nativeArch = 'AMD64' }
            else { $nativeArch = 'Unsupported' }
        }
    } catch { $nativeArch = 'Unknown' }

    # Emulation State Assessment
    $isEmulated = $false
    $emulationLayer = "Native"
    if ($nativeArch -eq "ARM64" -and $processArch -ne "ARM64") {
        $isEmulated = $true
        $emulationLayer = "Windows_Prism_x64"
    } elseif ($nativeArch -eq "AMD64" -and $processArch -eq "x86") {
        $isEmulated = $true
        $emulationLayer = "WOW64_x86"
    }

    # 2. Hardware Identity and Firmware Information
    try {
        $cs = Get-CimInstance Win32_ComputerSystem -ErrorAction SilentlyContinue
        if ($cs) {
            $domain = $cs.Domain
            $manufacturer = $cs.Manufacturer
            $model = $cs.Model
        }
    } catch {}

    try {
        $os = Get-CimInstance Win32_OperatingSystem -ErrorAction SilentlyContinue
        if ($os) {
            $osCaption = $os.Caption
            $osVersion = $os.Version
            $osBuild = $os.BuildNumber
        }
    } catch {}

    try {
        $bios = Get-CimInstance Win32_BIOS -ErrorAction SilentlyContinue
        if ($bios -and $bios.SerialNumber) {
            $serialNumber = $bios.SerialNumber.Trim()
        }
    } catch {}

    try {
        $csp = Get-CimInstance Win32_ComputerSystemProduct -ErrorAction SilentlyContinue
        if ($csp) {
            if ($csp.UUID) { $chassisUuid = $csp.UUID.Trim() }
            if (-not $serialNumber -and $csp.IdentifyingNumber) {
                $serialNumber = $csp.IdentifyingNumber.Trim()
            }
        }
    } catch {}

    if (-not $serialNumber) {
        try {
            $bb = Get-CimInstance Win32_BaseBoard -ErrorAction SilentlyContinue
            if ($bb -and $bb.SerialNumber) {
                $serialNumber = $bb.SerialNumber.Trim()
            }
        } catch {}
    }

    try {
        $crypto = Get-ItemProperty "HKLM:\SOFTWARE\Microsoft\Cryptography" -ErrorAction SilentlyContinue
        if ($crypto -and $crypto.MachineGuid) {
            $machineGuid = $crypto.MachineGuid
        }
    } catch {}

    # 3. Attempt to resolve Intune / Entra ID Managed Device ID
    try {
        $enrollmentKeys = Get-ChildItem "HKLM:\SOFTWARE\Microsoft\Enrollments" -Recurse -ErrorAction SilentlyContinue
        foreach ($k in $enrollmentKeys) {
            $prop = Get-ItemProperty $k.PSPath -ErrorAction SilentlyContinue
            if ($prop -and $prop.DMProcessID -and $prop.ProviderID -match "MS DM Server") {
                if ($prop.AADDeviceID) { $intuneDeviceId = $prop.AADDeviceID; break }
                if ($prop.DeviceID) { $intuneDeviceId = $prop.DeviceID; break }
            }
        }
    } catch {}

    return @{
        computer_name = $computerName
        domain = $domain
        os_name = $osCaption
        os_version = $osVersion
        os_build = $osBuild
        os_arch = $nativeArch
        native_os_arch = $nativeArch
        process_arch = $processArch
        is_emulated = $isEmulated
        emulation_layer = $emulationLayer
        hardware_vendor = $manufacturer
        hardware_model = $model
        serial_number = $serialNumber
        chassis_uuid = $chassisUuid
        machine_guid = $machineGuid
        intune_device_id = $intuneDeviceId
        identity_anchor = if ($intuneDeviceId) { $intuneDeviceId } elseif ($chassisUuid) { $chassisUuid } else { $computerName }
    }
}

function Get-NetworkInterfacesAndRouting {
    $interfaces = @(); $routes = @(); $limitations = @(); $metrics = @{}
    try {
        Get-NetIPInterface -ErrorAction Stop | ForEach-Object { $metrics["$($_.InterfaceIndex):$($_.AddressFamily)"] = $_.InterfaceMetric }
        $routes = @(Get-NetRoute -ErrorAction Stop | Where-Object { $_.DestinationPrefix -in @('0.0.0.0/0','::/0') } | Select-Object -First 32 | ForEach-Object {
            $family = if ($_.DestinationPrefix -eq '::/0') { 'IPv6' } else { 'IPv4' }
            $metric = $metrics["$($_.InterfaceIndex):$family"]
            @{ destination=$_.DestinationPrefix; gateway=$_.NextHop; interface_index=$_.InterfaceIndex;
               route_metric=$_.RouteMetric; interface_metric=$metric;
               effective_metric=if ($null -ne $metric) { [int]$_.RouteMetric+[int]$metric } else { $null } }
        })
    } catch { $limitations += 'Default-route details unavailable' }
    $all = @([System.Net.NetworkInformation.NetworkInterface]::GetAllNetworkInterfaces())
    foreach ($adapter in ($all | Select-Object -First 64)) {
        try {
            $props = $adapter.GetIPProperties()
            $index = $null; $mtu = $null
            try { $v4=$props.GetIPv4Properties(); $index=$v4.Index; $mtu=$v4.Mtu } catch {}
            if ($null -eq $index) { try { $index=$props.GetIPv6Properties().Index } catch {} }
            $stats = $adapter.GetIPStatistics()
            $speed = if ($adapter.Speed -gt 0 -and $adapter.OperationalStatus -eq 'Up') { $adapter.Speed } else { $null }
            $interfaces += @{
                stable_id=$adapter.Id; name=$adapter.Name; description=$adapter.Description; index=$index; if_index=$index;
                type=$adapter.NetworkInterfaceType.ToString(); operational_state=$adapter.OperationalStatus.ToString();
                addresses=@($props.UnicastAddresses | Select-Object -First 16 | ForEach-Object { $_.Address.ToString() });
                mac_address=if ($adapter.GetPhysicalAddress().GetAddressBytes().Length) { $adapter.GetPhysicalAddress().ToString() } else { $null };
                mtu=$mtu; negotiated_link_speed_bps=$speed;
                dns_resolvers=@($props.DnsAddresses | ForEach-Object { $_.ToString() }); dns_suffix=$props.DnsSuffix;
                gateways=@($props.GatewayAddresses | ForEach-Object { $_.Address.ToString() });
                counters=@{ rx_bytes=$stats.BytesReceived; tx_bytes=$stats.BytesSent; rx_errors=$stats.IncomingPacketsWithErrors;
                    tx_errors=$stats.OutgoingPacketsWithErrors; rx_discards=$stats.IncomingPacketsDiscarded; tx_discards=$stats.OutgoingPacketsDiscarded };
                vpn_candidate=($adapter.NetworkInterfaceType -eq 'Tunnel' -or $adapter.Description -match 'VPN|TAP|AnyConnect|GlobalProtect|WireGuard|Fortinet|Tailscale')
            }
        } catch { $limitations += "Interface observation failed: $($adapter.Name)" }
    }
    $best = @($routes | Where-Object { $_.destination -eq '0.0.0.0/0' -and $null -ne $_.effective_metric } | Sort-Object effective_metric | Select-Object -First 1)
    $active = if ($best.Count) { @($interfaces | Where-Object { $_.index -eq $best[0].interface_index } | Select-Object -First 1) } else { @() }
    $activeInterface = if ($active.Count) { $active[0] } else { $null }
    return @{
        interfaces=$interfaces; routes=$routes; interfaces_partial=($all.Count -gt 64); interface_limit=64;
        active_interface=if ($activeInterface) { $activeInterface.name } else { $null };
        active_ip=if ($activeInterface) { @($activeInterface.addresses | Where-Object { $_ -notmatch ':' } | Select-Object -First 1)[0] } else { $null };
        interface_type=if ($activeInterface) { $activeInterface.type } else { 'UNKNOWN' };
        default_gateway_ip=if ($best.Count) { $best[0].gateway } else { $null };
        dns_resolvers=if ($activeInterface) { $activeInterface.dns_resolvers } else { @() };
        vpn_active=$null; vpn_adapter_present=(@($interfaces | Where-Object vpn_candidate).Count -gt 0);
        vpn_state_reason='A tunnel adapter does not establish a connected corporate VPN session'; limitations=$limitations
    }
}

function Get-GatewayDiagnostics {
    $network = Get-NetworkInterfacesAndRouting
    $gateway = $network.default_gateway_ip
    $result = @{ gateway_ip=$gateway; default_route_configured=($null -ne $gateway);
        reachable=$null; icmp_reachable=$null; rtt_ms=$null; icmp_rtt_ms=$null; loss_pct=$null;
        measurement_type='icmp_echo'; vantage='endpoint'; packets_sent=0; packets_received=0;
        diagnostics_note='No default gateway route observed'; error=$null }
    if (-not $gateway) { return $result }
    $ping = New-Object System.Net.NetworkInformation.Ping
    try {
        $reply = $ping.Send($gateway,1000)
        $result.packets_sent=1
        $result.reachable=($reply.Status -eq [System.Net.NetworkInformation.IPStatus]::Success)
        $result.icmp_reachable=$result.reachable
        $result.loss_pct=if ($result.reachable) { 0.0 } else { 100.0 }
        if ($result.reachable) {
            $result.packets_received=1; $result.rtt_ms=[double]$reply.RoundtripTime; $result.icmp_rtt_ms=$result.rtt_ms
        }
        $result.diagnostics_note=if ($result.reachable) { 'Gateway replied to ICMP echo' } else { 'No successful ICMP echo reply; this does not establish universal gateway unavailability' }
        $result.error=if ($result.reachable) { $null } else { $reply.Status.ToString() }
    } catch { $result.error='icmp_execution_failed'; $result.diagnostics_note='ICMP test could not be completed' }
    finally { $ping.Dispose() }
    return $result
}

function Get-DnsDiagnostics {
    param(
        [string]$targetHost = "corp.kenya-airways.com",
        [string]$fallbackHost = "google.com"
    )

    $dnsServers = @()
    try {
        $dnsList = (Get-DnsClientServerAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue | Where-Object { $_.ServerAddresses.Count -gt 0 }).ServerAddresses
        if ($dnsList) { $dnsServers = @($dnsList) }
    } catch {}
    $primaryDns = $null # OS resolver may select a different interface/server; configured list is separate evidence

    # Measure Target DNS lookup independently (preserves exact error code and duration)
    $corpSw = [System.Diagnostics.Stopwatch]::StartNew()
    $corpSuccess = $false
    $corpResolvedIps = @()
    $corpErrCode = $null
    $corpErrMsg = $null

    try {
        $pending = [System.Net.Dns]::GetHostEntryAsync($targetHost)
        if (-not $pending.Wait(2000)) { throw [System.TimeoutException]::new("DNS lookup timed out") }
        $entry = $pending.GetAwaiter().GetResult()
        $corpSw.Stop()
        if ($entry -and $entry.AddressList -and $entry.AddressList.Count -gt 0) {
            $corpSuccess = $true
            $corpResolvedIps = @($entry.AddressList | ForEach-Object { $_.ToString() })
        }
    } catch {
        $corpSw.Stop()
        $corpSuccess = $false
        $ex = $_.Exception
        if ($ex.InnerException) { $ex = $ex.InnerException }
        if ($ex -is [System.Net.Sockets.SocketException]) {
            if ($ex.SocketErrorCode -eq [System.Net.Sockets.SocketError]::HostNotFound) {
                $corpErrCode = "DNS_ERROR_RCODE_NAME_ERROR"
                $corpErrMsg = "Name does not exist in DNS (NXDOMAIN)"
            } elseif ($ex.SocketErrorCode -eq [System.Net.Sockets.SocketError]::TimedOut) {
                $corpErrCode = "DNS_ERROR_TIMEOUT"
                $corpErrMsg = "DNS query timed out"
            } else {
                $corpErrCode = $ex.SocketErrorCode.ToString()
                $corpErrMsg = $ex.Message
            }
        } else {
            $corpErrCode = "DNS_LOOKUP_FAILED"
            $corpErrMsg = $ex.Message
        }
    }

    $corpDurationMs = [math]::Round($corpSw.Elapsed.TotalMilliseconds, 2)

    # Measure Public/Internet DNS lookup independently (no stopwatch accumulation)
    $netSw = [System.Diagnostics.Stopwatch]::StartNew()
    $netSuccess = $false
    $netResolvedIps = @()
    $netErrCode = $null

    try {
        $pending = [System.Net.Dns]::GetHostEntryAsync($fallbackHost)
        if (-not $pending.Wait(2000)) { throw [System.TimeoutException]::new("Public DNS lookup timed out") }
        $netEntry = $pending.GetAwaiter().GetResult()
        $netSw.Stop()
        if ($netEntry -and $netEntry.AddressList -and $netEntry.AddressList.Count -gt 0) {
            $netSuccess = $true
            $netResolvedIps = @($netEntry.AddressList | ForEach-Object { $_.ToString() })
        }
    } catch {
        $netSw.Stop()
        $netSuccess = $false
        $netErrCode = "DNS_LOOKUP_FAILED"
    }

    $netDurationMs = [math]::Round($netSw.Elapsed.TotalMilliseconds, 2)

    return @{
        server_ip = $primaryDns
        target_host = $targetHost
        success = $corpSuccess
        error_code = $corpErrCode
        error_message = $corpErrMsg
        lookup_duration_ms = $corpDurationMs
        latency_ms = $corpDurationMs
        resolved_ips = $corpResolvedIps
        internet_dns = @{
            target_host = $fallbackHost
            success = $netSuccess
            error_code = $netErrCode
            lookup_duration_ms = $netDurationMs
            latency_ms = $netDurationMs
            resolved_ips = $netResolvedIps
        }
    }
}

function Get-WifiDiagnostics {
    # netsh is localized and can be privacy restricted. Never assume "disconnected"
    # when no state was obtained, or translate quality percent to measured dBm.
    $result = @{ state='unknown'; ssid=$null; bssid=$null; signal_pct=$null;
        rssi_dbm=$null; noise_dbm=$null; snr_db=$null; radio_type=$null;
        band=$null; channel=$null; rx_rate_mbps=$null; tx_rate_mbps=$null;
        auth=$null; cipher=$null; limitation='netsh output is locale and permission dependent; RSSI and noise not measured' }
    try {
        $output = netsh wlan show interfaces
        foreach ($line in ($output -split "`r?`n")) {
            if ($line -match '^\s*State\s*:\s*(connected|disconnected)\s*$') { $result.state=$matches[1] }
            if ($line -match '^\s*SSID\s*:\s*(.+)$') { $result.ssid=$matches[1].Trim() }
            if ($line -match '^\s*BSSID\s*:\s*(.+)$') { $result.bssid=$matches[1].Trim() }
            if ($line -match '^\s*Signal\s*:\s*([0-9]+)%') { $result.signal_pct=[double]$matches[1] }
            if ($line -match '^\s*Radio type\s*:\s*(.+)$') { $result.radio_type=$matches[1].Trim() }
            if ($line -match '^\s*Channel\s*:\s*([0-9]+)') { $result.channel=[int]$matches[1] }
            if ($line -match '^\s*Band\s*:\s*(.+)$') { $result.band=$matches[1].Trim() }
            if ($line -match '^\s*Receive rate \(Mbps\)\s*:\s*([0-9.]+)') { $result.rx_rate_mbps=[double]::Parse($matches[1],[Globalization.CultureInfo]::InvariantCulture) }
            if ($line -match '^\s*Transmit rate \(Mbps\)\s*:\s*([0-9.]+)') { $result.tx_rate_mbps=[double]::Parse($matches[1],[Globalization.CultureInfo]::InvariantCulture) }
            if ($line -match '^\s*Authentication\s*:\s*(.+)$') { $result.auth=$matches[1].Trim() }
            if ($line -match '^\s*Cipher\s*:\s*(.+)$') { $result.cipher=$matches[1].Trim() }
        }
    } catch { $result.limitation=$_.Exception.Message }
    if ($result.state -ne 'connected') {
        foreach ($key in @('ssid','bssid','signal_pct','rssi_dbm','noise_dbm','snr_db','rx_rate_mbps','tx_rate_mbps','channel','band','radio_type')) { $result[$key]=$null }
    }
    return $result
}

function Get-ApplicationConnectionsAndDnsCorrelation {
    param([int]$MaxSamples = 40)

    # 1. Fetch DNS Client Cache to correlate IPs to genuine FQDNs
    $dnsMap = @{}
    try {
        $cacheEntries = Get-DnsClientCache -Type A, AAAA -ErrorAction SilentlyContinue
        foreach ($ce in $cacheEntries) {
            if ($ce.Data -and $ce.Entry) {
                $dnsMap[$ce.Data] = $ce.Entry.ToLower()
            }
        }
    } catch {}

    # 2. Fetch Active TCP Connections
    $conns = @()
    try {
        $conns = Get-NetTCPConnection -State Established, SynSent -ErrorAction SilentlyContinue |
            Where-Object {
                $_.RemoteAddress -ne "127.0.0.1" -and
                $_.RemoteAddress -ne "::1" -and
                $_.RemoteAddress -ne "0.0.0.0" -and
                $_.RemoteAddress -notmatch "^169\.254\."
            }
    } catch {}

    # 3. Resolve Process Names
    $processMap = @{}
    if ($conns) {
        $pids = ($conns | Select-Object -ExpandProperty OwningProcess -Unique)
        foreach ($p in $pids) {
            try {
                $proc = Get-Process -Id $p -ErrorAction SilentlyContinue
                if ($proc) {
                    $processMap[$p] = $proc.ProcessName
                }
            } catch {}
        }
    }

    $activeItems = @()
    $appAggregates = @{}

    if ($conns) {
        foreach ($c in ($conns | Select-Object -First $MaxSamples)) {
            $pName = if ($processMap.ContainsKey($c.OwningProcess)) { $processMap[$c.OwningProcess] } else { "PID:$($c.OwningProcess)" }
            $remoteIp = $c.RemoteAddress
            $remotePort = $c.RemotePort

            # DNS Correlation
            $resolvedFqdn = $null
            $dnsSource = "unresolved"
            if ($dnsMap.ContainsKey($remoteIp)) {
                $resolvedFqdn = $dnsMap[$remoteIp]
                $dnsSource = "client_cache"
            }

            $activeItems += @{
                process_name = $pName
                pid = $c.OwningProcess
                local_address = $c.LocalAddress
                local_port = $c.LocalPort
                remote_address = $remoteIp
                remote_port = $remotePort
                state = $c.State.ToString()
                fqdn = $resolvedFqdn
                dns_source = $dnsSource
            }

            # Aggregate application activity
            if (-not $appAggregates.ContainsKey($pName)) {
                $appAggregates[$pName] = @{
                    connection_count = 0
                    endpoints = @()
                    fqdns = @()
                }
            }
            $appAggregates[$pName].connection_count += 1
            if ($appAggregates[$pName].endpoints -notcontains $remoteIp) {
                $appAggregates[$pName].endpoints += $remoteIp
            }
            if ($resolvedFqdn -and ($appAggregates[$pName].fqdns -notcontains $resolvedFqdn)) {
                $appAggregates[$pName].fqdns += $resolvedFqdn
            }
        }
    }

    $appSummaryList = @()
    foreach ($kv in $appAggregates.GetEnumerator()) {
        $appSummaryList += @{
            application = $kv.Key
            active_connections = $kv.Value.connection_count
            unique_remote_ips = $kv.Value.endpoints.Count
            correlated_fqdns = $kv.Value.fqdns
        }
    }

    return @{
        active_count = if ($conns) { $conns.Count } else { 0 }
        sampled_count = $activeItems.Count
        dns_cache_entries_used = $dnsMap.Count
        applications = $appSummaryList
        active_connections = $activeItems
    }
}

function Get-ServiceTcpCheck {
    param([string]$hostName, [int]$port)
    $tcpClient = New-Object System.Net.Sockets.TcpClient
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    $isOk = $false
    try {
        $connect = $tcpClient.BeginConnect($hostName, $port, $null, $null)
        $wait = $connect.AsyncWaitHandle.WaitOne(400, $false)
        $sw.Stop()
        if ($wait) {
            try {
                $tcpClient.EndConnect($connect)
                $isOk = $true
            } catch { $isOk = $false }
        }
    } catch {
        $sw.Stop()
        $isOk = $false
    } finally {
        $tcpClient.Close()
    }

    $elapsedMs = [math]::Round($sw.Elapsed.TotalMilliseconds, 2)
    return @{
        service_host = $hostName
        port = $port
        connected = $isOk
        connection_duration_ms = $elapsedMs
        connect_duration_ms = if ($isOk) { $elapsedMs } else { $null }
        attempt_duration_ms = $elapsedMs
        rtt_ms = $null
        tcp_rtt_ms = if ($isOk) { $elapsedMs } else { $null }
        timeout_limit_ms = 400
        error = if (-not $isOk) { "Connection timed out or rejected after ${elapsedMs}ms" } else { $null }
    }
}

function Get-RecentLifecycleEvents {
    $eventList = @()
    try {
        $events = Get-WinEvent -FilterHashtable @{LogName='System'; Id=@(1074,6006,6008,41)} -MaxEvents 5 -ErrorAction SilentlyContinue
        foreach ($evt in $events) {
            $eventList += @{
                event_id = $evt.Id
                time_created = $evt.TimeCreated.ToString("o")
                provider = $evt.ProviderName
            }
        }
    } catch {}
    return $eventList
}

# Main Execution Dispatcher
switch ($Action) {
    "context" {
        @{ timestamp=[DateTimeOffset]::UtcNow.ToUnixTimeSeconds();
           network=Get-NetworkInterfacesAndRouting; wifi=Get-WifiDiagnostics;
           connections=Get-ApplicationConnectionsAndDnsCorrelation -MaxSamples $MaxConnectionSamples } | ConvertTo-Json -Depth 12 -Compress
    }
    "identity" {
        Get-EndpointIdentity | ConvertTo-Json -Depth 4 -Compress
    }
    "network" {
        Get-NetworkInterfacesAndRouting | ConvertTo-Json -Depth 4 -Compress
    }
    "connections" {
        Get-ApplicationConnectionsAndDnsCorrelation -MaxSamples $MaxConnectionSamples | ConvertTo-Json -Depth 4 -Compress
    }
    "gateway" {
        Get-GatewayDiagnostics | ConvertTo-Json -Compress
    }
    "dns" {
        Get-DnsDiagnostics -targetHost $CorporateDnsHost -fallbackHost $PublicDnsHost | ConvertTo-Json -Compress
    }
    "wifi" {
        Get-WifiDiagnostics | ConvertTo-Json -Compress
    }
    "service" {
        Get-ServiceTcpCheck -hostName $CorporateServiceHost -port $CorporateServicePort | ConvertTo-Json -Compress
    }
    "lifecycle" {
        Get-RecentLifecycleEvents | ConvertTo-Json -Compress
    }
    default {
        $all = @{
            timestamp = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
            identity = Get-EndpointIdentity
            network = Get-NetworkInterfacesAndRouting
            gateway = Get-GatewayDiagnostics
            dns = Get-DnsDiagnostics -targetHost $CorporateDnsHost -fallbackHost $PublicDnsHost
            wifi = Get-WifiDiagnostics
            connections = Get-ApplicationConnectionsAndDnsCorrelation -MaxSamples $MaxConnectionSamples
            service = Get-ServiceTcpCheck -hostName $CorporateServiceHost -port $CorporateServicePort
            lifecycle = Get-RecentLifecycleEvents
        }
        $all | ConvertTo-Json -Depth 5 -Compress
    }
}
