; Built by build.sh. Puts the code where only an administrator can change it, then lets
; jarvis_windows.setup create the AI's own account, folder and key.
Unicode true
!include MUI2.nsh
!include x64.nsh
Name "Jarvis"
OutFile "${OUT}"
RequestExecutionLevel admin
SetCompressor /SOLID lzma
InstallDir "$PROGRAMFILES64\Jarvis"
BrandingText " "
ShowInstDetails show
!define UNINSTALL "Software\Microsoft\Windows\CurrentVersion\Uninstall\Jarvis"
!define PY '"$INSTDIR\python\python.exe" -I -X utf8'

!define MUI_ICON "${FILES}\jarvis.ico"
!define MUI_UNICON "${FILES}\jarvis.ico"
!define MUI_WELCOMEPAGE_TITLE "Install Jarvis"
!define MUI_WELCOMEPAGE_TEXT "Jarvis listens for $\"Hey Jarvis$\" and does its thinking on this PC.$\r$\n$\r$\nThis needs an internet connection once. It downloads about 200 MB now. When Jarvis starts for the first time, it also downloads speech recognition (about 500 MB), Ollama (the program that runs language models) and a language model for your graphics card (3 to 17 GB).$\r$\n$\r$\nJarvis starts with Windows and keeps the microphone on. You can switch both off from its icon near the clock."
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_TITLE "Jarvis is installed"
!define MUI_FINISHPAGE_TEXT "Next, choose a PIN. Jarvis asks for it before anything important."
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_TEXT "Start Jarvis"
!define MUI_FINISHPAGE_RUN_FUNCTION StartJarvis
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

; The installer is an administrator, and Jarvis must not be. Explorer starts it as the normal user.
Function StartJarvis
  Exec '"$WINDIR\explorer.exe" "$SMPROGRAMS\Jarvis.lnk"'
FunctionEnd

!macro STOP
  nsExec::Exec 'schtasks /End /TN "Jarvis\Brain"'
  Pop $0
  ; Sysnative: the 64-bit PowerShell. The 32-bit one can't see where 64-bit programs are running from.
  nsExec::Exec `"$WINDIR\Sysnative\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -Command "Get-Process python, pythonw -ErrorAction SilentlyContinue | Where-Object { $$_.Path -like '$INSTDIR\python\*' } | Stop-Process -Force"`
  Pop $0
  Sleep 1500
!macroend

!macro STEP TEXT COMMAND
  DetailPrint "${TEXT}"
  nsExec::ExecToLog '${COMMAND}'
  Pop $0
  ${If} $0 != 0
    MessageBox MB_ICONSTOP "This step failed: ${TEXT}$\r$\n$\r$\nThe details are in the list behind this message. Check your internet connection and run the installer again." /SD IDOK
    SetErrorLevel 1
    Abort "Not installed."
  ${EndIf}
!macroend

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "Jarvis needs 64-bit Windows." /SD IDOK
    Abort
  ${EndIf}
  SetRegView 64
  SetShellVarContext all
  StrCpy $INSTDIR "$PROGRAMFILES64\Jarvis"  ; the lock depends on this folder, so it can't be chosen
FunctionEnd

Section
  !insertmacro STOP
  RMDir /r "$INSTDIR\python"
  RMDir /r "$INSTDIR\app"
  ${If} ${FileExists} "$INSTDIR\python\python.exe"
    MessageBox MB_ICONSTOP "Jarvis is still running. Restart the PC and run this installer again." /SD IDOK
    SetErrorLevel 1
    Abort "Not installed."
  ${EndIf}
  SetOutPath "$INSTDIR"
  File /r "${FILES}\*"
  !insertmacro STEP "Preparing Python" '${PY} -m ensurepip'
  !insertmacro STEP "Adding the parts that came with the installer" '${PY} -m pip install --no-index --no-deps --no-compile --disable-pip-version-check --find-links "$INSTDIR\wheels" -r "$INSTDIR\bundled.txt"'
  !insertmacro STEP "Downloading the other parts (about 200 MB)" '${PY} -m pip install --no-deps --no-compile --require-hashes --only-binary :all: --disable-pip-version-check --no-cache-dir --progress-bar off -r "$INSTDIR\requirements.lock"'
  DetailPrint "Making it start faster"
  nsExec::Exec '${PY} -m compileall -q -j 0 "$INSTDIR\python\Lib" "$INSTDIR\app"'
  Pop $0
  !insertmacro STEP "Giving the AI its own account and locking the code" '${PY} -m jarvis_windows.setup install'
  RMDir /r "$INSTDIR\wheels"

  CreateShortcut "$SMPROGRAMS\Jarvis.lnk" "$INSTDIR\python\pythonw.exe" "-I -X utf8 -m jarvis_windows" "$INSTDIR\jarvis.ico"
  WriteUninstaller "$INSTDIR\uninstall.exe"
  WriteRegStr HKLM "${UNINSTALL}" "DisplayName" "Jarvis"
  WriteRegStr HKLM "${UNINSTALL}" "DisplayIcon" "$INSTDIR\jarvis.ico"
  WriteRegStr HKLM "${UNINSTALL}" "UninstallString" '"$INSTDIR\uninstall.exe"'
  WriteRegDWORD HKLM "${UNINSTALL}" "NoModify" 1
  WriteRegDWORD HKLM "${UNINSTALL}" "NoRepair" 1
SectionEnd

Function un.onInit
  SetRegView 64
  SetShellVarContext all
FunctionEnd

Section Uninstall
  !insertmacro STOP
  nsExec::Exec '${PY} -m jarvis_windows.setup remove'
  Pop $0
  RMDir /r "$INSTDIR\python"
  RMDir /r "$INSTDIR\app"
  Delete "$INSTDIR\requirements.lock"
  Delete "$INSTDIR\bundled.txt"
  Delete "$INSTDIR\brain-key.sha256"
  Delete "$INSTDIR\jarvis.ico"
  Delete "$INSTDIR\uninstall.exe"
  RMDir "$INSTDIR"
  Delete "$SMPROGRAMS\Jarvis.lnk"
  DeleteRegKey HKLM "${UNINSTALL}"
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "Jarvis"
  MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2 "Also delete what Jarvis remembers, your settings and your logins? The JarvisWorkspace folder stays." /SD IDNO IDNO keep
    RMDir /r "$APPDATA\Jarvis"  ; with "all users" this is ProgramData
    SetShellVarContext current
    RMDir /r "$LOCALAPPDATA\JarvisGate"
  keep:
SectionEnd
