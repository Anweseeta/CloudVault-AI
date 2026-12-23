$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (-not (Test-Path ".venv\Scripts\python.exe")) { py -m venv .venv }
$python = ".\.venv\Scripts\python.exe"
& $python -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw "Install failed." }
if (-not $env:GROQ_API_KEY) {
    $credential = Get-Credential -UserName groq -Message "Groq API key (password field)"
    if ($credential) { $env:GROQ_API_KEY = $credential.GetNetworkCredential().Password }
    Remove-Variable credential
}
& $python app.py
