"""Build a standard Windows setup with private Chromium, DSH and Python runtimes."""

from __future__ import annotations

import os
import importlib.metadata
import ctypes
from ctypes import wintypes
import hashlib
import json
import shutil
import subprocess
import sys
import struct
import tempfile
import winreg
from datetime import datetime
from pathlib import Path
from installer.windows_security import file_integrity, finalize_installer
from installer.payload_policy import assert_clean_payload
from bluebean_version import VERSION


ROOT = Path(__file__).resolve().parent
SOURCE = Path(os.environ.get("BLUEBEAN_CHROMIUM_SOURCE") or ROOT / "chromium").resolve()
OUT = SOURCE / "out" / "Release-pgo"
GN = SOURCE / "buildtools" / "win" / "gn.exe"
DSH = Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "DeepSeek Harness"
if not DSH.exists():
    DSH = Path.home() / "AppData" / "Local" / "Programs" / "DeepSeek Harness"

ENTRY_MODULES = {
    "launch_env_window.pyw", "open_env_window.py", "_env_driver.py", "_nowindow.py",
    "_runtime_state.py", "_startup_services.py", "env_startup_check.py",
    "bluebean_paths.py", "bind_env_proxies.py", "fp_launcher.py", "fp_proxy.py",
    "env_seed.py", "env_cli.py", "_ensure_bridge.py", "_ensure_relays.py",
      "_dsh_web.py", "dsh_updater.py", "lan_bridge.py", "browser_backend.py", "dsh_sessions.py",
    "session_browser_scope.py", "dsh_client.py", "local_account_vault.py",
    "environment_agent.py", "environment_api.py", "environment_accounts.py", "environment_addons.py",
    "environment_import.py", "environment_status.py",
    "environment_workspace.py", "environment_proxy.py", "environment_proxy_core.py",
    "environment_library.py", "proxy_profiles.py",
    "proxy_node_library.py", "env_management.py", "fp_identity.py",
}

# Include delayed imports as well as startup imports. These support SOCKS proxy
# testing, encrypted migration, compressed session logs, and IANA time zones.
RUNTIME_DISTRIBUTIONS = (
    "websockets", "requests", "certifi", "charset-normalizer", "idna", "urllib3",
    "PySocks", "PyYAML", "cryptography", "cffi", "pycparser", "zstandard", "tzdata",
)


def copy_runtime_packages(destination: Path) -> None:
    site = destination / "Lib" / "site-packages"
    site.mkdir(parents=True, exist_ok=True)
    versions = {}
    for name in RUNTIME_DISTRIBUTIONS:
        distribution = importlib.metadata.distribution(name)
        source_site = Path(distribution.locate_file("")).resolve()
        versions[name] = distribution.version
        if not distribution.files:
            raise RuntimeError(f"Runtime package has no file manifest: {name}")
        for relative in distribution.files:
            source = Path(distribution.locate_file(relative)).resolve()
            if (not source.is_relative_to(source_site) or not source.is_file()
                    or source.suffix == ".pyc" or "__pycache__" in source.parts):
                continue
            target = site / source.relative_to(source_site)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
    (destination / "bundled-packages.json").write_text(
        json.dumps({"python": sys.version, "packages": versions}, indent=2), encoding="utf-8")


def windows_sdk() -> Path:
    if configured := os.environ.get("WINDOWSSDKDIR"):
        return Path(configured)
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                        r"SOFTWARE\Microsoft\Windows Kits\Installed Roots") as key:
        return Path(winreg.QueryValueEx(key, "KitsRoot10")[0])


def msvc_include() -> Path:
    configured = os.environ.get("VCToolsInstallDir")
    candidates = [Path(configured) / "include"] if configured else []
    visual_studio = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Microsoft Visual Studio"
    if not visual_studio.exists():
        visual_studio = Path(r"G:\Microsoft Visual Studio")
    candidates.extend(sorted(visual_studio.glob("*/*/VC/Tools/MSVC/*/include"), reverse=True))
    for candidate in candidates:
        if (candidate / "excpt.h").is_file():
            return candidate.resolve()
    raise FileNotFoundError("Install the Visual C++ MSVC headers or set VCToolsInstallDir")


