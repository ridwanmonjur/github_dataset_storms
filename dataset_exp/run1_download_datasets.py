"""Download every source's raw file into datasets/raw/<source>/ (EM-DAT is a manual export, checked to be in place); cached files are
not downloaded again. Run first: python run1_download_datasets.py"""

import json
import os
import sys
import traceback
from datetime import datetime
from pathlib import Path

import pandas as pd
import requests
import wbgapi as wb

BASE_DIR = Path(__file__).parent.parent
EMDAT_RAW_FILE = BASE_DIR / "datasets" / "raw" / "emdat" / "emdat_raw.xlsx"
# Each source's raw file (Geo-Disasters: its folder), which constants reads
RAW = {
    "HDI": BASE_DIR / "datasets" / "raw" / "hdi" / "composite_hdi.csv",
    "WDI": BASE_DIR / "datasets" / "raw" / "wdi" / "wdi_raw.csv",
    "WGI": BASE_DIR / "datasets" / "raw" / "wgi" / "wgi_raw.csv",
    "Geo-Disasters": BASE_DIR / "datasets" / "raw" / "geodisasters",
    "Wikidata": BASE_DIR / "datasets" / "raw" / "wikidata" / "countries.csv",
    "LECZ": BASE_DIR / "datasets" / "raw" / "lecz" / "lecz-urban-rural-population-land-area-estimates-v3-xlsm.zip",
    "IBTrACS": BASE_DIR / "datasets" / "raw" / "ibtracs" / "IBTrACS.since1980.v04r01.nc",
    "Countries": BASE_DIR / "datasets" / "raw" / "naturalearth" / "ne_10m_admin_0_countries.zip",
    "Eberenz": BASE_DIR / "datasets" / "raw" / "eberenz2021" / "202002_TC_event_assignment.csv",
}
# World Bank indicator codes per dataset; run2_clean_datasets.SPECS renames them
WORLD_BANK_CODES = {"WDI": ["NY.GDP.PCAP.CD", "EN.POP.DNST", "SP.POP.TOTL", "EN.POP.EL5M.ZS"], "WGI": ["GOV_WGI_PV.EST", "GOV_WGI_GE.EST"]}


def check_emdat():
    """The manual EM-DAT export is in place (it cannot be downloaded by script)."""
    assert EMDAT_RAW_FILE.exists(), f"EM-DAT is a manual download: save it as {EMDAT_RAW_FILE} (dataset_exp/README.md)"


# === HDI ===
HDI_URL = "https://hdr.undp.org/sites/default/files/2025_HDR/HDR25_Composite_indices_complete_time_series.csv"

def download_hdi() -> Path:
    raw_path = RAW["HDI"]
    raw_path.parent.mkdir(parents=True, exist_ok=True)
    if not raw_path.exists():
        print("[HDI] Downloading...")
        r = requests.get(HDI_URL, timeout=120)
        r.raise_for_status()
        raw_path.write_bytes(r.content)
    return raw_path


# === WDI / WGI === (WORLD_BANK_CODES)
def download_world_bank(dataset_name: str, years: range, db: int) -> Path:
    """World Bank API: the dataset's indicator codes (WORLD_BANK_CODES), as economy x time x code."""
    codes, raw_path = WORLD_BANK_CODES[dataset_name], RAW[dataset_name]
    raw_path.parent.mkdir(parents=True, exist_ok=True)
    if not raw_path.exists():
        print(f"[{dataset_name}] Fetching {codes} from World Bank API (source {db})...")
        wb.data.DataFrame(codes, time=years, db=db, skipBlanks=True, columns="series").reset_index().to_csv(raw_path, index=False)
    return raw_path


def download_wdi() -> Path:
    return download_world_bank("WDI", range(2000, 2025), db=2)


# World Bank source 3 (Worldwide Governance Indicators); the old GE.EST-style codes were archived
def download_wgi() -> Path:
    return download_world_bank("WGI", range(2000, 2026), db=3)





# === LECZ ===
# NASA CMR collection of LECZ Urban-Rural Population and Land Area Estimates v3 (SEDAC)
LECZ_COLLECTION = "C3540930157-ESDIS"


