Unicode true
!include "MUI2.nsh"
Name "Nazzel"
OutFile "Nazzel-Setup.exe"
InstallDir "$LOCALAPPDATA\Programs\Nazzel"
RequestExecutionLevel user
SetCompressor /SOLID lzma
!define MUI_ICON "..\stage\app/nazzel.ico"
!define MUI_UNICON "..\stage\app/nazzel.ico"
!define UNKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\Nazzel"
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_FUNCTION Launch
!define MUI_FINISHPAGE_RUN_TEXT "Run Nazzel"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"
Function Launch
  SetOutPath "$INSTDIR\app"
  Exec '"$INSTDIR\python\pythonw.exe" "$INSTDIR\app\run.pyw"'
FunctionEnd
Section
  ; upgrading: remove the previous Nazzel files first
  IfFileExists "$INSTDIR\app\nazzel.py" 0 +3
    RMDir /r "$INSTDIR\app"
    RMDir /r "$INSTDIR\python"
  SetOutPath "$INSTDIR"
  File /r "..\stage\python"
  File /r "..\stage\app"
  SetOutPath "$INSTDIR\app"
  CreateShortcut "$DESKTOP\Nazzel.lnk" "$INSTDIR\python\pythonw.exe" '"$INSTDIR\app\run.pyw"' "$INSTDIR\app\nazzel.ico"
  CreateShortcut "$SMPROGRAMS\Nazzel.lnk" "$INSTDIR\python\pythonw.exe" '"$INSTDIR\app\run.pyw"' "$INSTDIR\app\nazzel.ico"
  WriteUninstaller "$INSTDIR\uninstall.exe"
  WriteRegStr HKCU "${UNKEY}" "DisplayName" "Nazzel"
  WriteRegStr HKCU "${UNKEY}" "DisplayIcon" "$INSTDIR\app\nazzel.ico"
  WriteRegStr HKCU "${UNKEY}" "UninstallString" '"$INSTDIR\uninstall.exe"'
SectionEnd
Section "Uninstall"
  Delete "$DESKTOP\Nazzel.lnk"
  Delete "$SMPROGRAMS\Nazzel.lnk"
  ; only the folders we created, never the whole chosen directory
  RMDir /r "$INSTDIR\python"
  RMDir /r "$INSTDIR\app"
  Delete "$INSTDIR\uninstall.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "${UNKEY}"
SectionEnd
