; Savitri VoiceStudio - script do Inno Setup (gera o Setup.exe)
; Compile com:  instalador\gerar-setup.bat
; O Setup copia o programa; depois o configurar.ps1 baixa os motores mostrando o progresso numa janela.

#define Nome "Savitri VoiceStudio"
#define Versao "1.2.0"
#define Autor "Anderson Dietrich"
#define Site "https://github.com/anderdietrich/savitri-voicestudio"

[Setup]
AppId={{6C1B3B5E-2F4A-4E0B-9C61-5A8D7B3E2F10}
AppName={#Nome}
AppVersion={#Versao}
AppVerName={#Nome} {#Versao}
AppPublisher={#Autor}
AppPublisherURL={#Site}
AppSupportURL={#Site}/issues
AppUpdatesURL={#Site}/releases
DefaultDirName={localappdata}\Programs\Savitri VoiceStudio
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=saida
OutputBaseFilename=SavitriVoiceStudio-Setup-{#Versao}
SetupIconFile=..\estudio\icone.ico
UninstallDisplayIcon={app}\estudio\icone.ico
UninstallDisplayName={#Nome}
LicenseFile=..\LICENSE
InfoBeforeFile=antes.txt
WizardStyle=modern
WizardSizePercent=110
Compression=lzma2/max
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
CloseApplications=yes

[Languages]
Name: "ptbr"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Messages]
ptbr.WelcomeLabel2=Este assistente vai instalar o [name/ver] no seu computador.%n%nÉ um estúdio de vozes em português do Brasil, com os motores Chatterbox pt-BR e Qwen3-TTS, que rodam no seu computador.%n%nDepois de copiar o programa, uma janela vai baixar os motores de voz (cerca de 10 GB).
ptbr.FinishedLabel=O programa foi copiado. Agora falta baixar os motores de voz: deixe a opção abaixo marcada e clique em Concluir. Uma janela vai mostrar o progresso.

[Files]
Source: "..\estudio\app.py";       DestDir: "{app}\estudio"; Flags: ignoreversion
Source: "..\estudio\worker.py";    DestDir: "{app}\estudio"; Flags: ignoreversion
Source: "..\estudio\abertura.py";  DestDir: "{app}\estudio"; Flags: ignoreversion
Source: "..\estudio\icone.ico";    DestDir: "{app}\estudio"; Flags: ignoreversion
Source: "..\estudio\web\*";        DestDir: "{app}\estudio\web"; Flags: ignoreversion recursesubdirs
Source: "configurar.ps1";          DestDir: "{app}\instalador"; Flags: ignoreversion
Source: "..\README.md";            DestDir: "{app}"; Flags: ignoreversion
Source: "..\LICENSE";              DestDir: "{app}"; Flags: ignoreversion

[Icons]
; O atalho principal e criado pelo configurar.ps1 quando os motores terminam de baixar.
Name: "{userprograms}\Savitri VoiceStudio - reparar instalação"; Filename: "powershell.exe"; \
  Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\instalador\configurar.ps1"""; \
  IconFilename: "{app}\estudio\icone.ico"; Comment: "Baixa de novo o que faltar dos motores de voz"

[Run]
Filename: "powershell.exe"; \
  Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\instalador\configurar.ps1"" -Auto"; \
  Description: "Baixar e instalar os motores de voz agora (obrigatório para usar)"; \
  Flags: postinstall nowait skipifsilent

[UninstallRun]
Filename: "taskkill.exe"; Parameters: "/F /T /FI ""WINDOWTITLE eq Savitri VoiceStudio"""; Flags: runhidden; RunOnceId: "FecharEstudio"

[UninstallDelete]
Type: filesandordirs; Name: "{app}\qwen3"
Type: filesandordirs; Name: "{app}\chatterbox-ptbr"
Type: filesandordirs; Name: "{app}\cache-modelos"
Type: filesandordirs; Name: "{app}\estudio\.venv"
Type: filesandordirs; Name: "{app}\estudio\__pycache__"
Type: files; Name: "{app}\instalacao.log"
Type: files; Name: "{userdesktop}\Savitri VoiceStudio.lnk"
Type: files; Name: "{userprograms}\Savitri VoiceStudio.lnk"

[Code]
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if (CurUninstallStep = usPostUninstall) and DirExists(ExpandConstant('{app}\dados')) then
  begin
    if MsgBox('Apagar também as suas vozes, os áudios gerados e o histórico?' + #13#10 + #13#10 +
              'Eles estão em: ' + ExpandConstant('{app}\dados') + #13#10 +
              'Clique em Não para guardar (por exemplo, para reinstalar depois).',
              mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
      DelTree(ExpandConstant('{app}'), True, True, True);
  end;
end;
