; Uninstalling also removes "Start when I sign in". Updates keep it.
!macro customUnInstall
  ${ifNot} ${isUpdated}
    DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "Luna"
  ${endIf}
!macroend
