Option Explicit
Dim ws, fso, here, desktop, lnk
Set ws = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
here = fso.GetParentFolderName(WScript.ScriptFullName)
desktop = ws.SpecialFolders("Desktop")
Set lnk = ws.CreateShortcut(desktop & "\InquiryCRM.lnk")
lnk.TargetPath = here & "\InquiryCRM.exe"
lnk.WorkingDirectory = here
lnk.IconLocation = here & "\logo.ico,0"
lnk.Description = "InquiryCRM - Inquiries / Customers / Todos / Knowledge"
lnk.Save
MsgBox "Desktop shortcut created: InquiryCRM.lnk" & vbCrLf & _
       "Double-click InquiryCRM.exe to start, or use the shortcut.", 64, "InquiryCRM"
