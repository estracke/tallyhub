; Instalador do Hub de Tally (Inno Setup 6). Gerado por montar-instalador.ps1.
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6F1C6E0B-1B7E-4E55-9A52-7E1D3E2C9B41}
AppName=Hub de Tally
AppVersion={#AppVersion}
DefaultDirName={autopf}\HubDeTally
DisableProgramGroupPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=instalador
OutputBaseFilename=HubDeTally-Instalar-{#AppVersion}
SetupIconFile=tally.ico
Compression=lzma2
SolidCompression=yes
UninstallDisplayIcon={app}\HubDeTally.exe
UsedUserAreasWarning=no
WizardStyle=modern

[Languages]
Name: "pt"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Files]
Source: "dist\HubDeTally\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Hub de Tally"; Filename: "{app}\HubDeTally.exe"
Name: "{autodesktop}\Hub de Tally"; Filename: "{app}\HubDeTally.exe"

; O próprio programa liga o início com o Windows; aqui só se apaga na desinstalação.
[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueName: "HubDeTally"; ValueType: none; Flags: dontcreatekey uninsdeletevalue

; Firewall: libera o hub só para aparelhos da própria rede (tallys e celular).
[Run]
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""Hub de Tally"""; Flags: runhidden
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall add rule name=""Hub de Tally"" dir=in action=allow program=""{app}\HubDeTally.exe"" enable=yes profile=any remoteip=localsubnet"; Flags: runhidden
Filename: "{app}\HubDeTally.exe"; Description: "Abrir o Hub de Tally agora"; Flags: nowait postinstall skipifsilent runasoriginaluser
; Atualização (instalação silenciosa): volta a abrir sozinho.
Filename: "{app}\HubDeTally.exe"; Flags: nowait runasoriginaluser; Check: WizardSilent

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/F /IM HubDeTally.exe"; Flags: runhidden; RunOnceId: "fechar"
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""Hub de Tally"""; Flags: runhidden; RunOnceId: "firewall"

[Code]
// Fecha o hub aberto antes de trocar os arquivos. Só chega aqui depois da permissão do Windows.
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM HubDeTally.exe', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Sleep(500);
  Result := '';
end;
