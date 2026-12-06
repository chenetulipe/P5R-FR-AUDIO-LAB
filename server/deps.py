"""Installe dans Reloaded-II les mods dont le mod VF a besoin (Persona Essentials, AWB Emulator…).

Les mods sont pris dans la dernière version publiée sur GitHub par leurs auteurs, comme le fait Reloaded-II.
Chaque mod indique où trouver ses dépendances (ModConfig.json > PluginData > GitHubDependencies) :
on suit cet arbre et on n'installe que ce qui manque.
"""
import json
import re
import shutil
import subprocess
import tempfile
import urllib.request
from pathlib import Path

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# Ce dont le mod VF a besoin pour marcher en jeu
NEEDED = ["p5rpc.modloader", "reloaded.universal.fileemulationframework.awb"]

# Mod -> (compte GitHub, dépôt, débuts possibles du nom de l'archive).
# Utilisé quand le ModConfig d'un mod ne dit pas où le trouver, ou quand l'archive ne porte pas le nom attendu.
KNOWN = {
    "p5rpc.modloader": ("Sewer56", "p5rpc.modloader", ["p5rpc.modloader"]),
    "reloaded.universal.fileemulationframework.awb": ("Sewer56", "FileEmulationFramework", ["AWB.Stream.Emulator"]),
    "reloaded.universal.fileemulationframework": ("Sewer56", "FileEmulationFramework", ["FileEmulationFramework"]),
    "reloaded.sharedlib.hooks": ("Sewer56", "Reloaded.SharedLib.Hooks.ReloadedII", ["Reloaded.Hooks.ReloadedII"]),
    "Reloaded.Memory.SigScan.ReloadedII": ("Reloaded-Project", "Reloaded.Memory.SigScan", ["Reloaded.Memory.SigScan.ReloadedII"]),
}

_releases: dict[str, dict] = {}


def _get(url: str, timeout: int = 60) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "P5R-FR-Audio-Lab", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _latest(user: str, repo: str) -> dict:
    key = f"{user}/{repo}"
    if key not in _releases:
        _releases[key] = json.loads(_get(f"https://api.github.com/repos/{key}/releases/latest"))
    return _releases[key]


def read_config(folder: Path) -> dict | None:
    try:
        return json.loads((folder / "ModConfig.json").read_text("utf-8-sig"))
    except (OSError, ValueError):
        return None


def sources_from(cfg: dict | None) -> dict:
    """Où trouver les dépendances d'un mod, d'après son ModConfig.json : mod -> (compte, dépôt, [préfixes])."""
    out = {}
    deps = ((cfg or {}).get("PluginData") or {}).get("GitHubDependencies", {}).get("IdToConfigMap", {})
    for mid, info in deps.items():
        c = info.get("Config", {})
        meta = (info.get("ReleaseMetadataName") or "").replace(".ReleaseMetadata.json", "")
        prefixes = [p for p in (meta, mid) if p and not p.startswith("Sewer56.Update")]
        if c.get("UserName") and c.get("RepositoryName"):
            out[mid] = (c["UserName"], c["RepositoryName"], prefixes)
    return out


def pick_asset(assets: list[dict], prefixes: list[str]) -> dict | None:
    """L'archive complète d'un mod (« Nom1.2.3.7z »), pas une mise à jour partielle (« Nom1.2_to_1.3.7z »)."""
    for prefix in prefixes:
        pattern = re.compile(rf"^{re.escape(prefix)}[\d.]*\.(7z|zip)$", re.I)
        found = next((a for a in assets if pattern.match(a["name"])), None)
        if found:
            return found
    return None


def _download(mod_id: str, source: tuple, mods_dir: Path) -> None:
    user, repo, prefixes = source
    prefixes = list(prefixes) + [p for p in KNOWN.get(mod_id, ("", "", []))[2] if p not in prefixes]
    asset = pick_asset(_latest(user, repo).get("assets", []), prefixes)
    if not asset:
        raise RuntimeError(f"{mod_id} : aucun fichier à télécharger dans la dernière version de {user}/{repo}.")
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / asset["name"]
        archive.write_bytes(_get(asset["browser_download_url"], timeout=300))
        out = Path(tmp) / "x"
        out.mkdir()
        # Le tar de Windows sait ouvrir les .7z de Reloaded-II
        r = subprocess.run(["tar", "-xf", str(archive), "-C", str(out)], capture_output=True, creationflags=NO_WINDOW)
        if r.returncode:
            raise RuntimeError(f"{mod_id} : impossible d'ouvrir {asset['name']}.")
        root = out
        if not (root / "ModConfig.json").exists():
            found = list(out.rglob("ModConfig.json"))
            if not found:
                raise RuntimeError(f"{mod_id} : l'archive ne contient pas de mod Reloaded-II.")
            root = found[0].parent
        cfg = read_config(root) or {}
        dest = mods_dir / (cfg.get("ModId") or mod_id)
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(root, dest)


def ensure(mod_ids: list[str], mods_dir: Path, sources: dict | None = None, done: set | None = None) -> list[str]:
    """Installe les mods manquants et leurs dépendances. Renvoie la liste de ce qui a été installé."""
    done = done if done is not None else set()
    installed = []
    for mid in mod_ids:
        if mid in done:
            continue
        done.add(mid)
        cfg = read_config(mods_dir / mid)
        if cfg is None:
            src = (sources or {}).get(mid) or KNOWN.get(mid)
            if not src:
                raise RuntimeError(f"Je ne sais pas où télécharger {mid} : installe-le depuis Reloaded-II (« Télécharger des mods »).")
            _download(mid, src, mods_dir)
            installed.append(mid)
            cfg = read_config(mods_dir / mid)
        installed += ensure((cfg or {}).get("ModDependencies") or [], mods_dir, sources_from(cfg), done)
    return installed


def missing(mod_ids: list[str], mods_dir: Path, done: set | None = None) -> list[str]:
    """Ce qui manque, dépendances comprises (sans rien télécharger)."""
    done = done if done is not None else set()
    out = []
    for mid in mod_ids:
        if mid in done:
            continue
        done.add(mid)
        cfg = read_config(mods_dir / mid)
        if cfg is None:
            out.append(mid)
        else:
            out += missing(cfg.get("ModDependencies") or [], mods_dir, done)
    return out


def reloaded_running() -> bool:
    """Reloaded-II est-il ouvert ? (Il réécrit ses réglages en se fermant : mieux vaut le fermer avant d'activer le mod.)"""
    r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Reloaded-II.exe", "/NH"], capture_output=True, creationflags=NO_WINDOW)
    return b"Reloaded-II.exe" in r.stdout
