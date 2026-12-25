# Переход в рабочую папку: проект = папка на уровень выше этого файла (app\daily_update.ps1).
# Раньше путь был зашит (C:\Users\sergu\Desktop\проект) — скрипт не работал из другой папки.
param([switch]$SkipRepricer)
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location -Path $ProjectRoot

# === CHARSET: UTF-8 для Python и консоли (PS 5.1 не наследует [Console]::OutputEncoding) ===
chcp 65001 | Out-Null
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$OutputEncoding = [Console]::OutputEncoding
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUTF8 = "1"

# === LOCK FILE: защита от параллельного запуска (PID + время старта процесса) ===
function Test-LockOwnerAlive {
    param([string]$Path)
    $line = Get-Content -LiteralPath $Path -ErrorAction SilentlyContinue | Select-Object -First 1
    if ("$line".Trim() -notmatch '^\d+$') { return $false }
    $proc = Get-Process -Id ([int]"$line".Trim()) -ErrorAction SilentlyContinue
    if (-not $proc) { return $false }
    $lockTime = (Get-Item -LiteralPath $Path).LastWriteTime
    if (((Get-Date) - $lockTime) -gt [TimeSpan]::FromHours(12)) { return $false }
    try { if ($proc.StartTime -gt $lockTime) { return $false } } catch { }
    if ($proc.ProcessName -notmatch '^(powershell|pwsh)$') { return $false }
    return $true
}
$lockPath = Join-Path $ProjectRoot "app\daily_update.lock"
if (Test-Path -LiteralPath $lockPath) {
    if (Test-LockOwnerAlive $lockPath) {
        Write-Host "daily_update.ps1 уже выполняется (lock: $lockPath). Выход." -ForegroundColor Yellow
        exit 1
    } else {
        Write-Host "Устаревший lock. Удаляю." -ForegroundColor Yellow
        Remove-Item -LiteralPath $lockPath -Force -ErrorAction SilentlyContinue
    }
}
$PID | Set-Content -LiteralPath $lockPath -Encoding UTF8

# === HELPERS ===
function Assert-Vpn {
    param([int]$WaitSeconds = 30)
    $hosts = @(
        @{ Host = "oauth2.googleapis.com"; Port = 443 },
        @{ Host = "api-seller.ozon.ru";   Port = 443 },
        @{ Host = "sheets.googleapis.com"; Port = 443 }
    )
    foreach ($h in $hosts) {
        $ok = Test-NetConnection -ComputerName $h.Host -Port $h.Port -InformationLevel Quiet -WarningAction SilentlyContinue
        if (-not $ok) {
            ipconfig /flushdns | Out-Null
            Write-Host "  [VPN] $($h.Host):$($h.Port) недоступен — flushdns + пауза $WaitSeconds сек..." -ForegroundColor Yellow
            Start-Sleep -Seconds $WaitSeconds
            $ok = Test-NetConnection -ComputerName $h.Host -Port $h.Port -InformationLevel Quiet -WarningAction SilentlyContinue
            if (-not $ok) { throw "VPN недоступен: $($h.Host):$($h.Port)" }
            Write-Host "  [VPN] восстановился, продолжаем." -ForegroundColor Green
        }
    }
}
# === УЧЁТ ШАГОВ: итог выводится в конце, даже если скрипт прервался ===
$script:StepResults = [System.Collections.Generic.List[object]]::new()
function Add-StepResult {
    param([string]$Name, [string]$Status, [string]$Note = "")
    [void]$script:StepResults.Add([pscustomobject]@{ Name = $Name; Status = $Status; Note = $Note })
}
function Invoke-PyRetry {
    param([string]$Module, [string[]]$PyArgs = @(), [int]$MaxAttempts = 3, [int]$DelaySeconds = 65)
    for ($i = 1; $i -le $MaxAttempts; $i++) {
        & py -m $Module @PyArgs 2>&1 | ForEach-Object { Write-Host $_ }
        $code = $LASTEXITCODE
        Write-Host "  [exit=$code] py -m $Module" -ForegroundColor DarkGray
        if ($code -eq 0) { Add-StepResult "py -m $Module" "OK" "попытка $i"; return $true }
        if ($i -lt $MaxAttempts) {
            ipconfig /flushdns | Out-Null
            Write-Host "  [retry $i/$MaxAttempts] $Module — exit=$code, flushdns + пауза $DelaySeconds сек..." -ForegroundColor Yellow
            Start-Sleep -Seconds $DelaySeconds
            Assert-Vpn
        }
    }
    Write-Host "  [FAIL] $Module после $MaxAttempts попыток" -ForegroundColor Red
    Add-StepResult "py -m $Module" "FAIL" "код $code, попыток: $MaxAttempts"
    return $false
}

