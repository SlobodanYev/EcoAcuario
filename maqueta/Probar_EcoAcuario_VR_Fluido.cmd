@echo off
setlocal DisableDelayedExpansion
if not defined BLENDER_EXE set "BLENDER_EXE=%ProgramFiles%\Blender Foundation\Blender 5.2\blender.exe"
if not exist "%BLENDER_EXE%" (
    echo No se encontro Blender 5.2. Indique la ruta de blender.exe en BLENDER_EXE.
    pause
    exit /b 1
)
set "ECOACUARIO_URL="
set /p "ECOACUARIO_URL=IP de la Raspberry Pi o Enter para usar este computador: "
start "" "%BLENDER_EXE%" --disable-autoexec "%~dp0EcoAcuario_Realismo_VR_fluido.blend" --python "%~dp0activar_vista.py" --python "%~dp0en_vivo.py"
