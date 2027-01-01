"""Run Robolectric and JUnit against the lab app's Java and compiled manifest.

Run --fetch once, then --check offline. No emulator or device is contacted.
"""

import argparse
import hashlib
import os
import subprocess
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BASE = ROOT / "artifacts/mobile-shadow"
APP = ROOT / "examples/mobile"
APK = ROOT / "artifacts/OfferWatch-Mobile.apk"
MAVEN = "https://repo.maven.apache.org/maven2/"
GOOGLE = "https://dl.google.com/dl/android/maven2/"


def validate(file, expected):
    if file.resolve() != file or not file.is_file():
        raise ValueError(f"Missing local dependency {file.name}. Run --fetch first.")
    with file.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != expected:
            raise ValueError(f"Checksum mismatch for {file.name}")


def dependencies(fetch):
    for row in (HERE / "deps.sha256").read_text().splitlines():
        digest, repo, rel = row.split()
        source = {"google": GOOGLE, "central": MAVEN, "sdk": MAVEN}[repo]
        target = BASE / ("sdk" if repo == "sdk" else "deps") / Path(rel).name
        if fetch and not target.exists():
            target.parent.mkdir(exist_ok=True, parents=True)
            with tempfile.TemporaryDirectory(dir=BASE) as tmp:
                staged = Path(tmp) / target.name
                subprocess.run(
                    [
                        "curl",
                        "-qfsS",
                        "--proto",
                        "=https",
                        "--retry",
                        "2",
                        "-o",
                        staged,
                        source + rel,
                    ],
                    timeout=240,
                    check=True,
                )
                validate(staged, digest)
                staged.replace(target)
        validate(target, digest)
        yield target


def execute(tmp, packages):
    if not APK.is_file() or APK.resolve() != APK:
        raise ValueError("Expected local signed lab APK")
    classes = tmp / "classes"
    config = classes / "com/android/tools/test_config.properties"
    config.parent.mkdir(parents=True)
    config.write_text(
        f"android_resource_apk={APK}\n"
        f"android_merged_manifest={APP}/AndroidManifest.xml\n"
        "android_custom_package=org.offerwatch.lab\n",
        encoding="utf-8",
    )
    cp = [classes]
    for file in packages:
        if file.suffix == ".aar":
            with zipfile.ZipFile(file) as archive:
                target = tmp / (file.stem + ".jar")
                target.write_bytes(archive.read("classes.jar"))
                cp.append(target)
        elif file.parent.name == "deps" or file.name.startswith("android-all-15-"):
            cp.append(file)
    env = {
        "PATH": "/usr/bin:/bin",
        "HOME": str(tmp),
        "LANG": "C.UTF-8",
        "CLASSPATH": os.pathsep.join(map(str, cp)),
    }
    subprocess.run(
        [
            "javac",
            "--release",
            "17",
            "-encoding",
            "UTF-8",
            "-proc:none",
            "-d",
            classes,
            *sorted((APP / "src/org/offerwatch/lab").glob("*.java")),
            HERE / "MobileShadow.java",
        ],
        env=env,
        check=True,
        cwd=tmp,
        timeout=60,
    )
    subprocess.run(
        [
            "java",
            "--enable-native-access=ALL-UNNAMED",
            "-Xmx1450m",
            "-Djava.awt.headless=true",
            f"-Djava.io.tmpdir={tmp}",
            f"-Duser.home={tmp}",
            f"-Drobolectric.dependency.dir={BASE}/sdk",
            "-Drobolectric.usePreinstrumentedJars=false",
            "-Drobolectric.offline=true",
            "org.junit.runner.JUnitCore",
            "org.offerwatch.lab.MobileShadow",
        ],
        env=env,
        check=True,
        cwd=tmp,
        timeout=240,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--fetch", action="store_true")
    mode.add_argument("--check", action="store_true")
    opts = parser.parse_args()
    if BASE.resolve() != BASE:
        raise ValueError("Expected local lab directory")
    packages = list(dependencies(opts.fetch))
    if opts.fetch:
        print("Verified", len(packages), "test dependencies")
    else:
        with tempfile.TemporaryDirectory(prefix="ow-framework-") as tmp:
            execute(Path(tmp), packages)


if __name__ == "__main__":
    main()