def runtime_files() -> list[Path]:
    env = dict(os.environ)
    env["DEPOT_TOOLS_WIN_TOOLCHAIN"] = "0"
    env["WINDOWSSDKDIR"] = str(windows_sdk())
    result = subprocess.run([str(GN), "desc", str(OUT), "//chrome:chrome", "runtime_deps"],
                            cwd=SOURCE, env=env, check=True, capture_output=True, text=True,
                            encoding="utf-8", errors="replace")
    files = []
    for line in result.stdout.splitlines():
        relative = line.strip().removeprefix("./")
        if not relative or Path(relative).suffix.lower() in {".pdb", ".map"}:
            continue
        path = (OUT / Path(relative)).resolve()
        if not path.is_relative_to(OUT.resolve()):
            raise RuntimeError(f"Chromium runtime dependency escaped build output: {relative}")
        if not path.is_file():
            raise FileNotFoundError(f"Missing Chromium runtime dependency: {path}")
        files.append(path)
    if not any(path.name.lower() == "chrome.exe" and path.parent == OUT.resolve() for path in files):
        raise RuntimeError("GN runtime dependency list does not include chrome.exe")
    return files


def local_python_modules() -> set[str]:
    import ast

    modules = set(ENTRY_MODULES)
    pending = list(ENTRY_MODULES)
    while pending:
        file_name = pending.pop()
        source = ROOT / file_name
        tree = ast.parse(source.read_text(encoding="utf-8-sig"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports = [item.name for item in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                imports = [node.module]
            else:
                continue
            for name in imports:
                dependency = name.split(".", 1)[0] + ".py"
                if (ROOT / dependency).is_file() and dependency not in modules:
                    modules.add(dependency)
                    pending.append(dependency)
    return modules


def copy_python_runtime(destination: Path) -> None:
    source = Path(sys.base_prefix)

    def ignore(directory: str, names: list[str]) -> set[str]:
        ignored = {"include", "libs", "Scripts", "__pycache__"}
        if Path(directory).name == "Lib":
            ignored.add("site-packages")
        return ignored.intersection(names)

    shutil.copytree(source, destination, ignore=ignore)
    copy_runtime_packages(destination)
    probe = subprocess.run([str(destination / "python.exe"), "-I", "-c",
                            "import tkinter,websockets,requests,socks,yaml,zstandard; "
                            "from cryptography.hazmat.primitives.ciphers.aead import AESGCM; "
                            "from zoneinfo import ZoneInfo; ZoneInfo('America/Los_Angeles'); "
                            "print(websockets.__version__)"],
                           capture_output=True, text=True, timeout=30)
    if probe.returncode:
        raise RuntimeError("Bundled Python runtime failed its tkinter/websockets check: " + probe.stderr)


def bundle_proxy_worker(app: Path) -> None:
    go = os.environ.get("BLUEBEAN_GO") or shutil.which("go")
    if not go:
        raise FileNotFoundError("Install Go or set BLUEBEAN_GO to go.exe")
    source = ROOT / "proxy-worker"
    env = {**os.environ, "GOOS": "windows", "GOARCH": "amd64", "CGO_ENABLED": "0"}
    tools = app / "tools"
    tools.mkdir(exist_ok=True)
    subprocess.run([go, "build", "-trimpath", "-o", str(tools / "BlueBeanProxy.exe"), "."],
                   check=True, cwd=source, env=env)
    licenses = app / "licenses"
    licenses.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="bluebean-proxy-source-") as folder:
        archive = Path(folder)
        for filename in ("main.go", "go.mod", "go.sum", "README.md", "LICENSE"):
            shutil.copy2(source / filename, archive / filename)
        subprocess.run([go, "mod", "vendor"], check=True, cwd=archive, env=env)
        shutil.make_archive(str(licenses / "BlueBeanProxy-source"), "zip", archive)


def update_windows_version(executable: Path, version: str) -> None:
    """Update a copied native stub's version resources for a no-kernel rebuild."""
    executable = executable.resolve(strict=True)
    parts = tuple(int(value) for value in version.split('.'))
    if len(parts) != 3 or any(value < 0 or value > 0xFFFF for value in parts):
        raise ValueError(f"Invalid BlueBean version: {version}")

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    version_api = ctypes.WinDLL("version", use_last_error=True)
    get_size = version_api.GetFileVersionInfoSizeW
    get_size.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
    get_size.restype = wintypes.DWORD
    get_info = version_api.GetFileVersionInfoW
    get_info.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
    get_info.restype = wintypes.BOOL
    query = version_api.VerQueryValueW
    query.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR,
                      ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.UINT)]
    query.restype = wintypes.BOOL

    def read_product_version() -> str:
        ignored = wintypes.DWORD()
        size = get_size(str(executable), ctypes.byref(ignored))
        if not size:
            raise ctypes.WinError(ctypes.get_last_error())
        buffer = ctypes.create_string_buffer(size)
        if not get_info(str(executable), 0, size, buffer):
            raise ctypes.WinError(ctypes.get_last_error())
        value = ctypes.c_void_p()
        length = wintypes.UINT()
        if not query(buffer, r"\StringFileInfo\040904B0\ProductVersion",
                     ctypes.byref(value), ctypes.byref(length)):
            raise ctypes.WinError(ctypes.get_last_error())
        return ctypes.wstring_at(value.value, max(0, length.value - 1))

    if read_product_version() == version:
        return

    load_library = kernel.LoadLibraryExW
    load_library.argtypes = [wintypes.LPCWSTR, wintypes.HANDLE, wintypes.DWORD]
    load_library.restype = wintypes.HMODULE
    free_library = kernel.FreeLibrary
    free_library.argtypes = [wintypes.HMODULE]
    free_library.restype = wintypes.BOOL
    module = load_library(str(executable), None, 0x2 | 0x20)
    if not module:
        raise ctypes.WinError(ctypes.get_last_error())

    resource_type = ctypes.cast(ctypes.c_void_p(16), wintypes.LPCWSTR)
    resource_name = ctypes.cast(ctypes.c_void_p(1), wintypes.LPCWSTR)
    find = kernel.FindResourceExW
    find.argtypes = [wintypes.HMODULE, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.WORD]
    find.restype = wintypes.HRSRC
    language = next((candidate for candidate in (0x0409, 0)
                     if find(module, resource_type, resource_name, candidate)), None)
    if language is None:
        free_library(module)
        raise RuntimeError(f"Version resource not found in {executable.name}")
    resource = find(module, resource_type, resource_name, language)
    size_resource = kernel.SizeofResource
    size_resource.argtypes = [wintypes.HMODULE, wintypes.HRSRC]
    size_resource.restype = wintypes.DWORD
    resource_size = size_resource(module, resource)
    load_resource = kernel.LoadResource
    load_resource.argtypes = [wintypes.HMODULE, wintypes.HRSRC]
    load_resource.restype = wintypes.HGLOBAL
    loaded = load_resource(module, resource)
    lock_resource = kernel.LockResource
    lock_resource.argtypes = [wintypes.HGLOBAL]
    lock_resource.restype = ctypes.c_void_p
    address = lock_resource(loaded)
    if not resource_size or not address:
        free_library(module)
        raise ctypes.WinError(ctypes.get_last_error())
    content = bytearray(ctypes.string_at(address, resource_size))
    free_library(module)

    old_version = read_product_version()
    old_text = old_version.encode('utf-16le')
    new_text = version.encode('utf-16le')
    if len(old_text) != len(new_text):
        raise RuntimeError("Native version text length changed; rebuild the resource instead")
    replacements = content.count(old_text)
    if replacements < 2:
        raise RuntimeError(f"Expected file and product version strings in {executable.name}")
    content = bytearray(bytes(content).replace(old_text, new_text))
    signature = struct.pack('<I', 0xFEEF04BD)
    offset = content.find(signature)
    if offset < 0:
        raise RuntimeError(f"Fixed version information not found in {executable.name}")
    file_ms = (parts[0] << 16) | parts[1]
    file_ls = parts[2] << 16
    struct.pack_into('<IIII', content, offset + 8,
                     file_ms, file_ls, file_ms, file_ls)

    begin = kernel.BeginUpdateResourceW
    begin.argtypes = [wintypes.LPCWSTR, wintypes.BOOL]
    begin.restype = wintypes.HANDLE
    update = begin(str(executable), False)
    if not update:
        raise ctypes.WinError(ctypes.get_last_error())
    update_resource = kernel.UpdateResourceW
    update_resource.argtypes = [wintypes.HANDLE, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                wintypes.WORD, ctypes.c_void_p, wintypes.DWORD]
    update_resource.restype = wintypes.BOOL
    buffer = ctypes.create_string_buffer(bytes(content))
    if not update_resource(update, resource_type, resource_name, language,
                           buffer, len(content)):
        error = ctypes.get_last_error()
        kernel.EndUpdateResourceW(update, True)
        raise ctypes.WinError(error)
    end = kernel.EndUpdateResourceW
    end.argtypes = [wintypes.HANDLE, wintypes.BOOL]
    end.restype = wintypes.BOOL
    if not end(update, False):
        raise ctypes.WinError(ctypes.get_last_error())
    if read_product_version() != version:
        raise RuntimeError(f"Could not verify updated version resource in {executable.name}")


