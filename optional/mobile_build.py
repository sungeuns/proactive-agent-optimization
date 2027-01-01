"""Java-only lab APK, with a disposable self-signed key. No SDK or device access.

Ubuntu 26.04 x86_64 with JDK 25, dpkg-deb, libprotobuf32 and curl:
    python3 -B -m optional.mobile_build --fetch
    python3 -B -m optional.mobile_build --build
    python3 -B -m optional.mobile_build --check

--fetch caches public Ubuntu and Maven Central archives, without installing them.
Each build creates a different signing identity. Never use it for an app update.
--check rebuilds and compares the unsigned payload, then verifies the signed APK.
Java uses the Android 15 Robolectric classes. The manifest uses Ubuntu's Android
framework resources (33). The required manifest values are min 26 and target 35.
"""

import argparse
import hashlib
import secrets
import subprocess
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "examples/mobile"
OUTPUT = ROOT / "artifacts/OfferWatch-Mobile.apk"
TOOLS = ROOT / "artifacts/mobile-tools"
JAR = TOOLS / "android-all.jar"
JAVA_URL = (
    "https://repo.maven.apache.org/maven2/org/robolectric/android-all/"
    "15-robolectric-12650502/android-all-15-robolectric-12650502.jar"
)
JAVA_HASH = (
    "5f1719d3b1de6e8cf0f0928d8757349c11a3dc798fe37bc06bc291e11a75c3d3"
    "324e1206adcc23b7b7df64d6d70b190d1835a243a8891bc2b9d4be6fcb4d1553"
)
# SHA-256 digests from the Ubuntu resolute package index.
DEBS = {
    "pool/universe/7/7zip/7zip_26.00+dfsg-1_amd64.deb": "97dc6694bd7919e163a600dff8a5d7f72d892934f97cb0d7deba285abff779ce",
    "pool/universe/a/android-platform-build/zipalign_10.0.0+r36-1.1build1_amd64.deb": "d2982e2ce9d347f49e5ee3f1440b98e0ef1cfc41deef321f9d7f01638b29d02c",
    "pool/universe/a/android-platform-dalvik/dalvik-exchange_10.0.0+r36-4build1_all.deb": "3878ad0c56d4190b39b5bd69ed0f66ee046681f8dfe4ae09d49833b540593d9a",
    "pool/universe/a/android-platform-external-boringssl/android-libboringssl_14.0.0+r45-3_amd64.deb": "fc09bb1f86e4c19b942d7c598d8093dc270da3f0e228331d484d98e1739a923e",
    "pool/universe/a/android-platform-frameworks-base/aapt_14~beta1-5_amd64.deb": "34bdbfee6d56c59699efd7c63b20a664182484deb6207e15fcfab485e76d43aa",
    "pool/universe/a/android-platform-frameworks-base/android-framework-res_14~beta1-5_all.deb": "934a0dcb470f7eacfec3a3577891ccfa72ddbb67e46728c8d126cf18f2308079",
    "pool/universe/a/android-platform-frameworks-base/android-libaapt_14~beta1-5_amd64.deb": "e38513b24edcb0cc0f979ce2fad7d33fdb4b7a4fa1fdb148dd3a6bfa6320edce",
    "pool/universe/a/android-platform-frameworks-base/android-libandroidfw_14~beta1-5_amd64.deb": "6df46a444d87bff987b8dfa73170944503b7fd7b5b8159a3170e255f09658ec6",
    "pool/universe/a/android-platform-tools-apksig/apksigner_35.0.2-1_all.deb": "c37ac3780b909346d0be7b1b3d33823b14b3845f87eab2bb64a415532f9033be",
    "pool/universe/a/android-platform-tools-apksig/libapksig-java_35.0.2-1_all.deb": "1c129f13aac41c463aa2190b88d4a3f3ebca55da1b2ca509fc456af40426d093",
    "pool/universe/a/android-platform-tools/android-libbacktrace_34.0.5-12build1_amd64.deb": "588f8a1b147b27d1960e012786bd3fdd12121cc44592ae78204a28b13ec6d1df",
    "pool/universe/a/android-platform-tools/android-libbase_34.0.5-12build1_amd64.deb": "1522945a2aaf5aa372ede715cc5c84dc2071a1cb6a04fec5a2d9bc42290ecc43",
    "pool/universe/a/android-platform-tools/android-libcutils_34.0.5-12build1_amd64.deb": "14c213ccdbbf5ef9d3203b5d955b5338fee787d03c63e325a4a1f36db7ab01ae",
    "pool/universe/a/android-platform-tools/android-liblog_34.0.5-12build1_amd64.deb": "d09ae3f5ea67b82eac30388bf05de76007d22093bf2fcec28d8cd52da71181c4",
    "pool/universe/a/android-platform-tools/android-libutils_34.0.5-12build1_amd64.deb": "5e723b5578bd357036e14cd9a9d365487f531113ffef1bd421a657b07ea9aaef",
    "pool/universe/a/android-platform-tools/android-libziparchive_34.0.5-12build1_amd64.deb": "fa28085c32a698f5b3232a7e90ffe54db5eb49aaa2e18244140c178ef48095a5",
    "pool/universe/z/zopfli/libzopfli1_1.0.3-3build1_amd64.deb": "63e2599bd025b486b0c79351133e1f00758349da65a123ae2943cde8e5ef9715",
}


