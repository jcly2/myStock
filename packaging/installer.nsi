Unicode true
!include "MUI2.nsh"
!include "x64.nsh"
!define KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\myStock"

Name "myStock"
OutFile "${OUT}"
InstallDir "$LOCALAPPDATA\Programs\myStock"
InstallDirRegKey HKCU "Software\myStock" "InstallDir"
RequestExecutionLevel user
SetCompressor /SOLID lzma

!define MUI_ICON "myStock.ico"
!define MUI_UNICON "myStock.ico"
!define MUI_FINISHPAGE_RUN "$INSTDIR\myStock.exe"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "Korean"

VIProductVersion "0.4.0.0"
VIAddVersionKey /LANG=1042 "ProductName" "myStock"
VIAddVersionKey /LANG=1042 "FileDescription" "myStock 설치 프로그램"
VIAddVersionKey /LANG=1042 "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=1042 "LegalCopyright" ""

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "64비트 Windows에서만 설치할 수 있습니다." /SD IDOK
    Abort
  ${EndIf}
FunctionEnd

Section
  SetOutPath "$INSTDIR"
  ; 업데이트 설치: 켜져 있으면 끄고 이전 파일을 지운다
  IfFileExists "$INSTDIR\myStock.exe" 0 +2
    ExecWait '"$INSTDIR\myStock.exe" --quit'
  RMDir /r "$INSTDIR\app"
  RMDir /r "$INSTDIR\python"
  File /r "${STAGE}/*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateShortcut "$SMPROGRAMS\myStock.lnk" "$INSTDIR\myStock.exe"
  CreateShortcut "$DESKTOP\myStock.lnk" "$INSTDIR\myStock.exe"
  WriteRegStr HKCU "Software\myStock" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "${KEY}" "DisplayName" "myStock"
  WriteRegStr HKCU "${KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${KEY}" "DisplayIcon" "$INSTDIR\myStock.exe"
  WriteRegStr HKCU "${KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "${KEY}" "QuietUninstallString" '"$INSTDIR\Uninstall.exe" /S'
  WriteRegDWORD HKCU "${KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${KEY}" "NoRepair" 1
  SectionGetSize 0 $0
  WriteRegDWORD HKCU "${KEY}" "EstimatedSize" $0
SectionEnd

Section "Uninstall"
  ExecWait '"$INSTDIR\myStock.exe" --quit'
  RMDir /r "$INSTDIR\app"
  RMDir /r "$INSTDIR\python"
  Delete "$INSTDIR\myStock.exe"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir /r "$INSTDIR\__pycache__"
  RMDir "$INSTDIR"
  Delete "$SMPROGRAMS\myStock.lnk"
  Delete "$DESKTOP\myStock.lnk"
  DeleteRegKey HKCU "${KEY}"
  DeleteRegKey HKCU "Software\myStock"
  MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2 "내려받은 주가 데이터도 지울까요?" /SD IDNO IDNO keep
    Delete "$LOCALAPPDATA\myStock\mystock*.duckdb*"
    Delete "$LOCALAPPDATA\myStock\mystock.copying"
    Delete "$LOCALAPPDATA\myStock\mystock.log"
    Delete "$LOCALAPPDATA\myStock\window.log"
    Delete "$LOCALAPPDATA\myStock\running.txt"
    Delete "$LOCALAPPDATA\myStock\updating"
    Delete "$LOCALAPPDATA\myStock\dart_*"
    Delete "$LOCALAPPDATA\myStock\settings.json"
    RMDir /r "$LOCALAPPDATA\myStock\webview"
    RMDir "$LOCALAPPDATA\myStock"
  keep:
SectionEnd