def copy_installed_app(source: Path, destination: Path) -> None:
    """Reuse program runtimes only. Always get scripts and plugins from this checkout."""
    source = source.resolve(strict=True)
    source_app = source / "App" if (source / "App").is_dir() else source
    for required in ("BlueBean.exe", "browser/chrome.exe", "browser/chrome.dll",
                     "dsh/DeepSeek Harness.exe", "dsh/resources/app.asar", "runtime/python.exe",
                     "tools/BlueBeanProxy.exe", "licenses/BlueBeanProxy-source.zip",
                     "licenses/Chromium-LICENSE"):
        if not (source_app / required).is_file():
            raise FileNotFoundError(f"Installed baseline is missing {required}: {source_app}")

    def native_path(path: Path) -> str:
        absolute = os.path.abspath(path)
        return "\\\\?\\" + absolute if os.name == "nt" and not absolute.startswith("\\\\?\\") else absolute

    def reject_link(path: Path) -> None:
        if path.is_symlink() or path.is_junction():
            raise RuntimeError(f"Refusing to copy a linked runtime entry: {path.name}")

    def ignore(directory: str, names: list[str]) -> set[str]:
        folder = Path(directory)
        patterns = ["__pycache__", "*.pyc", "*.pyo", "*.log", "*.dmp", "*.bak", "uninstall.ps1"]
        if folder.name.casefold() == "browser":
            patterns.extend(["gen", "obj", "*.lib", "*.pdb", "*.pch"])
        skipped = shutil.ignore_patterns(*patterns)(directory, names)
        for name in set(names) - skipped:
            reject_link(folder / name)
        return skipped

    reject_link(source_app)
    destination.mkdir(parents=True, exist_ok=True)
    if any(destination.iterdir()):
        raise FileExistsError("Use a fresh, empty App directory for each release")
    for name in ("browser", "dsh", "runtime"):
        reject_link(source_app / name)
        shutil.copytree(native_path(source_app / name), native_path(destination / name), ignore=ignore)
    for name in ("BlueBean.exe", "tools/BlueBeanProxy.exe", "licenses/BlueBeanProxy-source.zip",
                 "licenses/Chromium-LICENSE"):
        file = source_app / name
        reject_link(file.parent)
        reject_link(file)
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(file, target)