def download_lecz() -> list[Path]:
    """LECZ v3 low elevation coastal zones on MERIT-DEM (MacManus et al. 2021) through NASA Earthdata (earthaccess, the token in
    secrets/earthdata_key.json); its global grid (9 arc-seconds; 5 = contiguous 0-5 m, 10 = 5-10 m, 31 = other land, empty = sea) and world
    file extracted to datasets/raw/lecz/ as published, for an Earth Engine asset."""
    import earthaccess
    import zipfile
    raw_dir, folder = BASE_DIR / "datasets" / "raw" / "lecz", BASE_DIR / "datasets" / "lecz"
    raw_dir.mkdir(parents=True, exist_ok=True)
    folder.mkdir(parents=True, exist_ok=True)
    granules = [g for g in earthaccess.search_data(concept_id=LECZ_COLLECTION) if "geotiff" in g["umm"]["GranuleUR"]]
    assert len(granules) == 1, [g["umm"]["GranuleUR"] for g in granules]
    raw_zip = raw_dir / granules[0]["umm"]["GranuleUR"]
    if not raw_zip.exists():
        os.environ["EARTHDATA_TOKEN"] = json.loads((BASE_DIR / "secrets" / "earthdata_key.json").read_text())["key"]
        earthaccess.login(strategy="environment")
        earthaccess.download(granules, local_path=str(raw_dir))
    with zipfile.ZipFile(raw_zip) as z:
        for n in [n for n in z.namelist() if n.startswith("lecz_v3_spatial_data/data/merit_leczs.t")]:
            (folder / Path(n).name).write_bytes(z.read(n))
    assert (folder / "merit_leczs.tif").stat().st_size > 100e6
    return sorted(folder.iterdir())


def download_lecz_tables() -> Path:
    """LECZ v3's workbook of people and land area per country, zone (0-5 m, 5-10 m, the rest) and year (1990, 2000, 2015) for each
    elevation, population and urban source (MacManus et al. 2021), its zip as published, through NASA Earthdata."""
    import earthaccess
    raw_zip = RAW["LECZ"]
    raw_zip.parent.mkdir(parents=True, exist_ok=True)
    granules = [g for g in earthaccess.search_data(concept_id=LECZ_COLLECTION) if "xlsm" in g["umm"]["GranuleUR"]]
    assert len(granules) == 1 and granules[0]["umm"]["GranuleUR"] == raw_zip.name, [g["umm"]["GranuleUR"] for g in granules]
    if not raw_zip.exists():
        os.environ["EARTHDATA_TOKEN"] = json.loads((BASE_DIR / "secrets" / "earthdata_key.json").read_text())["key"]
        earthaccess.login(strategy="environment")
        earthaccess.download(granules, local_path=str(raw_zip.parent))
    assert raw_zip.stat().st_size > 70e6, f"{raw_zip} is truncated: delete it and rerun"
    return raw_zip


# === Wikidata === (the knowledge graph's links out: each ISO 3166 alpha-3 code to its Wikidata item)
WIKIDATA_SPARQL = "https://query.wikidata.org/sparql"
WIKIDATA_QUERY = "SELECT ?item ?iso3 WHERE { ?item wdt:P298 ?iso3 }"


def download_wikidata_countries() -> Path:
    """Wikidata's items with an ISO 3166-1 alpha-3 code (property P298), as iso3 -> item."""
    raw_path = RAW["Wikidata"]
    raw_path.parent.mkdir(parents=True, exist_ok=True)
    if not raw_path.exists():
        print("[Wikidata] Downloading...")
        r = requests.get(WIKIDATA_SPARQL, params={"query": WIKIDATA_QUERY, "format": "json"}, timeout=120,
                         headers={"User-Agent": "storm-disaster-database/1.0 (research; github_dataset_storms)"})
        r.raise_for_status()
        rows = [(b["iso3"]["value"], b["item"]["value"]) for b in r.json()["results"]["bindings"]]
        pd.DataFrame(rows, columns=["iso3", "wikidata"]).drop_duplicates("iso3").sort_values("iso3").to_csv(raw_path, index=False)
    return raw_path


# === Geo-Disasters ===


GEODISASTERS_ZENODO_ID = "15487667"

def download_geodisasters() -> list[Path]:
    """Geo-Disasters' two GeoPackages from Zenodo: the units (subnational) and their dissolve per record (national)."""
    raw_dir = RAW["Geo-Disasters"]
    raw_dir.mkdir(parents=True, exist_ok=True)
    files = {f["key"]: f for f in requests.get(f"https://zenodo.org/api/records/{GEODISASTERS_ZENODO_ID}", timeout=30).json().get("files", [])}
    paths = []
    for name in ("disaster_subnational_90_23.gpkg", "disaster_national_90_23.gpkg"):
        path = raw_dir / name
        if not path.exists():
            print(f"[Geo-Disasters] Downloading {name} ({files[name].get('size', 0) / 1e6:.1f} MB)...")
            with requests.get(files[name]["links"]["self"], stream=True, timeout=600) as r, open(path, "wb") as f:
                r.raise_for_status()
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
        paths.append(path)
    return paths


