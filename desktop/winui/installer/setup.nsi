Unicode True
RequestExecutionLevel user
Name "Focus Time WinUI 3"
OutFile "${SETUP_EXE}"
InstallDir "$LOCALAPPDATA\Programs\Focus Time WinUI 3"
InstallDirRegKey HKCU "Software\Mingll\FocusTimeWinUI" "InstallDir"
SetCompressor /SOLID lzma
Icon "${BRAND_ICON}"
UninstallIcon "${BRAND_ICON}"
ShowInstDetails show
ShowUninstDetails show

!include "MUI2.nsh"
!include "x64.nsh"
!include "WinVer.nsh"

!define APPKEY "Software\Mingll\FocusTimeWinUI"
!define UNINSTALLKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\com.mingll.focus-time.winui"
!define RUNKEY "Software\Microsoft\Windows\CurrentVersion\Run"

!insertmacro MUI_PAGE_LICENSE "${PRODUCT_LICENSE}"
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "SimpChinese"

!macro ConfirmClosed
  FindWindow $0 "" "Focus Time WinUI 3 后台"
  StrCmp $0 0 +4
  MessageBox MB_OK|MB_ICONEXCLAMATION "请先从托盘退出 Focus Time WinUI 3。" /SD IDOK
  SetErrorLevel 2
  Quit
!macroend

Function .onInit
  ${IfNot} ${RunningX64}
  ${OrIfNot} ${AtLeastBuild} 19041
    MessageBox MB_OK|MB_ICONSTOP "需要 Windows 10 2004 或更新的 x64 Windows。" /SD IDOK
    SetErrorLevel 1
    Quit
  ${EndIf}
  !insertmacro ConfirmClosed
FunctionEnd

Function un.onInit
  !insertmacro ConfirmClosed
FunctionEnd

Section "Focus Time WinUI 3"
  SetShellVarContext current
  SetOverwrite on
  !include "${COPY_MANIFEST}"
  SetOutPath "$INSTDIR"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateShortcut "$SMPROGRAMS\Focus Time WinUI 3.lnk" "$INSTDIR\FocusTime.WinUI.exe"
  CreateShortcut "$DESKTOP\Focus Time WinUI 3.lnk" "$INSTDIR\FocusTime.WinUI.exe"
  WriteRegStr HKCU "${APPKEY}" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "${UNINSTALLKEY}" "DisplayName" "Focus Time WinUI 3"
  WriteRegStr HKCU "${UNINSTALLKEY}" "DisplayVersion" "${PRODUCT_VERSION}"
  WriteRegStr HKCU "${UNINSTALLKEY}" "Publisher" "Focus Time"
  WriteRegStr HKCU "${UNINSTALLKEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINSTALLKEY}" "DisplayIcon" "$INSTDIR\FocusTime.WinUI.exe"
  WriteRegStr HKCU "${UNINSTALLKEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegDWORD HKCU "${UNINSTALLKEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINSTALLKEY}" "NoRepair" 1
SectionEnd

Section "Uninstall"
  SetShellVarContext current
  Delete "$SMPROGRAMS\Focus Time WinUI 3.lnk"
  Delete "$DESKTOP\Focus Time WinUI 3.lnk"
  DeleteRegValue HKCU "${RUNKEY}" "com.mingll.focus-time.winui"
  DeleteRegKey HKCU "${UNINSTALLKEY}"
  DeleteRegKey HKCU "${APPKEY}"
  !include "${DELETE_MANIFEST}"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
SectionEnd
