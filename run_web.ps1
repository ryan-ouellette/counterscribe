<#
  Starts the Counterscribe web app on this machine only: builds its pages if they changed, then serves them.

      powershell -ExecutionPolicy Bypass -File .\run_web.ps1 -Practice -WithExamples    # a throwaway copy with made-up data
      powershell -ExecutionPolicy Bypass -File .\run_web.ps1                            # this project, read only
      powershell -ExecutionPolicy Bypass -File .\run_web.ps1 -Practice -WithExamples -People    # made-up people sign in (needs Docker)

  -People starts Keycloak on this computer and removes it at the end. It downloads nothing: docs\web_app.md has the command for the image. Its
  passwords are new each time and shown in this window only.

  Then open http://127.0.0.1:8510. Press Ctrl+C here to stop it; that also deletes a practice copy.

  The address is fixed in scripts\web_app\guard.py, so there is no option for it here. The first start installs the pinned
  browser packages (npm ci, without running any package's own scripts) and needs the internet. After that nothing does.
#>
param(
    [switch]$Practice,       # serve a practice copy instead of this project
    [switch]$WithExamples,   # with -Practice: four made-up decisions are already signed
    [switch]$People          # with -Practice: made-up people sign in, through Keycloak in Docker, and again for each signature
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$env:PYTHONUTF8 = "1"

$venvPython = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) { throw "No .venv found. Run setup.ps1 first." }

& $venvPython scripts\build_web.py
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$options = @()
if ($Practice) { $options += "--practice" }
if ($WithExamples) { $options += "--with-examples" }
if ($People) { $options += "--people" }
& $venvPython scripts\web_app\main.py @options
exit $LASTEXITCODE
