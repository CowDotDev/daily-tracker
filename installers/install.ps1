# Install daily-tracker for this user on Windows (plan §16.7):
#
#   irm https://github.com/@REPO@/releases/latest/download/install.ps1 | iex
#
# It installs `uv` if there is none, downloads this release's Python package, checks it,
# and lets it do the rest: the newest version of the channel (set $env:DT_CHANNEL='edge'
# for every build of the main branch), verified and installed side by side. No
# administrator rights, no token.
#
# Not yet run on Windows.

function Install-DailyTracker {
    $ErrorActionPreference = 'Stop'
    $repo = '@REPO@'
    $channel = if ($env:DT_CHANNEL) { $env:DT_CHANNEL } else { '@CHANNEL@' }
    if ($channel -notin 'stable', 'edge') { throw "DT_CHANNEL is stable or edge" }
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor 'Tls12'

    $from = "https://github.com/$repo/releases/download/@TAG@"
    if ($env:DT_TEST_ROOT -and $env:DT_UPDATE_BASE_URL) {
        $from = "$($env:DT_UPDATE_BASE_URL)/$repo/releases/download/@TAG@"
    }

    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        # Where uv's installer puts uv: the same choices, in the same order.
        $uvFolder = if ($env:UV_INSTALL_DIR) { $env:UV_INSTALL_DIR }
            elseif ($env:UV_UNMANAGED_INSTALL) { $env:UV_UNMANAGED_INSTALL }
            elseif ($env:XDG_BIN_HOME) { $env:XDG_BIN_HOME }
            elseif ($env:XDG_DATA_HOME) { "$env:XDG_DATA_HOME\..\bin" }
            else { "$env:USERPROFILE\.local\bin" }
        $env:Path = "$uvFolder;$env:USERPROFILE\.local\bin;$env:Path"
        if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
            Write-Host 'Installing uv (https://docs.astral.sh/uv/)'
            Invoke-RestMethod https://astral.sh/uv/install.ps1 | Invoke-Expression
        }
    }

    $work = Join-Path $env:TEMP ("daily-tracker-" + [guid]::NewGuid())
    New-Item -ItemType Directory -Path $work | Out-Null
    try {
        foreach ($file in @(@('@WHEEL@', '@WHEEL_SHA256@'), @('constraints.txt', '@CONSTRAINTS_SHA256@'))) {
            $target = Join-Path $work $file[0]
            Invoke-WebRequest -UseBasicParsing -Uri "$from/$($file[0])" -OutFile $target
            if ((Get-FileHash -Algorithm SHA256 $target).Hash.ToLower() -ne $file[1]) {
                throw "$($file[0]) does not match its checksum"
            }
        }
        $ErrorActionPreference = 'Continue'  # uv writes its progress to stderr
        & uv tool run --from (Join-Path $work '@WHEEL@') --constraints (Join-Path $work 'constraints.txt') `
            dt update bootstrap --repo $repo --channel $channel
        if ($LASTEXITCODE -ne 0) { throw 'nothing was installed' }

        $bin = Join-Path $env:LOCALAPPDATA 'Programs\daily-tracker'
        $dt = Join-Path $bin 'dt.exe'
        & $dt vault show *> $null
        if ($LASTEXITCODE -ne 0) {
            $folder = Read-Host 'Folder of your notes (Obsidian vault), or Enter to do this later'
            if ($folder) { & $dt init --vault $folder } else { Write-Host 'Later: dt init --vault <folder>' }
        }
        & $dt app start
        & $dt doctor

        $path = [Environment]::GetEnvironmentVariable('Path', 'User')
        if (($path -split ';') -notcontains $bin) {
            [Environment]::SetEnvironmentVariable('Path', (@($path, $bin) -ne '' -join ';'), 'User')
            Write-Host "Added $bin to your PATH; open a new terminal to use dt."
        }
        Write-Host 'Installed. The app also starts each time you sign in.'
    }
    finally {
        Remove-Item -Recurse -Force $work -ErrorAction SilentlyContinue
    }
}

Install-DailyTracker
