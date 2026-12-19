# Install alongside the legacy engine. No model weights or changes to venv.
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$revision = '323ca6982c2238f9a7dd728e769dce09e1bcb908'
$python = Join-Path $PSScriptRoot 'venv/Scripts/python.exe'
$target = Join-Path $PSScriptRoot ".engines/$revision"
if (Test-Path -LiteralPath $target) { Write-Output 'Already installed'; exit 0 }
$stage = "$target-$([guid]::NewGuid())"
& $python -m pip install --no-deps --target $stage "git+https://github.com/salute-developers/GigaAM.git@$revision" 'onnx==1.19.1' 'ml_dtypes==0.5.3'
if ($LASTEXITCODE) { throw 'Installation failed' }
& $python -c "import sys; sys.path.insert(0,sys.argv[1]); import gigaam, onnx; assert 'v4_rnnt' in gigaam._MODEL_HASHES" $stage
if ($LASTEXITCODE) { throw 'Engine check failed' }
Rename-Item -LiteralPath $stage -NewName $revision
Write-Output 'Ready. Restart the library.'