def copy_startup_assets(app: Path) -> None:
    assets = app / "assets"
    assets.mkdir(exist_ok=True)
    for name in ("startup-logo-transparent.png", "welcome.html"):
        shutil.copy2(ROOT / "assets" / name, assets / name)


def copy_updated_product_sources(app: Path) -> None:
    shutil.copy2(ROOT / "bluebean_version.py", app / "bluebean_version.py")
    for name in local_python_modules():
        shutil.copy2(ROOT / name, app / name)
    for name in ("env_check.html", "env_check.js"):
        shutil.copy2(ROOT / name, app / name)
    for name in ("lan_plugin", "lan_seats"):
        target = app / name
        if target.exists():
            shutil.rmtree(target)
        if name == "lan_plugin":
            shutil.copytree(ROOT / name, target)
        else:
            shutil.copytree(ROOT / name, target,
                             ignore=shutil.ignore_patterns("__pycache__", "node_modules"))
    shutil.copy2(ROOT / "assets" / "landou-browser-v2.ico", app / "landou-browser.ico")
    copy_startup_assets(app)
    shutil.copy2(ROOT / "LICENSE", app / "licenses" / "BlueBean-LICENSE")
    readme = ROOT / "opensource" / "README.md"
    shutil.copy2(readme if readme.is_file() else ROOT / "README.md",
                 app / "licenses" / "README.md")
    for name in ("THIRD_PARTY_NOTICES.md", "LICENSES/DEEPSEEK-HARNESS-MIT.txt",
                 "LICENSES/CHROMIUM-BSD-3-CLAUSE.txt"):
        source = ROOT / name
        if not source.is_file():
            source = ROOT / "opensource" / name
        if source.is_file():
            shutil.copy2(source, app / "licenses" / Path(name).name)
    shutil.copy2(ROOT / "installer" / "pnpm.cmd", app / "tools" / "pnpm.cmd")


