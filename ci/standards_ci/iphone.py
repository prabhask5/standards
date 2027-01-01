"""An iPhone app as a repository declares it: the folder `ios/` and `[iphone]` in tests/ci.toml (docs/iphone.md).
Everything Apple's tools want beside that is worked out here: names, Info.plist, rights, and the Xcode project, which
is made anew each time and never committed (ARCHITECTURE.md § iPhone apps)."""

from __future__ import annotations

import hashlib
import json
import os
import plistlib
import re
import shutil
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from . import standard as settings

KIT = Path(__file__).resolve().parents[2]
IOS = "27.0"
TAG = "iphone-v"
ABOUT = "standards.json"  # in the built app: what signing has to know of it
STEPS = {"SWIFT_ACTIVE_COMPILATION_CONDITIONS": "$(inherited) STEPS"}
KEYS = {"name", "id", "icon", "asks", "background", "passkeys", "rights", "opens", "packages", "launch"}
LAUNCH = ("day", "night")
LAUNCH_COLOUR = "StandardsLaunch"  # its name in the asset catalog made for it, and in Info.plist
ID = re.compile(r"^[a-z][a-z0-9-]{1,29}$")
STEP = re.compile(r"^[a-z0-9][a-z0-9-]{0,59}$")

# What iOS asks the owner before an app may: the key of Info.plist for each.
ASKS = {"location": ["NSLocationWhenInUseUsageDescription"], "microphone": ["NSMicrophoneUsageDescription"], "camera": ["NSCameraUsageDescription"],
        "photos": ["NSPhotoLibraryUsageDescription", "NSPhotoLibraryAddUsageDescription"], "face-id": ["NSFaceIDUsageDescription"], "speech": ["NSSpeechRecognitionUsageDescription"],
        "calendar": ["NSCalendarsFullAccessUsageDescription"], "contacts": ["NSContactsUsageDescription"], "health": ["NSHealthShareUsageDescription", "NSHealthUpdateUsageDescription"],
        "home": ["NSHomeKitUsageDescription"], "motion": ["NSMotionUsageDescription"], "bluetooth": ["NSBluetoothAlwaysUsageDescription"], "local-network": ["NSLocalNetworkUsageDescription"], "siri": ["NSSiriUsageDescription"], "nfc": ["NFCReaderUsageDescription"]}
BACKGROUND = {"audio": ["audio"], "downloads": ["fetch", "processing"], "location": ["location"]}
# What Apple has to grant: its name for App Store Connect, and what the app is signed with.
RIGHTS = {"health": ("HEALTHKIT", {"com.apple.developer.healthkit": True}), "home": ("HOMEKIT", {"com.apple.developer.homekit": True}),
          "nfc": ("NFC_TAG_READING", {"com.apple.developer.nfc.readersession.formats": ["TAG"]}), "siri": ("SIRIKIT", {"com.apple.developer.siri": True}),
          "weather": ("WEATHERKIT", {"com.apple.developer.weatherkit": True}), "urgent": ("USERNOTIFICATIONS_TIMESENSITIVE", {"com.apple.developer.usernotifications.time-sensitive": True})}
# The parts an app may have besides itself: the folder, the end of its name at Apple, and what iOS runs it as.
PARTS = {"Widgets": ("widgets", {"NSExtensionPointIdentifier": "com.apple.widgetkit-extension"}),
         "Share": ("share", {"NSExtensionPointIdentifier": "com.apple.share-services", "NSExtensionPrincipalClass": "$(PRODUCT_MODULE_NAME).Share",
                             "NSExtensionAttributes": {"NSExtensionActivationRule": {"NSExtensionActivationSupportsText": True, "NSExtensionActivationSupportsWebURLWithMaxCount": 1, "NSExtensionActivationSupportsImageWithMaxCount": 10}}}),
         "Notifications": ("notifications", {"NSExtensionPointIdentifier": "com.apple.usernotifications.service", "NSExtensionPrincipalClass": "$(PRODUCT_MODULE_NAME).Notifications"})}


@dataclass
class App:
    name: str
    id: str
    icon: str = "ios/App/Icon.icon"
    asks: dict[str, str] = field(default_factory=dict)
    background: list[str] = field(default_factory=list)
    passkeys: str = ""
    rights: list[str] = field(default_factory=list)
    opens: list[str] = field(default_factory=list)
    packages: dict[str, tuple[str, str]] = field(default_factory=dict)  # product → (address, version)
    launch: dict[str, str] = field(default_factory=dict)  # day and night → #rrggbb
    root: Path = Path(".")

    @property
    def ios(self) -> Path:
        return self.root / "ios"

    @property
    def parts(self) -> list[str]:
        """Those of its folders that iOS runs beside the app."""
        return [p for p in PARTS if any((self.ios / p).rglob("*.swift"))]

    @property
    def core(self) -> bool:
        return any((self.ios / "Core").rglob("*.swift"))

    def bundle(self, part: str = "", preview: bool = False) -> str:
        """The name at Apple. A preview is an app of its own beside the real one."""
        return ".".join(x for x in (prefix(), self.id, "preview" if preview else "", PARTS[part][0] if part else "") if x)


def standard() -> dict:
    return settings.here()


def prefix() -> str:
    return standard()["iphone"]["prefix"]


def read(table, root: Path | None, problems: list[str]) -> App | None:
    """[iphone] of tests/ci.toml, or None with what is wrong in `problems`."""
    before = len(problems)
    if not isinstance(table, dict):
        problems.append("iphone: must be a table")
        return None
    for key in sorted(set(table) - KEYS):
        problems.append(f"iphone.{key}: unknown key")
    name, own = table.get("name"), (re.sub(r"[^a-z0-9-]+", "-", root.resolve().name.lower()).strip("-") if root else "app")
    if not isinstance(name, str) or not name.strip() or len(name) > 30:
        problems.append("iphone.name: what stands under the icon, at most 30 characters")
        name = ""
    id_ = table.get("id", os.environ.get("GITHUB_REPOSITORY", "").rpartition("/")[2].lower() or own)
    if not isinstance(id_, str) or not ID.match(id_) or id_.endswith("-") or id_ == "preview":
        problems.append(f"iphone.id: {id_!r} is not one: small letters, digits and dashes, 2 to 30, beginning with a letter")
    texts = lambda key: [x for x in table.get(key, [])] if isinstance(table.get(key, []), list) and all(isinstance(x, str) for x in table.get(key, [])) else problems.append(f"iphone.{key}: must be a list of words") or []
    asks = table.get("asks", {})
    if not isinstance(asks, dict):
        problems.append("iphone.asks: must be a table of what = why")
        asks = {}
    for what, why in asks.items():
        if what not in ASKS:
            problems.append(f"iphone.asks.{what}: not one of {', '.join(ASKS)}")
        elif not isinstance(why, str) or len(why.split()) < 3:
            problems.append(f"iphone.asks.{what}: say in a sentence what it is for; the owner reads it when iOS asks")
    background, rights, opens = texts("background"), texts("rights"), texts("opens")
    problems += [f"iphone.background: {b!r} is not one of {', '.join(BACKGROUND)}" for b in background if b not in BACKGROUND]
    problems += [f"iphone.rights: {r!r} is not one of {', '.join(RIGHTS)}" for r in rights if r not in RIGHTS]
    problems += [f"iphone.opens: {o!r} is not the beginning of a link (notes, for notes://)" for o in opens if not re.fullmatch(r"[a-z][a-z0-9+.-]*", o) or o in ("http", "https")]
    passkeys = table.get("passkeys", "")
    if not isinstance(passkeys, str) or passkeys and not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)*", passkeys):
        problems.append("iphone.passkeys: the subdomain it signs in at (dev), or a whole domain")
    packages: dict[str, tuple[str, str]] = {}
    for product, at in (table.get("packages", {}) if isinstance(table.get("packages", {}), dict) else {}).items():
        m = re.fullmatch(r"(https://\S+?)(?:\.git)?\s+(\d+\.\d+\.\d+)", at) if isinstance(at, str) else None
        if m:
            packages[product] = (m[1], m[2])
        else:
            problems.append(f"iphone.packages.{product}: an address and one exact version (\"https://github.com/groue/GRDB.swift 7.8.0\")")
    launch = table.get("launch")
    if launch is None:
        launch = {}
    elif not isinstance(launch, dict):
        problems.append('iphone.launch: must be a table of two colours ({ day = "#f4efe6", night = "#2b2516" })')
    else:
        problems += [f"iphone.launch.{key}: unknown key" for key in sorted(set(launch) - set(LAUNCH))]
        problems += [f'iphone.launch.{key}: a colour as "#f4efe6": what fills the first frame by {key}' for key in LAUNCH if not isinstance(launch.get(key), str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", launch[key])]
    icon = table.get("icon", "ios/App/Icon.icon")
    if root is not None:
        if not any((root / "ios/App").rglob("*.swift")):
            problems.append("iphone: ios/App has no Swift files")
        if not isinstance(icon, str) or not (root / icon / "icon.json").is_file():
            problems.append(f"iphone.icon: {icon} is not an icon of Icon Composer's (a folder with icon.json)")
        for p in (root / "ios").rglob("*.xcodeproj") if (root / "ios").is_dir() else ():
            problems.append(f"iphone: {p.relative_to(root)} is made by standards: take it out of the repository")
        problems += steps(root)[1]
    if len(problems) > before:
        return None
    return App(name.strip(), id_, icon, asks, background, passkeys, rights, opens, packages, launch, root or Path("."))


def steps(root: Path) -> tuple[list[dict], list[str]]:
    """The steps of its demo, and what is wrong with the list."""
    path = root / "ios/App/Demo/steps.json"
    try:
        listed = json.loads(path.read_text())
    except OSError:
        return [], ["iphone: ios/App/Demo/steps.json is not there: the list of every screen and state of the demo"]
    except ValueError as e:
        return [], [f"iphone: ios/App/Demo/steps.json is not JSON: {e}"]
    if not isinstance(listed, list) or not listed or not all(isinstance(s, dict) and STEP.match(str(s.get("id", ""))) and isinstance(s.get("name"), str) and s["name"] for s in listed):
        return [], ['iphone: ios/App/Demo/steps.json: a list of {"id": "small-letters-and-dashes", "name": "What it shows"}']
    twice = {s["id"] for s in listed if [x["id"] for x in listed].count(s["id"]) > 1}
    return listed, [f"iphone: ios/App/Demo/steps.json has {t!r} twice" for t in sorted(twice)]


def changed(root: Path) -> list[str] | None:
    """What main changed since its last version of the app: nothing of that is built and signed again. None before
    there is one."""
    from . import changes
    last = changes.git(root, "describe", "--tags", "--abbrev=0", "--match", TAG + "*").strip()
    if not last:
        return None
    before = tomllib.loads(changes.git(root, "show", f"{last}:tests/ci.toml") or "")
    now = tomllib.loads((root / "tests/ci.toml").read_text()) if (root / "tests/ci.toml").is_file() else {}
    return [f for f in changes.files(root, last) or [] if f != "tests/ci.toml" or before.get("iphone") != now.get("iphone")]


# ---- What each part is ----------------------------------------------------------------------------


def info(app: App, part: str = "", tests: bool = False) -> dict:
    """What stands in the Info.plist of the app, or of a part, beside what Xcode writes itself. What begins with
    `Standards` is filled in when it is signed (iphone/Standards reads it). A build for the `tests` may ask a server on
    this computer, which has no certificate; what is installed may not."""
    out: dict = {"CFBundleDisplayName": app.name, "StandardsVersion": "0.0.0", "StandardsPreview": 0, "StandardsUpdates": "", "StandardsKey": "", "StandardsEnds": "", "ITSAppUsesNonExemptEncryption": False}
    if tests:
        out["NSAppTransportSecurity"] = {"NSAllowsLocalNetworking": True}
    if part:
        return {**out, "NSExtension": PARTS[part][1]}
    out |= {"NSSupportsLiveActivities": True, "NSSupportsLiveActivitiesFrequentUpdates": True, "UILaunchScreen": {"UIColorName": LAUNCH_COLOUR} if app.launch else {}, "UISupportedInterfaceOrientations": ["UIInterfaceOrientationPortrait"],
            "UIApplicationSceneManifest": {"UIApplicationSupportsMultipleScenes": False},
            "CADisableMinimumFrameDurationOnPhone": True}  # an iPhone with 120 Hz gives an app's own drawing 60 without it
    for what, why in app.asks.items():
        out |= {key: why for key in ASKS[what]}
    modes = ["remote-notification", *(m for b in app.background for m in BACKGROUND[b])]
    out["UIBackgroundModes"] = modes
    if "downloads" in app.background:
        out["BGTaskSchedulerPermittedIdentifiers"] = ["$(PRODUCT_BUNDLE_IDENTIFIER).refresh"]
    # Its own name opens it, for the page it is installed from; `opens` are the repository's.
    out["CFBundleURLTypes"] = [{"CFBundleURLName": "standards", "CFBundleURLSchemes": ["$(PRODUCT_BUNDLE_IDENTIFIER)"]}, *([{"CFBundleURLName": "own", "CFBundleURLSchemes": list(app.opens)}] if app.opens else [])]
    return out


def entitlements(app: App, part: str = "", preview: bool = False, team: str = "TEAM", domain: str = "") -> dict:
    """The rights it is signed with. The parts of an app share a keychain; a preview has one of its own."""
    shared = f"{team}.{app.bundle(preview=preview)}.shared"
    out: dict = {"application-identifier": f"{team}.{app.bundle(part, preview)}", "com.apple.developer.team-identifier": team, "keychain-access-groups": [shared], "get-task-allow": False}
    if part:
        return out
    out["aps-environment"] = "production"
    if app.passkeys:
        at = app.passkeys if "." in app.passkeys else f"{app.passkeys}.{domain or 'example.com'}"
        out["com.apple.developer.associated-domains"] = [f"webcredentials:{at}", f"applinks:{at}"]
    for r in app.rights:
        out |= RIGHTS[r][1]
    return out


def capabilities(app: App, part: str = "") -> list[str]:
    """What App Store Connect has to switch on for its name."""
    if part:
        return []
    return sorted({"PUSH_NOTIFICATIONS", *(["ASSOCIATED_DOMAINS"] if app.passkeys else []), *(RIGHTS[r][0] for r in app.rights)})


# ---- The Xcode project ----------------------------------------------------------------------------


def package(app: App, tests: bool, preview: bool = False) -> str:
    """The Swift package of what has no screen, which Linux builds too, and of the modules every app gets."""
    q = json.dumps
    names = {p: re.sub(r"\.git$", "", a).rstrip("/").rpartition("/")[2] for p, (a, _) in app.packages.items()}
    needs = ", ".join(f".product(name: {q(p)}, package: {q(names[p])})" for p in app.packages)
    strict = "swiftSettings: [.treatAllWarnings(as: .error)]"
    needs = ", ".join(x for x in ('"Wire"', needs) if x)
    steps = '.define("STEPS")' if preview else '.define("STEPS", .when(configuration: .debug))'  # as the app has it (`released`)
    lines = ["// swift-tools-version: 6.2", "import PackageDescription", "", "var products: [Product] = []", "var targets: [Target] = []",
             'products.append(.library(name: "Wire", targets: ["Wire"]))', f'targets.append(.target(name: "Wire", {strict}))']
    if app.core:
        lines += ['products.append(.library(name: "Core", targets: ["Core"]))', f'targets.append(.target(name: "Core", dependencies: [{needs}], {strict}))']
        if tests:
            lines.append('targets.append(.testTarget(name: "CoreTests", dependencies: ["Core"]))')
    lines += ["#if !os(Linux)", 'products.append(.library(name: "Standards", targets: ["Standards"]))', f'targets.append(.target(name: "Standards", dependencies: ["Wire"], swiftSettings: [.treatAllWarnings(as: .error), {steps}]))', "#endif", "",
              f'let package = Package(name: "Kit", platforms: [.iOS({q(IOS)}), .macOS("26.0")], products: products,',
              "  dependencies: [" + ", ".join(f".package(url: {q(a)}, exact: {q(v)})" for a, v in sorted(set(app.packages.values()))) + "],", "  targets: targets, swiftLanguageModes: [.v6])", ""]
    return "\n".join(lines)


def released(app: App) -> dict:
    """How the app is built that people install. Its steps are for the tests, the pictures and the previews: their code
    stands in `#if STEPS`, and their files are left out here."""
    return {"SWIFT_ACTIVE_COMPILATION_CONDITIONS": "$(inherited)", "EXCLUDED_SOURCE_FILE_NAMES": [f"*/App/{f.relative_to(app.ios / 'App')}" for f in of_the_steps(app.root)]}


def of_the_steps(root: Path) -> list[Path]:
    """The files of App/Demo that are no Swift, in its folders too."""
    return sorted(f for f in (root / "ios/App/Demo").rglob("*") if f.is_file() and f.suffix != ".swift" and f.name != ".DS_Store")


def shown_to_all(text: str, wanted: re.Pattern) -> list[int]:
    """The lines of Swift that have this and are compiled without `STEPS` too."""
    out, inside = [], []  # for each #if around a line: whether STEPS alone lets it in
    for n, line in enumerate(re.sub(r"/\*.*?\*/", lambda m: "\n" * m[0].count("\n"), text, flags=re.S).splitlines(), 1):
        word = re.match(r"\s*#(if|elseif|else|endif)\b\s*(.*)", line)
        code = line.split("//")[0].strip()
        if not word:
            if code and not any(inside) and wanted.search(code):
                out.append(n)
        elif word[1] == "if":
            inside.append(bool(re.match(r"STEPS\s*(&&|//|$)", word[2])))
        elif word[1] == "endif":
            del inside[-1:]
        elif inside:
            inside[-1] = word[1] == "elseif" and bool(re.match(r"STEPS\s*(&&|//|$)", word[2]))
    return out


def uid(*parts: str) -> str:
    return hashlib.sha256("/".join(parts).encode()).hexdigest()[:24].upper()


def project(app: App, at: Path, budgets: bool = True, preview: bool = False) -> dict:
    """project.pbxproj as a property list: folders that Xcode reads by itself, so no file is named in it."""
    rel = lambda p: os.path.relpath(p, at)
    objects: dict[str, dict] = {}

    def add(isa: str, *name: str, **kw) -> str:
        key = uid(isa, *name)
        objects[key] = {"isa": isa, **{k: v for k, v in kw.items() if v is not None}}
        return key

    def configurations(owner: str, both: dict, release: dict | None = None, debug: dict | None = None) -> str:
        each = [add("XCBuildConfiguration", owner, n, name=n, buildSettings={**both, **(own or {})}) for n, own in (("Debug", debug), ("Release", release))]
        return add("XCConfigurationList", owner, buildConfigurations=each, defaultConfigurationIsVisible=0, defaultConfigurationName="Release")

    kit = add("XCLocalSwiftPackageReference", "Kit", relativePath="Kit")
    remote = {a: add("XCRemoteSwiftPackageReference", a, repositoryURL=a, requirement={"kind": "exactVersion", "version": v}) for a, v in sorted(set(app.packages.values()))}
    groups, products, targets = [], [], {}
    shared = [app.ios / "Shared"] if (app.ios / "Shared").is_dir() else []  # one folder that the app and each of its parts build

    def target(name: str, kind: str, folders: list[Path], settings: dict, needs: list[str], modules: bool, embeds: list[str] = (), release: dict | None = None) -> str:
        ending = {"application": "app", "app-extension": "appex", "bundle.unit-test": "xctest", "bundle.ui-testing": "xctest"}[kind]
        product = add("PBXFileReference", name, explicitFileType="wrapper." + {"app": "application", "appex": "app-extension", "xctest": "cfbundle"}[ending], includeInIndex=0, path=f"{name}.{ending}", sourceTree="BUILT_PRODUCTS_DIR")
        products.append(product)
        own = [add("PBXFileSystemSynchronizedRootGroup", *(("Shared",) if f in shared else (name, str(n))), path=rel(f), name="Shared" if f in shared else f"{name}{n or ''}", sourceTree="<group>") for n, f in enumerate(folders)]
        groups.extend(g for g in own if g not in groups)
        wanted = [*(["Core"] if app.core else []), "Standards", "Wire", *app.packages] if modules else []
        uses = [add("XCSwiftPackageProductDependency", name, w, productName=w, package=remote[app.packages[w][0]] if w in app.packages else kit) for w in wanted]
        linked = [add("PBXBuildFile", name, w, productRef=u) for w, u in zip(wanted, uses, strict=True)]
        phases = [add(isa, name, buildActionMask=2147483647, files=files, runOnlyForDeploymentPostprocessing=0) for isa, files in (("PBXSourcesBuildPhase", []), ("PBXFrameworksBuildPhase", linked), ("PBXResourcesBuildPhase", []))]
        if embeds:
            files = [add("PBXBuildFile", name, "embeds", e, fileRef=uid("PBXFileReference", e), settings={"ATTRIBUTES": ["RemoveHeadersOnCopy"]}) for e in embeds]
            phases.append(add("PBXCopyFilesBuildPhase", name, buildActionMask=2147483647, dstPath="", dstSubfolderSpec=13, files=files, name="Embed Foundation Extensions", runOnlyForDeploymentPostprocessing=0))
        waits = [add("PBXTargetDependency", name, n, target=uid("PBXNativeTarget", n), targetProxy=add("PBXContainerItemProxy", name, n, containerPortal=uid("PBXProject", "it"), proxyType=1, remoteGlobalIDString=uid("PBXNativeTarget", n), remoteInfo=n)) for n in needs]
        targets[name] = add("PBXNativeTarget", name, name=name, productName=name, productType=f"com.apple.product-type.{kind}", productReference=product, buildPhases=phases, buildRules=[], dependencies=waits,
                            fileSystemSynchronizedGroups=own, packageProductDependencies=uses, buildConfigurationList=configurations(name, settings, release, {"INFOPLIST_FILE": f"{name}-Debug.plist"} if "INFOPLIST_FILE" in settings else None))
        return targets[name]

    of = lambda part: {"INFOPLIST_FILE": f"{part or 'App'}.plist", "GENERATE_INFOPLIST_FILE": "YES", "PRODUCT_BUNDLE_IDENTIFIER": app.bundle(part), "PRODUCT_NAME": "$(TARGET_NAME)", "CODE_SIGN_ENTITLEMENTS": f"{part or 'App'}.entitlements",
                       "SWIFT_DEFAULT_ACTOR_ISOLATION": "MainActor", "SWIFT_TREAT_WARNINGS_AS_ERRORS": "YES", "SWIFT_EMIT_LOC_STRINGS": "NO"}
    folder = lambda part: [app.ios / part, *shared]
    installed = None if preview else released(app)
    for part in app.parts:
        target(part, "app-extension", folder(part), {**of(part), **STEPS, "SKIP_INSTALL": "YES", "LD_RUNPATH_SEARCH_PATHS": "$(inherited) @executable_path/Frameworks @executable_path/../../Frameworks"}, [], True, (), installed)
    icon = Path(app.icon)
    beside = [] if (app.root / icon).is_relative_to(app.ios / "App") else [(app.root / icon).parent]
    beside += [at / "Launch"] if app.launch else []
    target("App", "application", ([at / "App", *shared] if (at / "App").is_dir() else folder("App")) + beside, {**of(""), **STEPS, "ASSETCATALOG_COMPILER_APPICON_NAME": icon.stem, "LD_RUNPATH_SEARCH_PATHS": "$(inherited) @executable_path/Frameworks"}, app.parts, True, app.parts, installed)
    tests = {"SWIFT_TREAT_WARNINGS_AS_ERRORS": "YES", "GENERATE_INFOPLIST_FILE": "YES", "PRODUCT_NAME": "$(TARGET_NAME)"}
    if any((app.ios / "Tests/App").rglob("*.swift")):
        target("AppTests", "bundle.unit-test", [app.ios / "Tests/App"], {**tests, "PRODUCT_BUNDLE_IDENTIFIER": app.bundle() + ".tests", "TEST_HOST": "$(BUILT_PRODUCTS_DIR)/App.app/App", "BUNDLE_LOADER": "$(TEST_HOST)"}, ["App"], True)
    if any((app.ios / "Tests/Screens").rglob("*.swift")):
        target("ScreenTests", "bundle.ui-testing", [app.ios / "Tests/Screens"], {**tests, "PRODUCT_BUNDLE_IDENTIFIER": app.bundle() + ".screens", "TEST_TARGET_NAME": "App"}, ["App"], False)
    if budgets:
        target("Budgets", "bundle.ui-testing", [KIT / "iphone/Budgets"], {**tests, "PRODUCT_BUNDLE_IDENTIFIER": app.bundle() + ".budgets", "TEST_TARGET_NAME": "App"}, ["App"], False)

    made = add("PBXGroup", "products", children=products, name="Products", sourceTree="<group>")
    main = add("PBXGroup", "main", children=[*groups, made], sourceTree="<group>")
    settings = {"SDKROOT": "iphoneos", "IPHONEOS_DEPLOYMENT_TARGET": IOS, "SWIFT_VERSION": "6.0", "SWIFT_STRICT_CONCURRENCY": "complete", "TARGETED_DEVICE_FAMILY": "1", "MARKETING_VERSION": "0.0.0", "CURRENT_PROJECT_VERSION": "0",
                "SUPPORTS_MACCATALYST": "NO", "SUPPORTS_MAC_DESIGNED_FOR_IPHONE_IPAD": "NO", "CODE_SIGN_STYLE": "Manual", "ENABLE_USER_SCRIPT_SANDBOXING": "YES", "CLANG_ENABLE_MODULES": "YES", "ALWAYS_SEARCH_USER_PATHS": "NO"}
    objects[uid("PBXProject", "it")] = {
        "isa": "PBXProject", "attributes": {"BuildIndependentTargetsInParallel": 1, "LastUpgradeCheck": "2700"}, "buildConfigurationList": configurations("project", {**settings, "ONLY_ACTIVE_ARCH": "YES", "SWIFT_OPTIMIZATION_LEVEL": "-Onone", "SWIFT_ACTIVE_COMPILATION_CONDITIONS": "DEBUG", "ENABLE_TESTABILITY": "YES"},
                                                                                   {"SWIFT_OPTIMIZATION_LEVEL": "-O", "SWIFT_COMPILATION_MODE": "wholemodule", "SWIFT_ACTIVE_COMPILATION_CONDITIONS": "", "ENABLE_TESTABILITY": "NO", "ONLY_ACTIVE_ARCH": "NO", "DEBUG_INFORMATION_FORMAT": "dwarf-with-dsym", "VALIDATE_PRODUCT": "YES"}),
        "developmentRegion": "en", "hasScannedForEncodings": 0, "knownRegions": ["en", "Base"], "mainGroup": main, "minimizedProjectReferenceProxies": 1, "packageReferences": [kit, *remote.values()], "preferredProjectObjectVersion": 77,
        "productRefGroup": made, "projectDirPath": "", "projectRoot": "", "targets": list(targets.values())}
    return {"archiveVersion": 1, "classes": {}, "objectVersion": 77, "objects": objects, "rootObject": uid("PBXProject", "it")}


def scheme(app: App, tests: list[str]) -> str:
    """What `xcodebuild` is told to build, and which tests go with it."""
    ref = lambda name, ending: f'<BuildableReference BuildableIdentifier="primary" BlueprintIdentifier="{uid("PBXNativeTarget", name)}" BuildableName="{name}.{ending}" BlueprintName="{name}" ReferencedContainer="container:App.xcodeproj"/>'
    each = "".join(f'<TestableReference skipped="NO" parallelizable="NO">{ref(t, "xctest")}</TestableReference>' for t in tests)
    run = f'<BuildableProductRunnable runnableDebuggingMode="0">{ref("App", "app")}</BuildableProductRunnable>'
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<Scheme LastUpgradeVersion="2700" version="1.7">'
            f'<BuildAction parallelizeBuildables="YES" buildImplicitDependencies="YES"><BuildActionEntries><BuildActionEntry buildForTesting="YES" buildForRunning="YES" buildForProfiling="YES" buildForArchiving="YES" buildForAnalyzing="YES">{ref("App", "app")}</BuildActionEntry></BuildActionEntries></BuildAction>'
            f'<TestAction buildConfiguration="Debug" selectedDebuggerIdentifier="" selectedLauncherIdentifier="Xcode.IDEFoundation.Launcher.PosixSpawn" shouldUseLaunchSchemeArgsEnv="YES"><Testables>{each}</Testables></TestAction>'
            f'<LaunchAction buildConfiguration="Debug" launchStyle="0" useCustomWorkingDirectory="NO">{run}</LaunchAction><ProfileAction buildConfiguration="Release">{run}</ProfileAction><ArchiveAction buildConfiguration="Release" revealArchiveInOrganizer="NO"/></Scheme>\n')


BAND = """<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="1024" viewBox="0 0 1024 1024"><path fill="#1c1b19" d="M0 772h1024v252H0z"/><path fill="none" stroke="#fff" stroke-width="30" stroke-linejoin="round" stroke-linecap="round" d="M414 944V822h48a37 37 0 0 1 0 74h-48M546 944V822h48a37 37 0 0 1 0 74h-48m40 0 44 48"/></svg>"""


def banded(icon: Path) -> None:
    """A preview's icon: the app's, with a black band that says PR in front. An icon has four groups at the most, and
    Xcode refuses a fifth: where the app's has all four, the two at the back become one."""
    (icon / "Assets").mkdir(exist_ok=True)
    (icon / "Assets/standards-band.svg").write_text(BAND)
    said = json.loads((icon / "icon.json").read_text())
    band = {"layers": [{"glass": False, "image-name": "standards-band.svg", "name": "standards-band"}], "shadow": {"kind": "none", "opacity": 0}, "specular": False, "translucency": {"enabled": False, "value": 0}}
    groups = [g for g in said.get("groups", []) if not g.get("hidden")]
    if len(groups) > 3:
        groups[2:] = [{**groups[2], "layers": [x for g in groups[2:] for x in g.get("layers", [])]}]
    (icon / "icon.json").write_text(json.dumps({**said, "groups": [band, *groups]}, indent=2))


def first_frame(app: App, at: Path) -> None:
    """The asset catalog with the colour iOS shows until the app draws: it takes one from nowhere else."""
    said = {"info": {"author": "xcode", "version": 1}}
    of = lambda c: {"color-space": "srgb", "components": {"red": f"0x{c[1:3].upper()}", "green": f"0x{c[3:5].upper()}", "blue": f"0x{c[5:7].upper()}", "alpha": "1.000"}}
    colours = [{"idiom": "universal", "color": of(app.launch["day"])}, {"idiom": "universal", "appearances": [{"appearance": "luminosity", "value": "dark"}], "color": of(app.launch["night"])}]
    one = at / f"Launch/Launch.xcassets/{LAUNCH_COLOUR}.colorset"
    one.mkdir(parents=True)
    (one.parent / "Contents.json").write_text(json.dumps(said, indent=2))
    (one / "Contents.json").write_text(json.dumps({"colors": colours, **said}, indent=2))


def _words(x):
    """Xcode takes a project only with every number in it written as text, as its own format has them."""
    return {k: _words(v) for k, v in x.items()} if isinstance(x, dict) else [_words(v) for v in x] if isinstance(x, list) else str(x)


def write(app: App, at: Path, preview: bool = False, budgets: bool = True) -> Path:
    """The project of an app in a folder of its own, beside nothing of the repository's. Without the budgets' tests it
    needs nothing outside the repository."""
    shutil.rmtree(at, ignore_errors=True)
    if preview and (app.root / app.icon).is_relative_to(app.ios / "App"):
        shutil.copytree(app.ios / "App", at / "App")
        banded(at / "App" / (app.root / app.icon).relative_to(app.ios / "App"))
    if app.launch:
        first_frame(app, at)
    kit = at / "Kit"
    kit.mkdir(parents=True)
    tests = app.core and any((app.ios / "Tests/Core").rglob("*.swift"))
    if app.core:
        shutil.copytree(app.ios / "Core", kit / "Sources/Core")
    if tests:
        shutil.copytree(app.ios / "Tests/Core", kit / "Tests/CoreTests")
    for module in ("Standards", "Wire"):
        shutil.copytree(KIT / "iphone" / module, kit / "Sources" / module)
    (kit / "Package.swift").write_text(package(app, tests, preview))
    here = at / "App.xcodeproj"
    made = project(app, at, budgets, preview)
    names = [o["name"] for o in made["objects"].values() if o["isa"] == "PBXNativeTarget" and "bundle" in o["productType"]]
    (here / "xcshareddata/xcschemes").mkdir(parents=True)
    (here / "project.pbxproj").write_bytes(plistlib.dumps(_words(made)))
    (here / "xcshareddata/xcschemes/App.xcscheme").write_text(scheme(app, names))
    for part in ("", *app.parts):
        for end, tests_ in (("", False), ("-Debug", True)):
            (at / f"{part or 'App'}{end}.plist").write_bytes(plistlib.dumps(info(app, part, tests_)))
        # (in the simulator nothing is granted by Apple: only what the parts share has to be there)
        (at / f"{part or 'App'}.entitlements").write_bytes(plistlib.dumps({"keychain-access-groups": [f"$(AppIdentifierPrefix){app.bundle()}.shared"]}))
    return here


def about(app: App) -> dict:
    return {"name": app.name, "id": app.id, "background": app.background, "passkeys": app.passkeys, "rights": app.rights, "opens": app.opens}


def digest(app: App) -> str:
    """What the app is built from, in one word."""
    h = hashlib.sha256(json.dumps([app.name, app.id, app.icon, app.asks, app.background, app.passkeys, app.rights, app.opens, app.packages, app.launch]).encode())
    for f in sorted(p for top in {app.ios, app.root / app.icon, KIT / "iphone"} for p in top.rglob("*") if p.is_file()):
        h.update(str(f).encode() + b"\0" + f.read_bytes())
    return h.hexdigest()


def ours(app: App, at: Path, text: str) -> str:
    """Paths of the copies in a compiler's words, as the repository has them."""
    for a, b in ((at / "Kit/Sources/Core", "ios/Core"), (at / "Kit/Sources/Wire", "standards/Wire"), (at / "Kit/Tests/CoreTests", "ios/Tests/Core"), (at / "Kit/Sources/Standards", "standards"), (at / "App", "ios/App"), (app.root, ".")):
        for p in {str(a), str(a.resolve()), "/private" + str(a)}:
            text = text.replace(p + "/", "" if b == "." else b + "/")
    return text


# ---- A new one ------------------------------------------------------------------------------------


def new(root: Path, name: str, id_: str = "", colour: str = "#2663eb", with_: list[str] = ()) -> list[str]:
    """A small app that already works, in a repository that has none: what was written."""
    template, made = KIT / "templates/iphone", []
    if (root / "ios").exists():
        raise FileExistsError("this repository has an ios/ already")
    rgb = [int(colour.lstrip("#")[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    for f in sorted(template.rglob("*")):
        rel = f.relative_to(template)
        if f.is_file() and (rel.parts[0] not in PARTS or rel.parts[0] in with_):
            to = root / "ios" / rel
            to.parent.mkdir(parents=True, exist_ok=True)
            text = f.read_text().replace("NAME", name)
            to.write_text(text.replace("extended-srgb:0.14902,0.38824,0.92157,1.00000", "extended-srgb:" + ",".join(f"{x:.5f}" for x in (*rgb, 1))))
            made.append(str(to.relative_to(root)))
    toml = root / "tests/ci.toml"
    toml.parent.mkdir(exist_ok=True)
    before = toml.read_text().rstrip() + "\n\n" if toml.is_file() else "version = 2\n\n"
    section = f"# The iPhone app in ios/ (docs/iphone.md in the standards repository).\n[iphone]\nname = {json.dumps(name, ensure_ascii=False)}\n" + (f"id = {json.dumps(id_)}\n" if id_ else "")
    toml.write_text(before + section)
    return [*made, "tests/ci.toml"]