function Invoke-CmdRetry {
    param([string]$Command, [string[]]$CmdArgs = @(), [int]$MaxAttempts = 3, [int]$DelaySeconds = 65)
    $stepName = "$Command $($CmdArgs -join ' ')"
    for ($i = 1; $i -le $MaxAttempts; $i++) {
        $lines = [System.Collections.Generic.List[string]]::new()
        & $Command @CmdArgs 2>&1 | ForEach-Object { Write-Host $_; [void]$lines.Add("$_") }
        $code = $LASTEXITCODE
        Write-Host "  [exit=$code] $stepName" -ForegroundColor DarkGray
        if ($code -eq 0) { Add-StepResult $stepName "OK" "попытка $i"; return $true }
        if ($lines | Where-Object { $_ -match 'Monthly report is empty' }) {
            Write-Host "  Месячный отчёт Ozon ещё не опубликован — повторы не нужны." -ForegroundColor Yellow
            Add-StepResult $stepName "WAIT" "месячный отчёт Ozon ещё не опубликован"
            return $false
        }
        if ($i -lt $MaxAttempts) {
            ipconfig /flushdns | Out-Null
            Write-Host "  [retry $i/$MaxAttempts] $Command — exit=$code, flushdns + пауза $DelaySeconds сек..." -ForegroundColor Yellow
            Start-Sleep -Seconds $DelaySeconds
            Assert-Vpn
        }
    }
    Write-Host "  [FAIL] $stepName после $MaxAttempts попыток" -ForegroundColor Red
    Add-StepResult $stepName "FAIL" "код $code, попыток: $MaxAttempts"
    return $false
}

