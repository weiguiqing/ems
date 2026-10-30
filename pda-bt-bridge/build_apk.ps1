# 无 Android Studio：下载便携 JDK/SDK/Gradle，打出可安装的 APK
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Tools = Join-Path $env:USERPROFILE "ems-apk-tools"
$JdkDir = Join-Path $Tools "jdk17"
$SdkDir = Join-Path $Tools "android-sdk"
$GradleDir = Join-Path $Tools "gradle-8.2.1"
New-Item -ItemType Directory -Force -Path $Tools | Out-Null

function Download-File($Url, $Dest) {
    if (Test-Path $Dest) { return }
    Write-Host "Downloading $Url"
    curl.exe -L --fail --retry 3 -o $Dest $Url
    if ($LASTEXITCODE -ne 0) { throw "download failed: $Url" }
}

function Ensure-Jdk {
    $java = Get-ChildItem -Path $JdkDir -Filter java.exe -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($java) { return $java.Directory.FullName }
    $zip = Join-Path $Tools "jdk17.zip"
    Download-File "https://mirrors.tuna.tsinghua.edu.cn/Adoptium/17/jdk/x64/windows/OpenJDK17U-jdk_x64_windows_hotspot_17.0.20.1_1.zip" $zip
    if (Test-Path $JdkDir) { Remove-Item $JdkDir -Recurse -Force }
    Expand-Archive -Path $zip -DestinationPath $Tools -Force
    $extracted = Get-ChildItem $Tools -Directory | Where-Object { $_.Name -like "jdk-17*" } | Select-Object -First 1
    if (-not $extracted) { throw "JDK extract failed" }
    Rename-Item $extracted.FullName $JdkDir -ErrorAction SilentlyContinue
    if (-not (Test-Path $JdkDir)) { Move-Item $extracted.FullName $JdkDir }
    $java = Get-ChildItem -Path $JdkDir -Filter java.exe -Recurse | Select-Object -First 1
    if (-not $java) { throw "java.exe not found" }
    return $java.Directory.FullName
}

function Ensure-Gradle {
    $g = Join-Path $GradleDir "bin\gradle.bat"
    if (Test-Path $g) { return $GradleDir }
    $zip = Join-Path $Tools "gradle.zip"
    Download-File "https://mirrors.cloud.tencent.com/gradle/gradle-8.2.1-bin.zip" $zip
    Expand-Archive -Path $zip -DestinationPath $Tools -Force
    $g = Join-Path $GradleDir "bin\gradle.bat"
    if (-not (Test-Path $g)) { throw "gradle not found" }
    return $GradleDir
}

function Ensure-Sdk {
    $sdkmanager = Get-ChildItem -Path $SdkDir -Filter sdkmanager.bat -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $sdkmanager) {
        $zip = Join-Path $Tools "cmdline-tools.zip"
        Download-File "https://dl.google.com/android/repository/commandlinetools-win-11076708_latest.zip" $zip
        $tmp = Join-Path $Tools "cmdline-unpack"
        if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
        Expand-Archive -Path $zip -DestinationPath $tmp -Force
        $dest = Join-Path $SdkDir "cmdline-tools\latest"
        New-Item -ItemType Directory -Force -Path $dest | Out-Null
        $inner = Get-ChildItem $tmp -Directory | Select-Object -First 1
        Copy-Item -Path (Join-Path $inner.FullName "*") -Destination $dest -Recurse -Force
        $sdkmanager = Get-ChildItem -Path $SdkDir -Filter sdkmanager.bat -Recurse | Select-Object -First 1
    }
    if (-not $sdkmanager) { throw "sdkmanager not found" }
    $env:ANDROID_SDK_ROOT = $SdkDir
    $yes = "y`ny`ny`ny`ny`ny`ny`ny`ny`ny`n"
    $plat = Join-Path $SdkDir "platforms\android-34\android.jar"
    if (-not (Test-Path $plat)) {
        Write-Host "Installing Android SDK packages..."
        cmd /c "echo $yes | `"$($sdkmanager.FullName)`" --sdk_root=$SdkDir --licenses"
        & $sdkmanager.FullName --sdk_root=$SdkDir "platforms;android-34" "build-tools;34.0.0" "platform-tools"
        if ($LASTEXITCODE -ne 0) { throw "sdkmanager install failed" }
    }
    return $SdkDir
}

$javaBin = Ensure-Jdk
$env:JAVA_HOME = Split-Path $javaBin -Parent
if (-not (Test-Path (Join-Path $env:JAVA_HOME "bin\java.exe"))) {
    $env:JAVA_HOME = (Get-Item $javaBin).Directory.Parent.FullName
}
$env:Path = "$env:JAVA_HOME\bin;" + $env:Path
Write-Host "JAVA_HOME=$env:JAVA_HOME"
& java -version

Ensure-Gradle | Out-Null
$sdk = Ensure-Sdk
Set-Content -Path (Join-Path $Root "local.properties") -Value "sdk.dir=$($sdk.Replace('\','\\'))" -Encoding ASCII

Push-Location $Root
try {
    & (Join-Path $GradleDir "bin\gradle.bat") :app:assembleDebug --no-daemon
    if ($LASTEXITCODE -ne 0) { throw "gradle build failed" }
} finally {
    Pop-Location
}

$apk = Join-Path $Root "app\build\outputs\apk\debug\app-debug.apk"
$out = Join-Path $Root "EMS打印桥.apk"
if (-not (Test-Path $apk)) { throw "APK not produced" }
Copy-Item $apk $out -Force
Write-Host "OK APK = $out"