def build_native_components(release: Path) -> None:
    """Build the launcher, permission helper and EXE wrapper from the same release."""
    sdk = windows_sdk()
    sdk_version = max((path.name for path in (sdk / "Lib").iterdir() if path.is_dir()),
                      key=lambda value: tuple(int(part) for part in value.split(".")))
    llvm = SOURCE / "third_party" / "llvm-build" / "Release+Asserts" / "bin"
    includes = sdk / "Include" / sdk_version
    compiler_includes = msvc_include()
    intermediates = release / "native"
    intermediates.mkdir(exist_ok=True)
    for source, target, rc_name, libraries in (
        ("launcher", "App/BlueBean.exe", "launcher", ("user32",)),
        ("configure_permissions", "BlueBean-Permissions.exe", "launcher", ("shell32", "advapi32")),
        ("setup_bootstrap", "setup-bootstrap.exe", "setup_bootstrap",
         ("user32", "shell32", "advapi32", "bcrypt")),
    ):
        obj = intermediates / (source + ".obj")
        resource = intermediates / (source + ".res")
        subprocess.run([
            str(llvm / "clang-cl.exe"), "/nologo", "/c", "/O2", "/W0", "/GS-",
            "/Zl", "/utf-8", "/DUNICODE", "/D_UNICODE",
            f"/I{compiler_includes}", f"/I{includes / 'ucrt'}",
            f"/I{includes / 'um'}", f"/I{includes / 'shared'}",
            f"/Fo{obj}", str(ROOT / "installer" / (source + ".cpp")),
        ], cwd=ROOT, check=True)
        subprocess.run([
            str(sdk / "bin" / sdk_version / "x64" / "rc.exe"), "/nologo",
            f'/dBlueBeanVersionText="{VERSION}"', f'/dBlueBeanVersionNumber={VERSION.replace(".", ",")},0',
            f"/fo{resource}", str(ROOT / "installer" / (rc_name + ".rc")),
        ], cwd=ROOT, check=True)
        subprocess.run([
            str(llvm / "lld-link.exe"), "/nologo", "/subsystem:windows",
            "/entry:WinMainCRTStartup", "/nodefaultlib", "/machine:x64",
            f"/out:{release / target}", str(obj), str(resource),
            f"/libpath:{sdk / 'Lib' / sdk_version / 'um' / 'x64'}",
            "kernel32.lib", *(lib + ".lib" for lib in libraries),
        ], cwd=ROOT, check=True)