try {
Write-Host "=== СТАРТ ОБНОВЛЕНИЯ: $(Get-Date) ===" -ForegroundColor Cyan
# === 0. СНИМОК БД ПЕРЕД ЗАПИСЯМИ (нет снимка - нет записей в БД) ===
Write-Host "[0/14] Снимок БД перед записями..." -ForegroundColor Yellow
if (-not (Invoke-PyRetry "unitka.backup_db" -PyArgs @("--prerun") -MaxAttempts 1)) {
    throw "Снимок БД перед записями не создан - запуск остановлен."
}

# === ПРОВЕРКА VPN ===
Write-Host "Проверка VPN..." -ForegroundColor Cyan
$vpnDeadline = (Get-Date).AddMinutes(10)
$pingResult = Test-NetConnection -ComputerName oauth2.googleapis.com -Port 443 -WarningAction SilentlyContinue
while (-not $pingResult.TcpTestSucceeded -and (Get-Date) -lt $vpnDeadline) {
    Write-Host "  VPN пока недоступен, жду 30 сек (до 10 минут)..." -ForegroundColor Yellow
    Start-Sleep -Seconds 30
    $pingResult = Test-NetConnection -ComputerName oauth2.googleapis.com -Port 443 -WarningAction SilentlyContinue
}
if (-not $pingResult.TcpTestSucceeded) {
    Write-Host "VPN НЕ РАБОТАЕТ!" -ForegroundColor Red
    Write-Host "Включите VPN и перезапустите daily_update.ps1." -ForegroundColor Yellow
    Write-Host "Скрипт остановлен." -ForegroundColor Yellow
    Remove-Item -LiteralPath $lockPath -Force -ErrorAction SilentlyContinue
    exit 1
}
Write-Host "VPN работает, продолжаем." -ForegroundColor Green

# === 0. ЗАГРУЗКА ДАННЫХ ИЗ OZON API (до расчётов, чтобы все листы считались по свежей базе) ===
Write-Host "[0/14] Загрузка начислений, отправлений, цен и остатков из Ozon..." -ForegroundColor Yellow
$FromDate = (Get-Date).AddDays(-7).ToString("yyyy-MM-dd")
$ToDate = Get-Date -Format "yyyy-MM-dd"
[void](Invoke-PyRetry "unitka.load_realization_daily" @("--from", $FromDate, "--to", $ToDate, "--force") -MaxAttempts 1)
[void](Invoke-PyRetry "unitka.load_postings" @("--from", $FromDate, "--to", $ToDate) -MaxAttempts 1)
[void](Invoke-PyRetry "unitka.load_postings_fbo" @("--from", $FromDate, "--to", $ToDate) -MaxAttempts 1)
# Текущие цены и остатки нужны для «МИН. ЦЕНЫ» (Юнит-сводка, Юнит экономика, ПУЛЬТ).
Set-Location (Join-Path $ProjectRoot "app")
if (-not (Invoke-CmdRetry "py" @("fetch_current_prices.py") -MaxAttempts 1)) {
    Write-Host "  Цены не обновлены — мин. цены сравниваются со старой ценой." -ForegroundColor Yellow
}
if (-not (Invoke-CmdRetry "py" @("fetch_current_stocks.py") -MaxAttempts 1)) {
    Write-Host "  Остатки не обновлены." -ForegroundColor Yellow
}
Set-Location $ProjectRoot

# Сроки ограничения для акций: ночной снимок для «Сегодня» (чтение из Ozon; сбой на итог запуска не влияет).
& py -m unitka.min_price_timer --save 2>&1 | ForEach-Object { Write-Host $_ }
if ($LASTEXITCODE -ne 0) { Write-Host "  Сроки ограничения не прочитаны." -ForegroundColor Yellow }

# === 1. P&L ===
Write-Host "[1/14] P&L (старый пайплайн)..." -ForegroundColor Yellow
Set-Location (Join-Path $ProjectRoot "app")
$step1ok = $true
if (-not (Invoke-CmdRetry "py" @("sync_finance.py")))          { $step1ok = $false }
if (-not (Invoke-CmdRetry "py" @("sync_monthly.py")))          { $step1ok = $false }
if (-not (Invoke-CmdRetry "py" @("PNL\sync_pnl.py", "$((Get-Date).Year)")))  { $step1ok = $false }
if (-not (Invoke-CmdRetry "py" @("PNL\pnl_format.py")))        { $step1ok = $false }
if (-not (Invoke-CmdRetry "py" @("PNL\fix_sheet_full.py")))    { $step1ok = $false }
if (-not $step1ok) {
    Write-Host "  Шаг 1 завершился с ошибками — продолжаем." -ForegroundColor Yellow
}

# === 2. ФИНАНСОВЫЙ ПАЙПЛАЙН ===
Write-Host "[2/14] Финансовый пайплайн (unitka)..." -ForegroundColor Yellow
Set-Location $ProjectRoot
if (-not (Invoke-PyRetry "unitka.run_finance" @("--days","7"))) {
    Write-Host "  run_finance пропущен после повторов." -ForegroundColor Red
}


# === 3. КОНТЕНТ-РЕЙТИНГИ ===
Write-Host "[3/14] Загрузка контент-рейтингов..." -ForegroundColor Yellow
[void](Invoke-PyRetry "unitka.load_ratings" -MaxAttempts 1)

# === 4. СЕЗОННОСТЬ ===
Write-Host "[4/14] Анализ сезонности..." -ForegroundColor Yellow
[void](Invoke-PyRetry "unitka.calc_seasonality")

# === 5. ПРОГНОЗ ===
Write-Host "[5/14] Прогноз продаж..." -ForegroundColor Yellow
[void](Invoke-PyRetry "unitka.calc_forecast")

# === 6. РЕКОМЕНДАЦИИ ПО ЗАКУПКАМ ===
Write-Host "[6/14] Рекомендации по закупкам..." -ForegroundColor Yellow
[void](Invoke-PyRetry "unitka.calc_recommendations")

# === 7. АНАЛИТИКА + ПУЛЬТ ===
Write-Host "[7/14] Аналитический пайплайн (воронка, ПУЛЬТ)..." -ForegroundColor Yellow
if (-not (Invoke-PyRetry "unitka.run_analytics")) {
    Write-Host "  unitka.run_analytics пропущен после повторов." -ForegroundColor Red
}

# === 8. ЖУРНАЛ ИЗМЕНЕНИЙ ===
Write-Host "[8/14] Журнал изменений..." -ForegroundColor Yellow
if (-not (Invoke-PyRetry "unitka.calc_change_log")) {
    Write-Host "  unitka.calc_change_log пропущен после повторов." -ForegroundColor Red
}

# === 9. ЗАГРУЗКА ВОЗВРАТОВ ===
Write-Host "[9/14] Загрузка возвратов..." -ForegroundColor Yellow
[void](Invoke-PyRetry "unitka.load_returns" -MaxAttempts 1)

# === 10. АНАЛИЗ ВОЗВРАТОВ ===
Write-Host "[10/14] Анализ возвратов..." -ForegroundColor Yellow
if (-not (Invoke-PyRetry "unitka.calc_returns")) {
    Write-Host "  unitka.calc_returns пропущен после повторов." -ForegroundColor Red
}

# === 11. ПЛАН/ФАКТ И KPI (до стратегий: стратегии читают лист KPI) ===
Write-Host "[11/14] План/Факт и KPI..." -ForegroundColor Yellow
if (-not (Invoke-PyRetry "unitka.calc_plan_fact")) {
    Write-Host "  unitka.calc_plan_fact пропущен после повторов." -ForegroundColor Red
}

# === 12. СТРАТЕГИИ ===
Write-Host "[12/14] Стратегии..." -ForegroundColor Yellow
if (-not (Invoke-PyRetry "unitka.calc_strategy")) {
    Write-Host "  unitka.calc_strategy пропущен после повторов." -ForegroundColor Red
}

# === 13. БЭКАП БД ===
Write-Host "[13/14] Бэкап БД..." -ForegroundColor Yellow
[void](Invoke-PyRetry "unitka.backup_db" -MaxAttempts 1)

# === 14. ФИНАЛЬНЫЙ ПУЛЬТ ===

# === ГЕНЕРАЦИЯ УМНОГО ПЛАНА ДЕЙСТВИЙ ===
Write-Host "[New] Генерация умного плана действий..." -ForegroundColor Yellow
if (-not (Invoke-PyRetry "unitka.calc_abc_xyz" @("--publish"))) {
    Write-Host "  unitka.calc_abc_xyz пропущен после повторов." -ForegroundColor Red
}
[void](Invoke-PyRetry "unitka.calc_action_plan")
Write-Host "[14/14] Финальное обновление ПУЛЬТА..." -ForegroundColor Yellow
if (-not (Invoke-PyRetry "unitka.calc_pulse")) {
    Write-Host "  unitka.calc_pulse пропущен после повторов." -ForegroundColor Red
}


# Акции Ozon: ночной снимок для «Сегодня» (чтение из Ozon; сбой на итог запуска не влияет).
& py -m unitka.actions_watch 2>&1 | ForEach-Object { Write-Host $_ }
if ($LASTEXITCODE -ne 0) { Write-Host "  Акции не прочитаны." -ForegroundColor Yellow }

# === АВТОМАТИЧЕСКИЙ РЕПРАЙСИНГ (ПЛАВНЫЙ ШАГ) ===
if ($SkipRepricer) {
    Write-Host "[New] Репрайсинг пропущен (-SkipRepricer)." -ForegroundColor Yellow
} else {
    Write-Host "[New] Запуск динамического репрайсинга..." -ForegroundColor Yellow
    [void](Invoke-CmdRetry "python" @("-m", "unitka.update_min_prices") -MaxAttempts 1)
    [void](Invoke-CmdRetry "python" @("-m", "unitka.auto_repricer", "--limit", "15") -MaxAttempts 1)
}
Write-Host "=== ГОТОВО: $(Get-Date) ===" -ForegroundColor Green
} finally {
    Write-Host ""
    Write-Host "=== ИТОГ ПО ШАГАМ ===" -ForegroundColor Cyan
    foreach ($r in $script:StepResults) {
        $color = switch ($r.Status) { "OK" { "Green" } "WAIT" { "Yellow" } default { "Red" } }
        Write-Host ("  [{0}] {1} - {2}" -f $r.Status, $r.Name, $r.Note) -ForegroundColor $color
    }
    $script:FailedCount = @($script:StepResults | Where-Object { $_.Status -eq "FAIL" }).Count
    Write-Host ("Шагов: {0}, с ошибкой: {1}" -f $script:StepResults.Count, $script:FailedCount) -ForegroundColor Cyan
    Remove-Item -LiteralPath $lockPath -Force -ErrorAction SilentlyContinue
}
if ($script:FailedCount -eq 0) {
    $okDir = Join-Path $ProjectRoot "_logs"
    New-Item -ItemType Directory -Force -Path $okDir | Out-Null
    (Get-Date).ToString("s") | Set-Content -LiteralPath (Join-Path $okDir "last_update_ok.txt") -Encoding UTF8
}
# === ЧЕК-ЛИСТ: обновить блок свежести (после last_update_ok.txt; сбой не влияет на код выхода) ===
Set-Location $ProjectRoot
try {
    Write-Host "[New] Обновление блока свежести в ЧЕК-ЛИСТЕ..." -ForegroundColor Yellow
    [void](Invoke-CmdRetry "py" @("-m", "unitka.build_checklist", "--refresh") -MaxAttempts 2 -DelaySeconds 30)
} catch {
    Write-Host "  ЧЕК-ЛИСТ не обновлён: $_" -ForegroundColor Yellow
}
if ($script:FailedCount -gt 0) { exit 3 } else { exit 0 }
