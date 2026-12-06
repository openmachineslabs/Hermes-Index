$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$entry = Join-Path $scriptDir "..\scripts\ohb.py"

if (Get-Command py -ErrorAction SilentlyContinue) {
    & py -3 $entry @args
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    & python $entry @args
} else {
    Write-Error "Python 3.9+ is required"
    exit 127
}

exit $LASTEXITCODE
