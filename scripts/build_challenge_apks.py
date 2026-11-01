"""Rebuild the unsealed source corpus; this is not a new blind test."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', required=True, help='New ASCII directory on D:')
    args = parser.parse_args()
    out = Path(args.out).resolve()
    if not str(out).isascii() or out.exists():
        parser.error('Use a new ASCII directory')
    out.mkdir(parents=True)
    logs = []
    def run(command):
        result = subprocess.run(list(map(str, command)), cwd=out, capture_output=True, text=True,
                                encoding='utf-8', errors='replace', timeout=120)
        logs.append({'argv':list(map(str, command)), 'returncode':result.returncode,
                     'stdout':result.stdout, 'stderr':result.stderr})
        (out/'build-log.json').write_text(json.dumps(logs, ensure_ascii=False, indent=2), encoding='utf-8')
        if result.returncode:
            raise RuntimeError(result.stderr or result.stdout)
    tools = out/'toolchain';tools.mkdir()
    for source, name in [(ROOT/'tools/android/build-tools/android-16/aapt2.exe', 'aapt2.exe'),
                         (ROOT/'tools/android/build-tools/android-16/lib/d8.jar', 'd8.jar'),
                         (ROOT/'tools/android/platforms/android-35/android.jar', 'android.jar')]:
        shutil.copy2(source, tools/name)
    key = out/'public-test-key.p12'
    run(['keytool','-genkeypair','-keystore',key,'-storepass','android','-keypass','android',
         '-alias','challenge','-keyalg','RSA','-validity','3650','-dname','CN=HongQian Regression Test'])
    corpus = ROOT/'fixtures/independent-20261102'
    cases=[]
    for original in sorted((corpus/'sources').iterdir()):
        work = out/original.name;shutil.copytree(original,work)
        for name in ['generated','classes','dex']:(work/name).mkdir()
        run([tools/'aapt2.exe','compile','--dir',work/'res','-o',work/'resources.zip'])
        run([tools/'aapt2.exe','link','-o',work/'unsigned.apk','--manifest',work/'AndroidManifest.xml',
             '-I',tools/'android.jar','--java',work/'generated','--min-sdk-version','21',
             '--target-sdk-version','28',work/'resources.zip'])
        run(['javac','-encoding','UTF-8','-source','8','-target','8','-classpath',tools/'android.jar',
             '-d',work/'classes',*sorted((work/'src').rglob('*.java')),*sorted((work/'generated').rglob('*.java'))])
        run(['java','-cp',tools/'d8.jar','com.android.tools.r8.D8','--lib',tools/'android.jar',
             '--min-api','21','--output',work/'dex',*sorted((work/'classes').rglob('*.class'))])
        apk = out/(original.name+'.apk');shutil.copy2(work/'unsigned.apk',apk)
        with zipfile.ZipFile(apk,'a') as archive:archive.write(work/'dex/classes.dex','classes.dex')
        run(['jarsigner','-keystore',key,'-storepass','android','-keypass','android',apk,'challenge'])
        run(['jarsigner','-verify',apk])
        cases.append({'case_name':original.name,'apk_path':str(apk),'sha256':hashlib.sha256(apk.read_bytes()).hexdigest()})
    manifest={'schema':'known-source-regression-apk-build/1','authoring_claim':'Rebuilt after original oracle unsealing; not a new blind test',
              'source_build_provenance':{'oracle_sha256':hashlib.sha256((corpus/'oracle.json').read_bytes()).hexdigest()},'cases':cases}
    (out/'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2),encoding='utf-8')
    print(json.dumps({'manifest':str(out/'manifest.json'),'cases':cases},indent=2))


if __name__=='__main__':main()
