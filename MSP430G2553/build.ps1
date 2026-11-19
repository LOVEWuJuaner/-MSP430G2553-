param(
    [string]$CcsRoot = 'C:\ti\ccsv8',
    [string]$CompilerRoot = '',
    [string]$BuildDirectory = ''
)

# 使用本机已有的 TI 编译器，不连接开发板，也不修改 CCS 安装。
$ErrorActionPreference = 'Stop'
$projectRoot = $PSScriptRoot
if ([string]::IsNullOrWhiteSpace($CompilerRoot)) {
    $compilerBase = Join-Path $CcsRoot 'tools\compiler'
    $compilerFolder = Get-ChildItem -LiteralPath $compilerBase -Directory |
        Where-Object { $_.Name -like 'ti-cgt-msp430_*' } |
        Sort-Object Name -Descending | Select-Object -First 1
    if ($null -eq $compilerFolder) { throw '未找到 TI MSP430 编译器，请指定 CompilerRoot。' }
    $CompilerRoot = $compilerFolder.FullName
}
if ([string]::IsNullOrWhiteSpace($BuildDirectory)) {
    $BuildDirectory = Join-Path $projectRoot 'build'
}

$compilerExe = Join-Path $CompilerRoot 'bin\cl430.exe'
$deviceInclude = Join-Path $CcsRoot 'ccs_base\msp430\include'
$compilerInclude = Join-Path $CompilerRoot 'include'
$compilerLibrary = Join-Path $CompilerRoot 'lib'
foreach ($requiredPath in @($compilerExe, (Join-Path $deviceInclude 'msp430g2553.h'),
                            (Join-Path $deviceInclude 'lnk_msp430g2553.cmd'))) {
    if (!(Test-Path -LiteralPath $requiredPath)) { throw "缺少编译文件：$requiredPath" }
}
New-Item -ItemType Directory -Path $BuildDirectory -Force | Out-Null
$buildRoot = (Resolve-Path -LiteralPath $BuildDirectory).Path

# 每个源文件独立编译，最后统一链接，检查模块接口与符号定义。
$sourceFiles = @(Get-ChildItem -LiteralPath $projectRoot -Filter '*.c' -File | Sort-Object Name)
$objects = @()
Push-Location -LiteralPath $projectRoot
try {
    foreach ($sourceFile in $sourceFiles) {
        Write-Output "正在编译：$($sourceFile.Name)"
        $compileArguments = @(
            '--silicon_version=msp', '--abi=eabi', '--define=__MSP430G2553__',
            "--include_path=$deviceInclude", "--include_path=$compilerInclude",
            "--include_path=$projectRoot", '--display_error_number', '--diag_warning=225',
            '--opt_level=2', '--opt_for_speed=2', '--keep_asm', "--asm_directory=$buildRoot", '--compile_only', "--obj_directory=$buildRoot", $sourceFile.FullName
        )
        & $compilerExe @compileArguments
        if ($LASTEXITCODE -ne 0) { throw "编译失败：$($sourceFile.Name)" }
        $objects += Join-Path $buildRoot ($sourceFile.BaseName + '.obj')
    }

    $linkArguments = @(
        '--silicon_version=msp', '--abi=eabi', '--run_linker', '--rom_model',
        '--stack_size=96', '--heap_size=0',
        "--search_path=$compilerLibrary", "--search_path=$deviceInclude",
        "--map_file=$(Join-Path $buildRoot 'firmware.map')",
        "--output_file=$(Join-Path $buildRoot 'firmware.out')"
    ) + $objects + @('--library=lnk_msp430g2553.cmd', '--library=rts430_eabi.lib')
    & $compilerExe @linkArguments
    if ($LASTEXITCODE -ne 0) { throw '链接失败。' }
    Write-Output "构建完成：$(Join-Path $buildRoot 'firmware.out')"
}
finally {
    Pop-Location
}
