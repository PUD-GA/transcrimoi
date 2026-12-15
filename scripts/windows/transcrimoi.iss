; Installateur du paquet unifié expérimental, sans élévation ni données utilisateur.
; Les macros sont fournies par build_windows_installer.py (Inno Setup 6.3+).

[Setup]
AppId={#InstallerAppId}
AppName={#InstallerAppName}
AppVersion={#InstallerVersion}
AppVerName={#InstallerAppName} {#InstallerVersion}
AppPublisher={#InstallerPublisher}
AppPublisherURL=https://github.com/PUD-GA/transcrimoi
AppSupportURL=https://github.com/PUD-GA/transcrimoi/issues
DefaultDirName={localappdata}\Programs\Transcrimoi Experimental
DefaultGroupName={#InstallerAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64os
ArchitecturesInstallIn64BitMode=x64os
MinVersion=10.0.17763
UninstallDisplayName={#InstallerAppName}
UninstallDisplayIcon={app}\Transcrimoi.exe
CreateUninstallRegKey=yes
SetupIconFile={#RepositoryRoot}\icones\transcrimoi.ico
LicenseFile={#RepositoryRoot}\LICENSE
OutputDir={#InstallerOutputDir}
OutputBaseFilename={#InstallerOutputName}
VersionInfoVersion={#NumericVersion}
VersionInfoDescription=Installation de {#InstallerAppName}
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
CloseApplications=no
RestartApplications=no
RestartIfNeededByRun=no

[Languages]
Name: "french"; MessagesFile: "compiler:Languages\French.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "{#BundleDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Transcrimoi"; Filename: "{app}\Transcrimoi.exe"; WorkingDir: "{app}"; AppUserModelID: "org.transcrimoi.desktop"
Name: "{userdesktop}\{#InstallerAppName}"; Filename: "{app}\Transcrimoi.exe"; WorkingDir: "{app}"; AppUserModelID: "org.transcrimoi.desktop"; Tasks: desktopicon

; Pas de [UninstallDelete] : seuls les fichiers installés sont désinstallés.
; Ne jamais supprimer récursivement AppData, les médias, exports ou checkpoints.
; Pas de lancement automatique : l'utilisateur choisit quand ouvrir l'application.