def verify_file(path, digest):
    if path.resolve() != path or not path.is_file():
        raise ValueError(f"Missing or nonlocal tool input {path.name}. Run --fetch.")
    with path.open("rb") as f:
        actual = hashlib.file_digest(
            f, "sha512" if len(digest) == 128 else "sha256"
        ).hexdigest()
    if actual != digest:
        raise ValueError(f"Archive checksum mismatch for {path.name}")


def dependencies():
    yield JAR, JAVA_URL, JAVA_HASH
    for rel, digest in DEBS.items():
        yield (
            TOOLS / "pkgs" / Path(rel).name,
            "https://archive.ubuntu.com/ubuntu/" + rel,
            digest,
        )


def fetch():
    (TOOLS / "pkgs").mkdir(parents=True, exist_ok=True)
    for path, url, digest in dependencies():
        if not path.exists():
            with tempfile.TemporaryDirectory(dir=TOOLS) as temp:
                tmp = Path(temp) / path.name
                subprocess.run(
                    [
                        "curl",
                        "-q",
                        "--fail",
                        "--silent",
                        "--show-error",
                        "--proto",
                        "=https",
                        "--retry",
                        "2",
                        "-o",
                        tmp,
                        url,
                    ],
                    check=True,
                    timeout=240,
                )
                verify_file(tmp, digest)
                tmp.replace(path)
        verify_file(path, digest)
    print("Verified local build dependencies")


