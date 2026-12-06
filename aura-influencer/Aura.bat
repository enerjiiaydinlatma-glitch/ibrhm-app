@echo off
chcp 65001 >nul
rem ============================================================================
rem  AURA - TEK DOSYA, TEK SISTEM
rem    Aura.bat                  tum sistemi calistirir (panel + Voice Mesh + pencere)
rem    Aura.bat guncelle         GitHub'dan en son kodu indirir, paneli yeniden baslatir
rem    Aura.bat uret nazca       terminalde video uretimi (EN+TR goster, onay, render, yayin)
rem    Aura.bat temizle [--sil]  eski kalintilari listeler / siler
rem    Aura.bat analiz           tum videolarin gercek verisini tek tabloda panoya kopyalar (analize yapistir)
rem    Aura.bat sessiz           pencere acmadan baslatir (Windows acilisi icin)
rem    Aura.bat pencere          sadece uygulama penceresini acar
rem ============================================================================
set "CMD=%~1"
if "%CMD%"=="" goto START
if /i "%CMD%"=="start" goto START
if /i "%CMD%"=="guncelle" goto UPDATE
if /i "%CMD%"=="uret" goto URET
if /i "%CMD%"=="temizle" goto TEMIZLE
if /i "%CMD%"=="analiz" goto ANALIZ
if /i "%CMD%"=="sessiz" goto SILENT
if /i "%CMD%"=="pencere" goto WINDOW
echo Bilinmeyen komut: %CMD%
echo Kullanim: Aura.bat [guncelle ^| uret ^<kelime^> ^| analiz ^| temizle [--sil] ^| sessiz ^| pencere]
exit /b 1

:START
title Aura Command Center
cd /d "%~dp0"
echo Aura baslatiliyor...
netstat -ano | findstr ":8795" | findstr "LISTENING" >nul
if %errorlevel%==0 goto WINDOW
echo Sunucu baslatiliyor (bu pencereyi ACIK birak; uygulama penceresi kendiliginden acilir, Voice Mesh de panel tarafindan baslatilir)...
python aura_studio.py
exit /b

:WINDOW
cd /d "%~dp0"
echo Sunucu calisiyor, uygulama penceresi aciliyor...
python -c "import aura_studio;aura_studio._open_app_window('http://127.0.0.1:8795/')"
exit /b

:SILENT
cd /d "%~dp0"
netstat -ano | findstr ":8795" | findstr "LISTENING" >nul
if %errorlevel%==0 exit /b
set AURA_NO_OPEN=1
start "" /min pythonw aura_studio.py
exit /b

:URET
cd /d "%~dp0"
python uret.py %~2 %~3 %~4
exit /b

:ANALIZ
cd /d "%~dp0"
python analiz.py --pano %~2
exit /b

:TEMIZLE
cd /d "%~dp0"
python temizle.py %~2
exit /b

:UPDATE
rem Kendini TEMP'e kopyalayip oradan calisir: boylece robocopy bu dosyanin KENDISINI de guncelleyebilir.
if not defined AURA_TMP (
  set AURA_TMP=1
  copy /Y "%~f0" "%TEMP%\aura_run.bat" >nul
  call "%TEMP%\aura_run.bat" guncelle
  exit /b
)
echo Aura guncelleme basliyor...
cd /d C:\AuraProject\aura_yeni
git fetch origin claude/dreamy-curie-t7jckk
git checkout --detach origin/claude/dreamy-curie-t7jckk
git log --oneline -1
setlocal enabledelayedexpansion
set "XFLOCAL="
set "LE=C:\AuraProject\ibrhm_app\aura-influencer\_studio\local_edits.txt"
if exist "!LE!" (
  echo Asistanla yerelde degistirilen dosyalar KORUNUYOR ^(GitHub surumu bunlari ezmez^):
  for /f "usebackq delims=" %%f in ("!LE!") do (
    echo   %%f
    set XFLOCAL=!XFLOCAL! "%%f"
  )
)
robocopy "C:\AuraProject\aura_yeni\aura-influencer" "C:\AuraProject\ibrhm_app\aura-influencer" /E /NFL /NDL /NJH /XF drafts.json day_status.json tiktok_meta.json conversation.json ai_usage.json snapshots.json token.json token_analytics.json client_secret.json access_token.txt code_pin.txt tiktok_client.json tiktok_token.json trends_cache.json pinned_comments.json video_tags.json experiments.json actions.json local_edits.txt agent_session.json agent_roles.json !XFLOCAL! /XD _backups output uploads _video_work reports
rem Arsivlenen/silinen paket dosyalari PC'de de kalksin (yalniz live_packages klasoru aynalanir; baska hicbir klasor silinmez)
robocopy "C:\AuraProject\aura_yeni\aura-influencer\_studio\live_packages" "C:\AuraProject\ibrhm_app\aura-influencer\_studio\live_packages" /MIR /NFL /NDL /NJH
echo.
echo Panel yeniden baslatiliyor...
where python >nul 2>nul
if errorlevel 1 (
  echo Python bulunamadi - paneli elle yeniden baslat.
  exit /b 1
)
python "C:\AuraProject\ibrhm_app\aura-influencer\_studio\safe_restart.py" 8795
call "C:\AuraProject\ibrhm_app\aura-influencer\Aura.bat" pencere
echo.
echo TAMAM.
exit /b
