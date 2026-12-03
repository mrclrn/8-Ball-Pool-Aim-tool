# One command: scrcpy (if it is not already open) and the overlay.
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
& "$root\.venv\Scripts\python.exe" "$root\aim.py" @args