# IBTrACS v04r01 tracks (Knapp et al. 2010) for CLIMADA, which matches tracks by Eberenz et al. (2021)'s rule; Natural Earth's countries for its centroids and coast
IBTRACS_URL = "https://www.ncei.noaa.gov/data/international-best-track-archive-for-climate-stewardship-ibtracs/v04r01/access/netcdf/IBTrACS.since1980.v04r01.nc"
COUNTRIES_URL = "https://naciscdn.org/naturalearth/10m/cultural/ne_10m_admin_0_countries.zip"
# Eberenz et al. (2021)'s own EM-DAT to IBTrACS assignments (CLIMADA's climada_papers repository), to compare our matches with
EBERENZ_URL = "https://raw.githubusercontent.com/CLIMADA-project/climada_papers/main/202005_tropical_cyclone_calibration/data/202002_TC_event_assignment.csv"


def download_file(url: str, path: Path) -> Path:
    """One file streamed to path, through a .part file; a cached file is not downloaded again."""
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        print(f"[download] {url}")
        partial = path.with_suffix(path.suffix + ".part")
        with requests.get(url, stream=True, timeout=600) as r, open(partial, "wb") as f:
            r.raise_for_status()
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
        partial.replace(path)
    return path


README = Path(__file__).parent / "README.md"

# (name, download): each returns its raw file; cached files are not downloaded again
STEPS = [
    ("HDI", download_hdi),
    ("WDI", download_wdi),
    ("WGI", download_wgi),
    ("EM-DAT", check_emdat),
    ("Geo-Disasters", download_geodisasters),
    ("LECZ", download_lecz),
    ("LECZ tables", download_lecz_tables),
    ("Wikidata", download_wikidata_countries),
    ("IBTrACS", lambda: download_file(IBTRACS_URL, RAW["IBTrACS"])),
    ("Natural Earth", lambda: download_file(COUNTRIES_URL, RAW["Countries"])),
    ("Eberenz et al.", lambda: download_file(EBERENZ_URL, RAW["Eberenz"])),
]


LOG_DIR = Path(__file__).parent.parent / "logs"


class Tee:
    """Write to the console and the log file at once."""

    def __init__(self, *streams):
        self.streams = streams

    def write(self, data):
        for s in self.streams:
            s.write(data)
            s.flush()

    def flush(self):
        for s in self.streams:
            s.flush()


def notify(msg: str):
    """Print notification with timestamp."""
    ts = datetime.now().strftime("%H:%M:%S")
    print(f"\n{'='*60}")
    print(f"[{ts}] {msg}")
    print('='*60)


def main():
    LOG_DIR.mkdir(exist_ok=True)
    log_path = LOG_DIR / f"run1_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
    log_file = open(log_path, "w", encoding="utf-8")
    sys.stdout, sys.stderr = Tee(sys.__stdout__, log_file), Tee(sys.__stderr__, log_file)
    print(f"[LOG] Writing to {log_path}")
    print(f"\nStarted: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} \n Steps: {[n for n, _ in STEPS]}")

    results = []
    for name, step in STEPS:
        notify(f"DOWNLOADING: {name}")
        try:
            out = step()
            results.append({"name": name, "out": f"{len(out):,} rows" if hasattr(out, "columns") else "done", "error": None})
        except KeyboardInterrupt:
            print("\n\n[ABORT] Interrupted by user")
            break
        except Exception as e:
            results.append({"name": name, "out": None, "error": f"{type(e).__name__}: {e}"})
            print(f"\n[ERROR] {name} failed: {type(e).__name__}: {e}")
            traceback.print_exc()

    ok = [r["name"] for r in results if not r["error"]]
    fail = [r["name"] for r in results if r["error"]]
    print(f"\n[DONE] {len(ok)}/{len(results)} OK" + (f" | FAILED: {', '.join(fail)}" if fail else ""))
    for r in results:
        print(f"  {r['name']:14s} {r['out'] or '-'}  {r['error'] or ''}")
    if fail:
        print(f"\nGet these by hand (website, link, file name, where to save): {README} -> Manual Downloads; then rerun run1_download_datasets.py")
    print(f"\n[LOG] Full output and tracebacks: {log_path}")

    if fail:
        sys.exit(1)


if __name__ == "__main__":
    main()