def build_windows_installer(release: Path, *, installed_baseline: bool = False) -> Path:
    release = Path(os.path.abspath(release))
    clean = assert_clean_payload(release / "App")
    print(f"Clean-user payload check passed ({clean['files_checked']} files).", flush=True)
    tools = release / "App" / "tools"
    tools.mkdir(exist_ok=True)
    build_dir = ROOT / "build" / "windows-installer"
    build_dir.mkdir(parents=True, exist_ok=True)
    launcher = release / "App" / "BlueBean.exe"
    installer = release / f"BlueBean-Setup-{VERSION}-Windows-x64.exe"
    # Keep each build isolated from previously opened installer executables.
    inno_output = release / "inno-payload"
    inno_output.mkdir(exist_ok=True)
    installer_payload = inno_output / installer.name

    permission_helper = release / "BlueBean-Permissions.exe"
    bootstrap = release / "setup-bootstrap.exe"
    if not installed_baseline:
        bundle_proxy_worker(release / "App")
        shutil.copy2(ROOT / "installer" / "pnpm.cmd", tools / "pnpm.cmd")
    if installed_baseline and os.environ.get("BLUEBEAN_REBUILD_NATIVE") != "1":
        for source, destination in (
                (build_dir / "BlueBean-Permissions.exe", permission_helper),
                (build_dir / "setup-bootstrap.exe", bootstrap)):
            if not source.is_file():
                raise FileNotFoundError(f"Cached native installer component is missing: {source}")
            shutil.copy2(source, destination)
        for executable in (launcher, permission_helper, bootstrap):
            update_windows_version(executable, VERSION)
    else:
        build_native_components(release)
    assert_clean_payload(release / "App")

    compiler = Path(os.environ.get("BLUEBEAN_ISCC") or
                    ROOT / "build" / "tools" / "InnoSetup" / "ISCC.exe")
    if not compiler.is_file():
        raise FileNotFoundError("Install Inno Setup or set BLUEBEAN_ISCC to ISCC.exe")
    print("Building the standard Windows installation wizard...", flush=True)
    with (release / "inno-build.log").open("wb") as log:
        subprocess.run([str(compiler), f"/DPayloadRoot={release / 'App'}", f"/DProductVersion={VERSION}",
                        f"/DPermissionHelper={permission_helper}",
                        f"/DInstallerOutput={inno_output}", str(ROOT / "installer" / "BlueBean.iss")],
                       cwd=ROOT, check=True, timeout=3600, stdout=log, stderr=subprocess.STDOUT)
    if installer_payload.stat().st_size < 1024 * 1024:
        raise RuntimeError("Windows setup executable is unexpectedly small")
    wrapped = release / f"BlueBean-Setup-{VERSION}-Windows-x64.wrapped.exe"
    with bootstrap.open("rb") as stub, installer_payload.open("rb") as payload, wrapped.open("wb") as output:
        shutil.copyfileobj(stub, output)
        offset = output.tell()
        digest = hashlib.sha256()
        while chunk := payload.read(1024 * 1024):
            digest.update(chunk)
            output.write(chunk)
        output.write(struct.pack("<16sQQ32s", b"BBSETUP_PAYLOAD1", offset,
                                 installer_payload.stat().st_size, digest.digest()))
    wrapped.replace(installer)
    if delivery := os.environ.get("BLUEBEAN_INSTALLER_DELIVERY"):
        delivered = Path(delivery) / installer.name
        delivered.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(installer, delivered)
        with installer.open("rb") as source, delivered.open("rb") as target:
            source_hash = hashlib.file_digest(source, "sha256").digest()
            target_hash = hashlib.file_digest(target, "sha256").digest()
        if delivered.stat().st_size != installer.stat().st_size or target_hash != source_hash:
            raise RuntimeError("Delivered installer did not match the verified build output")
        if file_integrity(delivered) != 0x2000:
            finalize_installer(delivered)
        installer = delivered
    else:
        finalize_installer(installer)
    print(f"Installer: {installer} ({installer.stat().st_size / (1024 ** 3):.2f} GiB)")
    return installer


