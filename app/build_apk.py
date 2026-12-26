"""Build a signed Android APK locally with aapt2 + javac + d8 + apksigner (no Gradle)."""
import os
import shutil
import subprocess
import zipfile
from pathlib import Path

APP = Path(os.getenv('XYAI_APP_DIR', Path(__file__).resolve().parent))
SDK = Path(os.getenv('ANDROID_SDK', APP / 'android-sdk'))
BT = SDK / 'build-tools' / '34.0.0'
SRC = APP / 'android'
OUT = APP / 'out'
OUT.mkdir(parents=True, exist_ok=True)


def sh(cmd, **kw):
    print('>', ' '.join(str(c) for c in cmd), flush=True)
    r = subprocess.run([str(c) for c in cmd], stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, **kw)
    if r.returncode:
        print(r.stdout.decode('utf-8', 'ignore')[-1500:])
        print(r.stderr.decode('utf-8', 'ignore')[-1500:])
        raise RuntimeError(f'failed: {cmd[0]}')
    return r


def main():
    android_jar = SDK / 'platforms' / 'android-35' / 'android.jar'
    res_zip = OUT / 'res.flata'
    gen = OUT / 'gen'
    classes = OUT / 'classes'
    dex = OUT / 'dex'
    for d in (gen, classes, dex):
        d.mkdir(parents=True, exist_ok=True)
    for d in (classes, dex):
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True, exist_ok=True)

    sh([BT / 'aapt2.exe', 'compile', '--dir', SRC / 'res', '-o', res_zip])
    base_apk = OUT / 'base.apk'
    sh([BT / 'aapt2.exe', 'link', '-o', base_apk, '-I', android_jar,
        '--manifest', SRC / 'AndroidManifest.xml', '-R', res_zip,
        '--java', gen, '--auto-add-overlay', '--min-sdk-version', '24',
        '--target-sdk-version', '30'])

    rjava = gen / 'com' / 'animefactory' / 'R.java'
    sh(['javac', '--release', '8', '-g:none', '-Xlint:-options', '-cp', android_jar, '-d', classes,
        rjava, SRC / 'src' / 'com' / 'animefactory' / 'MainActivity.java',
        SRC / 'src' / 'com' / 'animefactory' / 'LocalFileProvider.java'])
    class_files = [p for p in classes.rglob('*.class')]
    sh([BT / 'd8.bat', '--output', dex, '--lib', android_jar, '--min-api', '24'] + class_files)

    raw_apk = OUT / 'raw.apk'
    with zipfile.ZipFile(base_apk, 'r') as zin, zipfile.ZipFile(raw_apk, 'w') as zout:
        for item in zin.infolist():
            # Android 11+ requires resources.arsc uncompressed and 4-byte aligned
            compress = zipfile.ZIP_STORED if item.filename == 'resources.arsc' else zipfile.ZIP_DEFLATED
            zi = zipfile.ZipInfo(item.filename, date_time=item.date_time)
            zi.compress_type = compress
            zi.external_attr = item.external_attr
            zout.writestr(zi, zin.read(item.filename))
        zout.write(dex / 'classes.dex', 'classes.dex', compress_type=zipfile.ZIP_DEFLATED)
        for asset in sorted((SRC / 'assets').rglob('*')):
            if asset.is_file():
                zout.write(asset, 'assets/' + asset.relative_to(SRC / 'assets').as_posix(),
                           compress_type=zipfile.ZIP_DEFLATED)

    aligned = OUT / 'aligned.apk'
    sh([BT / 'zipalign.exe', '-p', '-f', '4', raw_apk, aligned])
    sh([BT / 'zipalign.exe', '-c', '-p', '4', aligned])

    java_home = os.getenv('JAVA_HOME', '')
    keytool = str(Path(java_home) / 'bin' / 'keytool.exe') if java_home else (shutil.which('keytool') or 'keytool')
    ks = OUT / 'release.keystore'
    if not ks.exists():
        sh([keytool, '-genkeypair', '-v', '-keystore', ks, '-alias', 'animefactory',
            '-keyalg', 'RSA', '-keysize', '2048', '-validity', '10000',
            '-storepass', 'animefactory', '-keypass', 'animefactory',
            '-dname', 'CN=AnimeFactory, OU=Dev, O=Local, L=CN, S=CN, C=CN'])

    signed = OUT / 'XingYaoAIStudio.apk'
    sh([BT / 'apksigner.bat', 'sign',
        '--v1-signing-enabled', 'true', '--v2-signing-enabled', 'true',
        '--v3-signing-enabled', 'true',
        '--ks', ks, '--ks-key-alias', 'animefactory',
        '--ks-pass', 'pass:animefactory', '--key-pass', 'pass:animefactory',
        '--out', signed, aligned])
    sh([BT / 'apksigner.bat', 'verify', '--verbose', signed])
    final = APP / '星瑤AI工坊.apk'
    shutil.copy2(signed, final)
    legacy = APP / 'AnimeFactory_local.apk'
    if legacy.exists():
        legacy.unlink()
    print('APK READY:', final, final.stat().st_size)


if __name__ == '__main__':
    main()