def execute(folder, check):
    for path, _, digest in dependencies():
        verify_file(path, digest)
        if path != JAR:
            subprocess.run(
                ["dpkg-deb", "-x", path, folder / "tools"], check=True, timeout=45
            )
    usr = folder / "tools/usr"
    lib = usr / "lib"
    jars = usr / "share/java"
    env = {
        "PATH": "/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "HOME": str(folder),
        "TMPDIR": str(folder),
        "LD_LIBRARY_PATH": f"{lib}/x86_64-linux-gnu/android:{lib}/7zip:{lib}",
    }

    def run(*args):
        return subprocess.run(
            args,
            check=True,
            cwd=folder,
            env=env,
            timeout=90,
            text=True,
            stdout=subprocess.PIPE,
        ).stdout

    manifest = SRC / "AndroidManifest.xml"
    sources = sorted((SRC / "src/org/offerwatch/lab").glob("*.java"))
    if not sources or any(
        p.resolve() != p or not p.is_file() for p in [manifest, *sources]
    ):
        raise ValueError("Expected local lab sources")
    run(
        "javac",
        "--release",
        "8",
        "-Xlint:-options",
        "-encoding",
        "UTF-8",
        "-proc:none",
        "-cp",
        JAR,
        "-d",
        "classes",
        *sources,
    )
    run(
        "java",
        "-cp",
        jars / "com.android.dx.jar",
        "com.android.dx.command.Main",
        "--dex",
        "--min-sdk-version=26",
        "--output=classes.dex",
        "classes",
    )
    aapt = usr / "bin/aapt2"
    run(
        aapt,
        "link",
        "-I",
        usr / "share/android-framework-res/framework-res.apk",
        "--manifest",
        manifest,
        "-o",
        "base.apk",
    )
    with zipfile.ZipFile(folder / "base.apk", "a") as z:
        z.writestr(
            zipfile.ZipInfo("classes.dex"), (folder / "classes.dex").read_bytes()
        )
    align = usr / "bin/zipalign"
    run(align, "4", "base.apk", "unsigned.apk")
    signer = (
        "java",
        "-cp",
        f"{jars}/apksig.jar:{jars}/apksigner.jar",
        "com.android.apksigner.ApkSignerTool",
    )
    apk = OUTPUT if check else folder / "signed.apk"
    if not check:
        # Set only in child processes of this build. Both password and key are discarded.
        env["OW_EPHEMERAL"] = secrets.token_hex(20)
        run(
            "keytool",
            "-genkeypair",
            "-keystore",
            "lab.p12",
            "-storetype",
            "PKCS12",
            "-storepass:env",
            "OW_EPHEMERAL",
            "-alias",
            "lab",
            "-keyalg",
            "RSA",
            "-keysize",
            "2048",
            "-dname",
            "CN=OfferWatch Local Lab",
            "-validity",
            "90",
        )
        run(
            *signer,
            "sign",
            "--ks",
            "lab.p12",
            "--ks-pass",
            "env:OW_EPHEMERAL",
            "--v1-signing-enabled",
            "true",
            "--v2-signing-enabled",
            "true",
            "--v4-signing-enabled",
            "false",
            "--out",
            apk,
            "unsigned.apk",
        )
        del env["OW_EPHEMERAL"]
    # Ask to verify from 21 to exercise both v1 and v2, even though runtime starts at 26.
    verified = run(*signer, "verify", "--min-sdk-version", "21", "--verbose", apk)
    for scheme in ("v1", "v2"):
        if not any(
            line.startswith("Verified using " + scheme + " ")
            and line.endswith(": true")
            for line in verified.splitlines()
        ):
            raise ValueError("Missing signature scheme")
    run(align, "-c", "4", apk)
    info = run(aapt, "dump", "badging", apk).splitlines()
    if not (
        info[0].startswith("package: name='org.offerwatch.lab' ")
        and "sdkVersion:'26'" in info
        and "targetSdkVersion:'35'" in info
        and [s for s in info if s.startswith("uses-permission")]
        == ["uses-permission: name='android.permission.POST_NOTIFICATIONS'"]
    ):
        raise ValueError("Unexpected package, SDK version or permission")
    with (
        zipfile.ZipFile(apk) as signed,
        zipfile.ZipFile(folder / "unsigned.apk") as expected,
    ):
        if (
            len(signed.namelist()) != len(set(signed.namelist()))
            or set(signed.namelist())
            != set(expected.namelist())
            | {"META-INF/LAB.SF", "META-INF/LAB.RSA", "META-INF/MANIFEST.MF"}
            or any(signed.read(k) != expected.read(k) for k in expected.namelist())
        ):
            raise ValueError("Signed APK differs from the rebuilt payload")
    if not check:
        apk.replace(OUTPUT)
    print("Verified payload, v1/v2 signatures and manifest", OUTPUT)
    print(hashlib.sha256(OUTPUT.read_bytes()).hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    for op in ("fetch", "build", "check"):
        modes.add_argument("--" + op, action="store_true")
    opts = parser.parse_args()
    if TOOLS.resolve() != TOOLS or OUTPUT.resolve() != OUTPUT:
        raise SystemExit("Expected local artifact paths")
    if opts.fetch:
        fetch()
    else:
        with tempfile.TemporaryDirectory(
            dir=OUTPUT.parent, prefix="ow-mobile-"
        ) as temp:
            execute(Path(temp), opts.check)


if __name__ == "__main__":
    main()
