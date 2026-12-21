# Gera ..\NotificaPC.apk só com as ferramentas do SDK (sem Gradle, sem baixar nada).
$ErrorActionPreference = 'Stop'
$sdk  = "$env:LOCALAPPDATA\Android\Sdk"
$bt   = "$sdk\build-tools\34.0.0"
$jar  = "$sdk\platforms\android-34\android.jar"
$env:JAVA_HOME = 'C:\Program Files\Android\Android Studio\jre'
$jdk  = "$env:JAVA_HOME\bin"
$raiz = $PSScriptRoot
$obj  = "$raiz\build"
$chave = "$raiz\assinatura.keystore"   # guarde: atualizar o app exige a mesma assinatura

function Test-Saida { if ($LASTEXITCODE) { throw "Falhou (código $LASTEXITCODE)" } }

if (Test-Path $obj) { Remove-Item $obj -Recurse -Force }
New-Item -ItemType Directory "$obj\classes", "$obj\gen", "$obj\dex" | Out-Null

& "$bt\aapt2.exe" compile --dir "$raiz\res" -o "$obj\res.zip"; Test-Saida
& "$bt\aapt2.exe" link -I $jar --manifest "$raiz\AndroidManifest.xml" --java "$obj\gen" -o "$obj\base.apk" "$obj\res.zip"; Test-Saida

$fontes = (Get-ChildItem "$raiz\src", "$obj\gen" -Recurse -Filter *.java).FullName
& "$jdk\javac.exe" -encoding UTF-8 -source 8 -target 8 -classpath $jar -d "$obj\classes" $fontes; Test-Saida

$classes = (Get-ChildItem "$obj\classes" -Recurse -Filter *.class).FullName
& "$bt\d8.bat" --release --min-api 26 --lib $jar --output "$obj\dex" $classes; Test-Saida

Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [IO.Compression.ZipFile]::Open("$obj\base.apk", 'Update')
[IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip, "$obj\dex\classes.dex", 'classes.dex') | Out-Null
$zip.Dispose()

& "$bt\zipalign.exe" -f 4 "$obj\base.apk" "$obj\alinhado.apk"; Test-Saida

if (-not (Test-Path $chave)) {
    & "$jdk\keytool.exe" -genkeypair -keystore $chave -storepass notificapc -keypass notificapc -alias app -keyalg RSA -keysize 2048 -validity 10000 -dname "CN=NotificaPC"; Test-Saida
}
$saida = Join-Path (Split-Path $raiz) 'NotificaPC.apk'
& "$bt\apksigner.bat" sign --ks $chave --ks-pass pass:notificapc --out $saida "$obj\alinhado.apk"; Test-Saida
& "$bt\apksigner.bat" verify $saida; Test-Saida
Remove-Item "$saida.idsig" -ErrorAction SilentlyContinue
"APK pronto: $saida"
