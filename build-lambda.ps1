$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$build = Join-Path $PSScriptRoot ".lambda-build"
if (Test-Path $build) { Remove-Item -Recurse -Force $build }
New-Item -ItemType Directory -Path $build | Out-Null
py -m pip install --target $build --platform manylinux2014_x86_64 --implementation cp --python-version 3.12 --only-binary=:all: "groq>=0.20" "pypdf>=7.2,<8" "python-docx>=1.1,<2"
if ($LASTEXITCODE -ne 0) { throw "Lambda dependency installation failed." }
Copy-Item cloud_handler.py,intelligence.py $build
py -c "import shutil; shutil.make_archive('infra/lambda','zip','.lambda-build')"
if ($LASTEXITCODE -ne 0) { throw "Lambda archive failed." }
