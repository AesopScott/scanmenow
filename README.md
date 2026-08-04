# ScanMeNow

ScanMeNow is a desktop data governance app for discovering sensitive data in
local files and folders.

## Detection coverage

ScanMeNow combines Presidio's built-in PII recognizers, custom HIPAA Safe Harbor
recognizers, and a deterministic ScanMeNow PII supplement for desktop scans.

The supplement currently covers common identifiers that need reliable detection
without statistical NLP startup:

- U.S. Social Security numbers: `US_SSN`
- Date of birth labels: `DATE_OF_BIRTH`
- U.S. street-address shapes: `STREET_ADDRESS`
- Explicit ZIP/postal codes: `US_ZIP_CODE`
- Explicit bank routing numbers: `US_BANK_ROUTING_NUMBER`

Presidio still supplies standard recognizers such as email address, phone
number, credit card, IP address, MAC address, URL, passport, ITIN, and bank
number. ScanMeNow's HIPAA supplement adds medical record, health plan
beneficiary, account, license, vehicle, device, and biometric identifiers.

## Desktop app

Run the desktop app from source:

```powershell
uv run scanmenow-desktop
```

Build the Windows executable and portable ZIP:

```powershell
.\scripts\build-windows-installer.ps1
```

The build creates the installed-app targets used by the MSI:

- `dist\ScanMeNow-<version>\ScanMeNow-<version>.exe` — desktop scanner app
- `dist\ScanMeNowServer-<version>\ScanMeNowServer-<version>.exe` — browser UI server host
- `dist\ScanMeNowAgent-<version>\ScanMeNowAgent-<version>.exe` — endpoint agent app
- `dist\portable\ScanMeNowPortable-<version>.zip` — portable archive containing all app targets

The Inno Setup installer path can trigger antivirus false positives on unsigned
Python desktop apps. Build it only when explicitly needed:

```powershell
.\scripts\build-windows-installer.ps1 -BuildInstaller
```

That optional installer build creates:

- `dist\installer\ScanMeNowSetup-<version>.exe` — Windows installer

Build an MSI package with WiX Toolset:

```powershell
.\scripts\build-windows-msi.ps1
```

That build creates:

- `dist\msi\ScanMeNow-<version>.msi` — Windows Installer package with Start Menu entries for ScanMeNow, ScanMeNow Server, and ScanMeNow Agent

If WiX is missing, install it with:

```powershell
winget install --id WiXToolset.WiXCLI -e
```

The installer build requires Inno Setup on `PATH`. Install it with:

```powershell
winget install --id JRSoftware.InnoSetup -e
```

## Linux install

Linux uses the browser workbench server and endpoint agent as `systemd` services.
Run the installer from the repository root on the target Linux machine:

```bash
sudo bash ./scripts/install-linux.sh
```

That installs ScanMeNow into `/opt/scanmenow`, writes service configuration under
`/etc/scanmenow`, stores server state under `/var/lib/scanmenow`, and installs:

- `scanmenow-server.service` — hosts the browser workbench at `http://127.0.0.1:8765`
- `scanmenow-agent.service` — polls the server and runs endpoint scans
- a desktop launcher that opens the browser workbench

Start the server:

```bash
sudo systemctl start scanmenow-server
```

Start the endpoint agent after editing `/etc/scanmenow/agent.env`:

```bash
sudo systemctl enable --now scanmenow-agent
```

Optional document/OCR support still requires system packages on Linux:
Tesseract OCR, Poppler, and LibreOffice.