def build_from_installed_app(source: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    release_name = f"BlueBean-{VERSION}-{stamp}"
    delivery_root = ROOT / "build" / "installers"
    staging_root = Path(os.environ.get("BLUEBEAN_STAGING_ROOT") or delivery_root)
    release_alias = staging_root.is_junction()
    if release_alias:
        release = Path(os.path.abspath(staging_root))
        release_name = release.name
    else:
        staging_name = (release_name if staging_root.resolve() == delivery_root.resolve()
                        else f"b{VERSION.replace('.', '')}-{stamp[-6:]}")
        release = staging_root / staging_name
    app = release / "App"
    app.parent.mkdir(parents=True, exist_ok=True)
    copy_installed_app(source, app)
    copy_updated_product_sources(app)
    installer = build_windows_installer(release, installed_baseline=True)
    if release_alias:
        return Path(os.path.abspath(installer))
    if (release_alias or os.environ.get("BLUEBEAN_INSTALLER_DELIVERY") or
            release == delivery_root / release_name):
        return installer
    destination = delivery_root / release_name
    destination.mkdir(parents=True, exist_ok=True)
    published = destination / installer.name
    shutil.move(str(installer), published)
    finalize_installer(published)
    print(f"Published installer: {published} ({published.stat().st_size / (1024 ** 3):.2f} GiB)")
    return published


def build() -> Path:
    if baseline := os.environ.get("BLUEBEAN_BASE_INSTALL"):
        return build_from_installed_app(Path(baseline))
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    release = ROOT / "build" / "installers" / f"BlueBean-{VERSION}-{stamp}"
    app = release / "App"
    browser = app / "browser"
    app.mkdir(parents=True)
    browser.mkdir()

    print("Collecting Chromium runtime dependencies...")
    files = runtime_files()
    for index, source in enumerate(files, 1):
        target = browser / source.relative_to(OUT.resolve())
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        if index % 1000 == 0:
            print(f"  copied {index}/{len(files)} browser files")
    shutil.copy2(ROOT / "assets" / "landou-browser-v2.ico", app / "landou-browser.ico")
    copy_startup_assets(app)

    for name in local_python_modules():
        shutil.copy2(ROOT / name, app / name)
    shutil.copy2(ROOT / "env_check.html", app / "env_check.html")
    shutil.copy2(ROOT / "env_check.js", app / "env_check.js")
    shutil.copytree(ROOT / "lan_plugin", app / "lan_plugin")
    shutil.copytree(ROOT / "lan_seats", app / "lan_seats",
                     ignore=shutil.ignore_patterns("__pycache__", "node_modules"))

    print("Copying the DSH runtime...")
    if not DSH.is_dir():
        raise FileNotFoundError(f"DeepSeek Harness installation was not found: {DSH}")
    shutil.copytree(DSH, app / "dsh", ignore=shutil.ignore_patterns("*.log", "*.dmp"))
    print("Bundling Python runtime...")
    copy_python_runtime(app / "runtime")

    for source, target in ((ROOT / "LICENSE", app / "licenses" / "BlueBean-LICENSE"),
                           (SOURCE / "LICENSE", app / "licenses" / "Chromium-LICENSE")):
        if source.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)

    # The product license refers to README.md; ship the public product text
    # alongside it rather than the development workspace's historical README.
    readme = ROOT / "opensource" / "README.md"
    if not readme.is_file():
        readme = ROOT / "README.md"
    shutil.copy2(readme, app / "licenses" / "README.md")

    for name in ("THIRD_PARTY_NOTICES.md", "LICENSES/DEEPSEEK-HARNESS-MIT.txt",
                 "LICENSES/CHROMIUM-BSD-3-CLAUSE.txt"):
        source = ROOT / name
        if not source.is_file():
            source = ROOT / "opensource" / name
        if source.is_file():
            target = app / "licenses" / Path(name).name
            shutil.copy2(source, target)

    return build_windows_installer(release)


if __name__ == "__main__":
    try:
        build()
    except Exception as exc:
        print(f"BUILD FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise
