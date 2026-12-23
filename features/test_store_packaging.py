"""Store packaging tests: MSIX manifest template + honest docs.

Guards the 2026-12-22 packaging round: the manifest must stay a
template (placeholders, no invented Partner Center identity), and
store docs must keep honest numbers (211 languages = 208 packs +
bn/en/hi core, verified against features/data/packs) and the free
developer-account path (never the old fee claim).

Run: python features/test_store_packaging.py
"""
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PASS = []


def check(name, cond):
    PASS.append(bool(cond))
    print(("PASS" if cond else "FAIL"), name)


# --- language numbers grounded in repo data -------------------------
packs = sorted((ROOT / "features/data/packs").glob("*.dic.gz"))
check("208 language packs on disk", len(packs) == 208)

# --- MSIX manifest template -----------------------------------------
manifest_path = ROOT / "packaging/msix/AppxManifest.xml"
check("manifest exists", manifest_path.is_file())
raw = manifest_path.read_text(encoding="utf-8")
tree = ET.fromstring(raw)  # raises if not well-formed
check("manifest XML well-formed", tree is not None)

ns = {"f": "http://schemas.microsoft.com/appx/manifest/foundation/windows10",
      "rescap": "http://schemas.microsoft.com/appx/manifest/foundation/"
                "windows10/restrictedcapabilities",
      "desktop": "http://schemas.microsoft.com/appx/manifest/desktop/"
                 "windows10"}
identity = tree.find("f:Identity", ns)
check("identity name is a placeholder",
      "[PARTNER-CENTER-IDENTITY-NAME]" in identity.get("Name", ""))
check("publisher is a placeholder, not invented",
      "[PARTNER-CENTER-PUBLISHER-ID]" in identity.get("Publisher", ""))
check("x64 only (build reality)",
      identity.get("ProcessorArchitecture") == "x64")
app = tree.find("f:Applications/f:Application", ns)
check("full-trust entry point",
      app.get("EntryPoint") == "Windows.FullTrustApplication")
check("exe name matches PyInstaller output",
      app.get("Executable") == "VoiceKeyboard.exe")
caps = [c.get("Name") for c in tree.findall(
    "f:Capabilities/rescap:Capability", ns)]
check("runFullTrust declared", "runFullTrust" in caps)
dev_caps = [c.get("Name") for c in tree.findall(
    "f:Capabilities/f:DeviceCapability", ns)]
check("microphone declared", "microphone" in dev_caps)
startup = tree.find(".//desktop:StartupTask", ns)
check("startup task present, off by default",
      startup is not None and startup.get("Enabled") == "false")
check("no fake GUID identity", "CN=" in raw and "CN=[" in raw)

# --- store docs: honest numbers, free account, design docs ----------
store = ROOT / "docs/store"
docs = {p.name: p.read_text(encoding="utf-8")
        for p in sorted(store.glob("*.md"))}
joined = "\n".join(docs.values())
for stale in ("60 language packs", "60 packs", "60 live", "60 languages"):
    check(f"no stale claim: {stale!r}", stale not in joined)
check("listing says 211 languages", "211 languages" in docs["LISTING.md"])
check("no old $19 fee claim", "$19" not in joined)
check("free developer account path present",
      "storedeveloper.microsoft.com" in joined
      and "Get started for free" in joined)
for name in ("PACKAGING-MSIX-VS-EXE.md", "ACCOUNT-FREEMIUM-DESIGN.md"):
    check(f"{name} exists", name in docs)
check("packaging doc recommends MSIX + keeps EXE",
      "MSIX full-trust for the Store" in docs["PACKAGING-MSIX-VS-EXE.md"])
check("packaging doc names update conflict",
      "update conflict" in docs["PACKAGING-MSIX-VS-EXE.md"].lower())
check("freemium doc: core free/account-free",
      "account-free" in docs["ACCOUNT-FREEMIUM-DESIGN.md"])
check("freemium doc: design only, not built",
      "not built" in docs["ACCOUNT-FREEMIUM-DESIGN.md"].lower())
check("checklist points at packaging doc",
      "PACKAGING-MSIX-VS-EXE.md" in docs["SUBMISSION-CHECKLIST.md"])
check("placeholders still marked for owner",
      "[OWNER EMAIL]" in joined)

# --- frozen-bundle data (2026-12-23 Build failure investigation) -----
# legacy-font-converter was removed in eaba1dd (own features/bijoy.py)
# but the Build Windows bundle gate still demanded its sutonnymj.json,
# guaranteeing a gate failure; and app.spec did not bundle the Tier-1
# ur/ar extra vocab or bn/en bigrams, so the frozen app silently lost
# them (loaders fall back to empty). Guard both.
spec = (ROOT / "packaging/app.spec").read_text(encoding="utf-8")
for data in ("ur_extra.txt", "ar_extra.txt",
             "bn_bigrams.txt", "en_bigrams.txt"):
    check(f"app.spec bundles {data}", f'"{data}"' in spec)
    check(f"{data} exists in features/data",
          (ROOT / "features/data" / data).is_file())
build_yml = (ROOT / ".github/workflows/build-windows.yml").read_text(
    encoding="utf-8")
check("bundle gate has no removed legacy_font_converter table",
      "legacy_font_converter/resources/sutonnymj.json" not in build_yml)
for gate in ("features/data/fonts/HindSiliguri-Regular.ttf",
             "features/data/ur_extra.txt",
             "features/data/ar_extra.txt"):
    check(f"bundle gate proves {gate}", gate in build_yml)
check("bundled Hind Siliguri font on disk",
      (ROOT / "features/data/fonts/HindSiliguri-Regular.ttf").is_file())

print(f"\n{sum(PASS)}/{len(PASS)} passed")
sys.exit(0 if all(PASS) else 1)
