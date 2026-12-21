$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$env:JENKINS_HOME = Join-Path $PSScriptRoot 'home'
$env:CI_PYTHON = (Get-Command python.exe).Source
$env:CI_DEMO_ROOT = $PSScriptRoot
if ((Get-FileHash mirror.war).Hash -ne '39F69DBD41D78B050183684F81E2EB581BF032ED1C529E5D8FA8884B5FD062E2') {throw 'Invalid WAR'}
if (Get-NetTCPConnection -State Listen -LocalPort 18080 -ErrorAction SilentlyContinue) {throw 'Port 18080 is already in use'}
$init = Join-Path $env:JENKINS_HOME 'init.groovy.d'
New-Item -ItemType Directory -Force -Path $init | Out-Null
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'init.groovy.d\demo.groovy') -Destination $init -Force
java '-Dfile.encoding=UTF-8' -jar mirror.war --httpListenAddress=127.0.0.1 --httpPort=18080
