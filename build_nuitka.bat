@echo off
setlocal
cd /d "%~dp0"

rem ===================================================
rem  SoloTalk Zhongkao build: Nuitka (standalone) + Inno
rem  Mirrors the Nuitka job in .github/workflows/build.yml
rem  NOTE: keep this file PURE ASCII and CRLF. Chinese
rem        text here crashes cmd on GBK systems.
rem ===================================================

rem ---- check Vosk model (single-line ifs only) ----
if exist "vosk-model-small-en-us-0.15\am\final.mdl" goto :have_model
echo [WARN] vosk-model-small-en-us-0.15 not found.
echo [WARN] Building WITHOUT voice auto-grading. Put the model folder here to enable it.
goto :after_model
:have_model
echo [OK] Vosk English model found, will be bundled.
set HAVE_MODEL=1
:after_model

echo.
echo ================================================
echo  [1/4] Installing build & runtime dependencies
echo ================================================
python -m pip install --upgrade pip
python -m pip install --upgrade nuitka ordered-set zstandard imageio
python -m pip install PyQt5 pyttsx3 sounddevice vosk python-mpv numpy scipy edge-tts fastembed onnxruntime
if errorlevel 1 goto :fail

rem ---- PyQt5-Qt5 ships an old MSVCP140.dll (14.26). Loading it before
rem      onnxruntime crashes with 0xC0000005. Replace it with the newer
rem      system VC++ runtime so Qt and onnxruntime share one runtime. ----
for /f "delims=" %%P in ('python -c "import PyQt5,os;print(os.path.dirname(PyQt5.__file__))"') do set "PYQT_DIR=%%P"
if not defined PYQT_DIR goto :msvc_done
for %%D in (msvcp140.dll msvcp140_1.dll msvcp140_2.dll vcruntime140.dll vcruntime140_1.dll concrt140.dll) do if exist "%SystemRoot%\System32\%%D" if exist "%PYQT_DIR%\Qt5\bin\%%D" copy /y "%SystemRoot%\System32\%%D" "%PYQT_DIR%\Qt5\bin\%%D" >nul
:msvc_done

rem ---- ensure clean entry file main.py ----
if exist "main.py" goto :have_main
for %%F in (SoloTalk*.py) do copy /y "%%F" "main.py" >nul
:have_main
if exist "main.py" goto :run_nuitka
echo [ERROR] cannot find the main python file (expect a SoloTalk*.py here).
goto :fail

:run_nuitka
echo.
echo ================================================
echo  [1.5/4] Activating portable MSVC toolchain (mirror CI msvc-dev-cmd)
echo ================================================
if exist "activate.ps1" (
  powershell -ExecutionPolicy Bypass -File "%~dp0activate.ps1"
  if errorlevel 1 goto :fail
  echo [OK] MSVC toolchain activated via activate.ps1
) else (
  echo [WARN] activate.ps1 not found. Falling back to whatever toolchain python finds.
)

echo.
echo ================================================
echo  [2/4] Nuitka standalone compile. First run is
echo        slow (compiles C). Please be patient.
echo ================================================
rem CCFLAGS is read by Nuitka and appended to cl.exe, matching CI and reducing /Zm pressure
set CCFLAGS=/Zm800
set FLAGS=--standalone --enable-plugin=pyqt5 --low-memory --msvc=latest --assume-yes-for-downloads
set FLAGS=%FLAGS% --windows-console-mode=disable --output-dir=build
if exist "icon.ico" set FLAGS=%FLAGS% --windows-icon-from-ico=icon.ico
set FLAGS=%FLAGS% --include-package=vosk
set FLAGS=%FLAGS% --include-package=mpv
set FLAGS=%FLAGS% --include-package=sounddevice
set FLAGS=%FLAGS% --include-package=edge_tts
set FLAGS=%FLAGS% --include-package-data=edge_tts
set FLAGS=%FLAGS% --include-package=scipy
set FLAGS=%FLAGS% --include-package=numpy
set FLAGS=%FLAGS% --include-package=fastembed
set FLAGS=%FLAGS% --include-package=onnxruntime
set FLAGS=%FLAGS% --output-filename=SoloTalkZhongKao.exe
if defined HAVE_MODEL set FLAGS=%FLAGS% --include-data-dir=vosk-model-small-en-us-0.15=vosk-model-small-en-us-0.15
rem ---- optional BGE model for semantic grading (feature degrades if absent) ----
set HAVE_BGE=
if exist "bge-small-en-v1.5\model_optimized.onnx" set HAVE_BGE=1
if exist "bge-small-en-v1.5\onnx\model.onnx" set HAVE_BGE=1
if defined HAVE_BGE set FLAGS=%FLAGS% --include-data-dir=bge-small-en-v1.5=bge-small-en-v1.5
if exist "material" set FLAGS=%FLAGS% --include-data-dir=material=material

python -m nuitka %FLAGS% main.py
if errorlevel 1 goto :fail

set "DIST=build\main.dist"
if exist "%DIST%" goto :output_ok
echo [ERROR] build\main.dist was not created.
goto :fail
:output_ok

rem ---- locate Inno Setup (6 or 7) ----
set "ISCC="
if exist "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" set "ISCC=C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
if exist "C:\Program Files (x86)\Inno Setup 7\ISCC.exe" set "ISCC=C:\Program Files (x86)\Inno Setup 7\ISCC.exe"
if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if exist "%LOCALAPPDATA%\Programs\Inno Setup 7\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 7\ISCC.exe"
if defined ISCC goto :have_iscc
echo [WARN] Inno Setup not found, skipping installer.
echo [WARN] Ship this folder instead: %DIST%
goto :done

:have_iscc
echo.
echo ================================================
echo  [3/4] Building installer with Inno: %ISCC%
echo  Source folder: %DIST%
echo ================================================
"%ISCC%" installer.iss
if errorlevel 1 echo [WARN] Inno compile failed (installer.iss). App folder is ready.

:done
echo.
echo DONE! App folder: %DIST%
if exist "installer\*.exe" echo Installer: installer\
pause
exit /b 0

:fail
echo.
echo [ERROR] build failed. See messages above.
pause
exit /b 1