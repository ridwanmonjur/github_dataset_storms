# Pipeline

Run in this order, four scripts for the six steps of the paper's workflow figure; each step writes CSVs, and only step 4 builds the database and the knowledge graph.

| Steps | Script | Output |
|------|--------|--------|
| 1 Download | `run1_download_datasets.py` (raw files only) | `datasets/raw/<source>/` |
| 2 Clean, 3 Link | `run2_clean_link.py` | `datasets/clean/<source>.csv`; `datasets/clean/geodisasters_areas.gpkg`; `datasets/linked/event_points.csv` (each storm × country's coordinate, area source and quality); `cascades.csv`, then EM-DAT cut to the storms and their cascade partners, Geo-Disasters to the storms' units (`linked/emdat.csv`, `linked/geodisasters.csv`) |
| 4 Extract | `run3_extract_measures.py` (needs `secrets/gee_key.json` and `secrets/cds_key.json`; resumable) | each Geo-Disasters unit of a record on its own: `datasets/linked/unit_gtsm_read.csv` (storm surge), then `unit_gee_read.csv` (Earth Engine, deadliest first, 4 rows at a time: raw layers, footprints, area vulnerability, the IBTrACS best track), merged into `unit_features.csv`; then each record's hazard agreement and area grade into `event_points.csv` |
| 5 Build, 6 Validate | `run4_build_outputs.py` | `datasets/outputs/storms.sqlite` (keys of `docs/schema.yaml` checked); `datasets/outputs/storms.ttl.gz` (RDF) with its vocabulary and SHACL shapes; the release without EM-DAT (`datasets/outputs/release/`) |

`constants.py` holds only the paths and constants several scripts share.

```bash
python run1_download_datasets.py                       # every raw file; cached ones are reused, so a rerun is quick
python run2_clean_link.py                              # the cleans, event areas, cascades
python run3_extract_measures.py                        # GTSM and Earth Engine per unit, then each record's agreement (about a day)
python run4_build_outputs.py                           # SQLite, knowledge graph, release, validation
```

`run1` and `run2` write `logs/run<n>_<timestamp>.log` and end with a table of each step's status; failed downloads are listed with a pointer to this README. `run2` cleans EM-DAT first: the indicators keep only its storm country-years, and Geo-Disasters' units are checked against their record's country; it then finds the cascades in the whole of EM-DAT and Geo-Disasters before cutting both to the storms and their cascade partners.

## Rebuild

Get the EM-DAT export from the author (its licence forbids publishing it) as `datasets/emdat_raw/emdat_raw.xlsx`, then run `run1`–`run4`. Every source is saved raw in `datasets/raw/<source>/` and reused, so a rerun reads the same files. Most sources serve only their current edition (World Bank), so deleting a raw file and downloading it again can change the data.

## What the Clean Does

Each dataset has one entry in `run2_clean_link.SPECS`; `clean__emdat_hdi_wdi_wgi_geodisasters_lecz__to_csv()` applies it and writes it.

- **Columns:** only the columns the database uses are kept, renamed (`DisNo.` → `disasterno`, `ISO` → `iso3`, `Start Day` → `start_day`, World Bank codes → indicator names). Missing raw columns fail with an assertion.
- **Types:** numbers coerced (a blank stays null, never 0), dates parsed with the timezone dropped, `year` taken from any form (`2013`, `YR2013`, a date).
- **Signs and units:** counts and amounts are made positive (|x|); EM-DAT damage is converted from '000 US$ to US$.
- **Ids:** EM-DAT ids lose the country suffix; GLIDE codes are pulled out of EM-DAT `External IDs`.
- **Grids:** HDI, WDI and WGI are expanded to every country-year (2000–2023).
- **Storms:** EM-DAT's 11 storm subtypes get `hazard = storm` (`constants.HAZARDS`; coastal floods, EM-DAT type Flood, do not); every other disaster has none.
- **Source-specific:** HDI wide → long; Geo-Disasters exact duplicates dropped, country codes mapped to EM-DAT's (SRB / MNE → SCG, SSD → SDN, HKG → CHN, ESP → SPI, PRT → AZO, IND → PAK for Kashmir) and units outside their event's countries dropped.

## Datasets

| Name | Source | How |
|------|--------|-----|
| EM-DAT | CRED | **Manual** |
| Geo-Disasters | Zenodo record 15487667 | Scripted (Zenodo API) |
| IBTrACS v04r01 (CSV and NetCDF) | NOAA NCEI | Scripted (download) |
| HDI | UNDP | Scripted (CSV) |
| WDI | World Bank | Scripted (`wbgapi`; the codes come from `SPECS`) |
| WGI | World Bank | Scripted (`wbgapi`, source 3, `GOV_WGI_*` codes from `SPECS`) |
| LECZ v3 | NASA Earthdata (CIESIN) | Scripted (`earthaccess`, token in `secrets/earthdata_key.json`) |
| Wikidata countries | Wikidata SPARQL (ISO 3166 alpha-3, P298) | Scripted (one query); the knowledge graph's links out |
| ERA5, ERA5-Land, GPWv4, GHSL, SRTM, ESA WorldCover, GPM IMERG, PERSIANN-CDR | Google Earth Engine | read in `run4`, not downloaded: only the numbers per storm × country come back |
| GTSM v3 reanalysis | Copernicus CDS | Scripted in `run4` (one request per variable and year, cached as month files in `datasets/gtsm_raw/`) |

## Manual Downloads

Put each file in the folder shown and keep the stated format.

| Dataset | Website | Link to click | File | Save to |
|---------|---------|---------------|------|---------|
| EM-DAT | https://public.emdat.be (free registration) | Access Data → Natural disasters, all countries, 2000 to 2023 → Download | `public_emdat_<date>.xlsx` | `datasets/emdat_raw/emdat_raw.xlsx` (rename to this) |

## If a Scripted Download Fails

Each scripted dataset reuses its raw file if one is present, so you can download it by hand and rerun. Delete the raw file to force a fresh download.

| Dataset | Website | Link to click | File | Save to |
|---------|---------|---------------|------|---------|
| HDI | https://hdr.undp.org/data-center/documentation-and-downloads | All composite indices and components time series, CSV | `HDR25_Composite_indices_complete_time_series.csv` | `datasets/hdi_raw/composite_hdi.csv` (rename to this) |
| Geo-Disasters | https://zenodo.org/records/15487667 | Files → `disaster_subnational_90_23.gpkg` → Download | `disaster_subnational_90_23.gpkg` | `datasets/geodisasters_raw/` |
| WDI, WGI | https://data.worldbank.org | API only (`wbgapi`) | — | Check the internet connection or World Bank API status |
