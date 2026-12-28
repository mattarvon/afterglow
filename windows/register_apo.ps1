# TEST MACHINES ONLY. Does what Equalizer APO's own device list does, without the window. Runs as SYSTEM.
param([string]$Mode = "MFX")
$pre = "{EACD2258-FCAC-4FF4-B36D-419E924A6D79}"; $post = "{EC1CC9CE-FAED-4822-828A-82A81A6F018F}"
$fx = "{d04e05a6-594b-4fb6-a80d-01af5eed7d1d}"; $modes = "{d3993a3f-99c2-4402-b5ec-a92a0367664b}"
$default = [string[]]@("{C18E2F7E-933D-4965-B7D1-1EEF228D2AF3}")
$render = "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\MMDevices\Audio\Render"
foreach ($d in Get-ChildItem $render) {
  $g = $d.PSChildName; $k = "$render\$g\FxProperties"
  if (-not (Test-Path $k)) { New-Item $k -Force | Out-Null }
  $c = "HKLM:\SOFTWARE\EqualizerAPO\Child APOs\$g"; New-Item $c -Force | Out-Null
  foreach ($n in 1,2,5,6,7) { New-ItemProperty $c -Name "$fx,$n" -Value "!NOVALUE" -Force | Out-Null }
  foreach ($n in "PreMixChild","PostMixChild") { New-ItemProperty $c -Name $n -Value "" -Force | Out-Null }
  New-ItemProperty $c -Name AllowSilentBufferModification -Value "false" -Force | Out-Null
  New-ItemProperty $c -Name Version -Value "2" -Force | Out-Null
  foreach ($n in 1,2,5,6,7,13,14,15) { Remove-ItemProperty $k -Name "$fx,$n" -ErrorAction SilentlyContinue }
  $slot = if ($Mode -eq "EFX") { 7 } else { 6 }
  New-ItemProperty $k -Name "$fx,5" -Value $pre -Force | Out-Null
  New-ItemProperty $k -Name "$fx,$slot" -Value $post -Force | Out-Null
  foreach ($n in 5,$slot) { New-ItemProperty $k -Name "$modes,$n" -PropertyType MultiString -Value $default -Force | Out-Null }
  Remove-ItemProperty $k -Name "{1da5d803-d492-4edd-8c23-e0c0ffee7f0e},5" -ErrorAction SilentlyContinue
}
Restart-Service AudioEndpointBuilder -Force; Start-Service Audiosrv
"registered $Mode" 
