"""Clean every raw dataset into datasets/clean/, then link them to EM-DAT's storms: event areas, best tracks (Eberenz et al. 2021 with CLIMADA), cascades
(notes.txt). Run after run1: python run2_clean_link.py"""

import re
from difflib import SequenceMatcher
from functools import partial
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pycountry

from constants import AREAS, BASE_DIR, CASCADE_TYPES, EVENT_POINTS, HAZARDS, ISO_TO_EMDAT, LAG_DAYS, LOG_DIR
from run1_download_datasets import EMDAT_RAW_FILE, RAW, WORLD_BANK_CODES

EMDAT_OUTCOMES = ["deaths", "injured", "affected", "homeless", "total_affected", "total_damage_usd"]
# EM-DAT's impacts (EMDAT_OUTCOMES and the damages and costs) and the responses to them: never predictors, and EM-DAT stays out of the release
# EM-DAT's amounts, in '000 US$
EMDAT_AMOUNTS = ["aid_contribution_usd", "reconstruction_costs_usd", "reconstruction_costs_adjusted_usd", "insured_damage_usd", "insured_damage_adjusted_usd",
                 "total_damage_usd", "total_damage_adjusted_usd"]
# LECZ v3's sheets: people from four population grids, GPWv4 land area; its zone and urban-class codes
LECZ_SHEETS = {"ghspop": "pop_ghspop", "gpw411": "pop_gpw", "landscan": "pop_landscan", "worldpop": "pop_worldpop", "landarea": "land_km2"}
LECZ_FIELDS = list(LECZ_SHEETS.values())
LECZ_ZONES, LECZ_URBAN = {5: "0_5m", 10: "5_10m", 11: "rest"}, {0: "all", 1: "rural", 2: "quasi_urban", 3: "urban"}
# One spec per dataset: columns kept and renamed, types, date column, row minimum (notes.txt)
SPECS = {
    # HDI, GDP per capita, population and WGI government effectiveness (notes.txt)
    "HDI": dict(name="hdi", dated_by="year", numeric=["hdi"], columns={"iso3": "iso3", "year": "year", "hdi": "hdi"}),
    "WDI": dict(name="wdi", dated_by="year", numeric=["gdp_per_capita", "population", "pop_below_5m_pct"],
                columns={"economy": "iso3", "time": "year", WORLD_BANK_CODES["WDI"][0]: "gdp_per_capita", WORLD_BANK_CODES["WDI"][2]: "population",
                         WORLD_BANK_CODES["WDI"][3]: "pop_below_5m_pct"}),
    "WGI": dict(name="wgi", dated_by="year", numeric=["wgi_gov_effectiveness"],
                columns={"economy": "iso3", "time": "year", WORLD_BANK_CODES["WGI"][1]: "wgi_gov_effectiveness"}),
    # LECZ v3 (MacManus et al. 2021): people and land per country, year (1990, 2000, 2015), elevation model, urban source and class, and zone
    "LECZ": dict(name="lecz", dated_by="year", numeric=LECZ_FIELDS, nonnegative=LECZ_FIELDS, min_rows=90000,
                 columns={"iso3": "iso3", "year": "year", "elevation_source": "elevation_source", "urban_source": "urban_source", "urban_class": "urban_class",
                                 "zone": "zone", **{field: field for field in LECZ_FIELDS}}),
    # geocoding_q: unit quality flag 1-4 (Teber et al. 2025; notes.txt)
    "Geo-Disasters": dict(name="geodisasters", numeric=["adm1_code", "adm2_code", "geocoding_q"], min_rows=10000,
                          columns={"DisNo.": "disasterno", "ISO": "iso3", "admin_level": "admin_level", "ADM1_CODE": "adm1_code",
                                   "ADM1_NAME": "adm1_name", "ADM2_CODE": "adm2_code", "ADM2_NAME": "adm2_name",
                                   "geocoding_q": "geocoding_q"}),
    "EM-DAT": dict(name="emdat", numeric=[*EMDAT_OUTCOMES[:-1], *EMDAT_AMOUNTS, "magnitude", "cpi", "lat", "lon", "start_month", "start_day", "end_year",
                            "end_month", "end_day"],
                   nonnegative=[*EMDAT_OUTCOMES[:-1], *EMDAT_AMOUNTS], dated_by="year", min_rows=5000,
                   # Every column of EM-DAT's export, in snake case, but its lists of administrative units (Geo-Disasters is the source of location)
                   columns={"DisNo.": "disasterno", "ISO": "iso3", "Country": "country_name", "Event Name": "event_name", "Historic": "historic",
                            "Classification Key": "classification_key", "Disaster Group": "disaster_group", "Disaster Subgroup": "disaster_subgroup",
                            "Disaster Type": "disaster_type", "Disaster Subtype": "disaster_subtype", "Subregion": "subregion", "Region": "region",
                            "Associated Types": "associated_types", "External IDs": "external_ids", "Origin": "origin",
                            "OFDA/BHA Response": "ofda_bha_response", "Appeal": "appeal", "Declaration": "declaration",
                            "AID Contribution ('000 US$)": "aid_contribution_usd", "Magnitude": "magnitude", "Magnitude Scale": "magnitude_scale",
                            "River Basin": "river_basin", "Location": "location",
                            "Latitude": "lat", "Longitude": "lon", "Start Year": "year", "Start Month": "start_month", "Start Day": "start_day",
                            "End Year": "end_year", "End Month": "end_month", "End Day": "end_day",
                            "Total Deaths": "deaths", "No. Injured": "injured", "No. Affected": "affected", "No. Homeless": "homeless",
                            "Total Affected": "total_affected",
                            "Reconstruction Costs ('000 US$)": "reconstruction_costs_usd", "Reconstruction Costs, Adjusted ('000 US$)": "reconstruction_costs_adjusted_usd",
                            "Insured Damage ('000 US$)": "insured_damage_usd", "Insured Damage, Adjusted ('000 US$)": "insured_damage_adjusted_usd",
                            "Total Damage ('000 US$)": "total_damage_usd", "Total Damage, Adjusted ('000 US$)": "total_damage_adjusted_usd", "CPI": "cpi",
                            "Entry Date": "entry_date", "Last Update": "last_update"}),
}
# 2000-2023, the statistics repo's years (2026-12-30): later years lack extracts, and EM-DAT still revises
FIRST_YEAR, LAST_YEAR = 2000, 2023
CLEAN = BASE_DIR / "datasets" / "clean"
LINKED = BASE_DIR / "datasets" / "linked"
# Cascades (Jaeger et al. 2025): same-country areas overlapping this much, starts within LAG_DAYS
OVERLAP_MIN = 0.5
# Each cyclone-type record's IBTrACS track by Eberenz et al. (2021)'s rule with CLIMADA: the subtypes matched (tornadoes and European windstorms never
# are), the day windows (dt1, dt2) tried in turn, a track assigned when it is alone in both, and the columns written to event_points
TRACK_SUBTYPES = ["Tropical cyclone", "Storm surge", "Storm (General)"]
TRACK_LEVELS = [(10, 50), (15, 50), (25, 50), (10, 25), (15, 25)]
TRACK_FIELDS = ["track_sid", "track_name", "track_level", "track_method", "track_confidence", "raw__climada__holland_wind__knots__max"]
# The records the rule leaves without a track: the IBTrACS storm EM-DAT names that passed within NAME_KM of the event area (Eberenz et al. assigned theirs by hand)
NAME_KM = 500
# Our hand checks over both (the statistics repo's, each with its reason; an empty track_sid: no track)
HAND_TRACKS = Path(__file__).parent / "hand" / "ibtracs_tracks.csv"



def clean__emdat_hdi_wdi_wgi_geodisasters_lecz__to_csv(dataset_name: str) -> pd.DataFrame:
    """Clean one raw dataset (HDI, WDI, WGI, EM-DAT, Geo-Disasters, LECZ); CSV written."""
    dataset_spec = SPECS[dataset_name]
    # Already cleaned with every column of its spec (and, for Geo-Disasters, its areas and points): kept, not cleaned again
    output = BASE_DIR / "datasets" / "clean" / f"{dataset_spec['name']}.csv"
    if (output.exists() and all(side.exists() for side in ([AREAS, EVENT_POINTS] if dataset_name == "Geo-Disasters" else []))
            and set(dataset_spec["columns"].values()) <= set(pd.read_csv(output, nrows=0).columns)):
        print(f"[{dataset_name}] {output.name} already has every column: kept")
        return pd.read_csv(output, low_memory=False)
    path = EMDAT_RAW_FILE if dataset_name == "EM-DAT" else RAW[dataset_name]
    assert path.exists(), f"[{dataset_name}] {path} not found: run run1 (EM-DAT: manual download, see dataset_exp/README.md)"
    if dataset_name == "Geo-Disasters":
        dataset = gpd.read_file(path / "disaster_subnational_90_23.gpkg")
        geometry = dataset.geometry
    elif dataset_name == "EM-DAT":
        dataset = pd.read_excel(path, engine="openpyxl")
    elif dataset_name == "HDI":
        dataset = pd.read_csv(path, encoding="latin-1", low_memory=False)
    elif dataset_name == "LECZ":
        import zipfile
        from io import BytesIO
        with zipfile.ZipFile(path) as archive:
            workbook = archive.read("lecz_v3/data/lecz-v3.xlsm")
        # Every published variant: 4 elevation models x 5 urban sources (ELEVATION: no urban split) x urban class x zone; WorldPop and LandScan from 2000
        keys = ["ISO3", "LECZSOURCE", "LECZCODE", "URSOURCE", "URCODE", "year"]
        sheets = pd.read_excel(BytesIO(workbook), sheet_name=list(LECZ_SHEETS), usecols=[*keys, "value"])
        dataset = pd.concat([sheet.set_index(keys)["value"].rename(LECZ_SHEETS[name]) for name, sheet in sheets.items()], axis=1).reset_index().rename(columns={
            "ISO3": "iso3", "LECZSOURCE": "elevation_source", "URSOURCE": "urban_source"})
        dataset["zone"], dataset["urban_class"] = dataset.pop("LECZCODE").map(LECZ_ZONES), dataset.pop("URCODE").map(LECZ_URBAN)
    else:
        dataset = pd.read_csv(path)
    print(f"[{dataset_name}] Raw rows: {len(dataset):,}")
    dataset = dataset.copy()
    dataset.columns = dataset.columns.astype(str).str.strip()
    if dataset_name == "HDI":
        # hdi_1990 ... hdi_2023 -> year, hdi
        dataset = dataset.melt(id_vars="iso3", value_vars=dataset.filter(regex=r"^hdi_\d{4}$").columns, var_name="year", value_name="hdi")
    missing = [raw_column for raw_column in dataset_spec["columns"] if raw_column not in dataset.columns]
    assert not missing, f"[{dataset_name}] Columns missing from the raw data: {missing}"
    dataset = dataset[list(dataset_spec["columns"])].rename(columns=dataset_spec["columns"])
    for column_name in dataset_spec.get("dates", []):
        dataset[column_name] = pd.to_datetime(dataset[column_name], errors="coerce", utc=True).dt.tz_localize(None)
    if dataset_name != "Geo-Disasters":
        # year in any form: 2013, YR2013, a date
        dataset["year"] = pd.to_numeric(dataset["year"].astype(str).str.extract(r"(\d{4})")[0], errors="coerce")
    dataset["iso3"] = dataset["iso3"].astype("string").str.strip().str.upper().replace("", pd.NA)
    if dataset_name != "Geo-Disasters":
        dataset = dataset.dropna(subset=["iso3", "year"])
    for column_name in dataset_spec["numeric"]:
        dataset[column_name] = pd.to_numeric(dataset[column_name], errors="coerce")
    for column_name in dataset_spec.get("nonnegative", []):
        if (dataset[column_name] < 0).any():
            print(f"[{dataset_name}] {column_name}: {(dataset[column_name] < 0).sum()} negative values -> absolute")
        dataset[column_name] = dataset[column_name].abs()
    if dataset_name == "EM-DAT":
        # '000 US$ -> US$
        dataset[EMDAT_AMOUNTS] = dataset[EMDAT_AMOUNTS] * 1000
    if dataset_name == "Geo-Disasters":
        # The country is EM-DAT's, from the record id (Geo-Disasters' ISO: Krasnodar as UKR, Tristan da Cunha empty); a unit coded as another
        # country, not an EM-DAT historical / territory code of it (IND in GAUL: Pakistani Kashmir), is a geocoding error and dropped
        record_iso3 = dataset["disasterno"].astype(str).str.strip().str[-3:]
        kept = dataset["iso3"].isna() | dataset["iso3"].eq(record_iso3) | dataset["iso3"].map(ISO_TO_EMDAT).eq(record_iso3)
        # Records that lost a unit: their area is dissolved again from the kept units, below
        lost = set(zip(dataset.loc[~kept, "disasterno"].astype(str).str.strip().str[:-4], record_iso3[~kept]))
        print(f"[Geo-Disasters] {(~kept).sum()} units coded as another country than their record's dropped; "
              f"{(kept & dataset['iso3'].ne(record_iso3)).sum()} recoded to their record's")
        dataset = dataset[kept].assign(iso3=record_iso3[kept])
    if dataset_name in ("EM-DAT", "Geo-Disasters"):
        dataset["disasterno"] = dataset["disasterno"].astype(str).str.strip().str.replace(r"-[A-Z]{3}$", "", regex=True)
    if dataset_name == "EM-DAT":
        GLIDE_PATTERN = r"([A-Z]{2}-\d{4}-\d{6})"
        glide = dataset["external_ids"].str.findall(GLIDE_PATTERN).str.join("|")
        dataset["glide"] = glide.where(glide != "")
    if dataset_name != "Geo-Disasters":
        # Geo-Disasters is dated by its EM-DAT event, below
        date_values = dataset[dataset_spec["dated_by"]]
        year = date_values.dt.year if pd.api.types.is_datetime64_any_dtype(date_values) else date_values
        inside = year.between(FIRST_YEAR, LAST_YEAR)
        print(f"[{dataset_name}] {(~inside).sum():,} rows dated outside {FIRST_YEAR}-{LAST_YEAR} by {dataset_spec['dated_by']} dropped")
        dataset = dataset[inside]
        years = ["year", "end_year"] if dataset_name == "EM-DAT" else ["year"]
        dataset[years] = dataset[years].astype(int)
    if dataset_name in ("HDI", "WDI", "WGI"):
        # World Bank and HDI aggregates, and small territories
        EXCLUDE_CODES = ['AFE', 'AFW', 'ARB', 'CEB', 'CSS', 'EAP', 'EAR', 'EAS', 'ECA', 'ECS',
            'EMU', 'EUU', 'FCS', 'HIC', 'HPC', 'IBD', 'IBT', 'IDA', 'IDB', 'IDX', 'INX', 'LAC',
            'LCN', 'LDC', 'LIC', 'LMC', 'LMY', 'LTE', 'MEA', 'MIC', 'MNA', 'NAC', 'OED', 'OSS',
            'PRE', 'PSS', 'PST', 'SAS', 'SSA', 'SSF', 'SST', 'TEA', 'TEC', 'TLA', 'TMN',
            'TSA', 'TSS', 'UMC', 'WLD', 'ABW', 'AND', 'ASM', 'BMU', 'CHI', 'CUW', 'CYM', 'FRO',
            'GIB', 'GRL', 'GUM', 'IMN', 'LIE', 'MAC', 'MAF', 'MCO', 'MNP', 'NCL', 'PYF', 'SMR',
            'SXM', 'TCA', 'VGB', 'VIR', 'FCV', 'ZZA.VHHD', 'ZZB.HHD', 'ZZC.MHD', 'ZZD.LHD', 'ZZE.AS',
            'ZZF.EAP', 'ZZG.ECA', 'ZZH.LAC', 'ZZI.SA', 'ZZJ.SSA', 'ZZK.WORLD']
        # Indicators: every EM-DAT storm country-year, aggregates removed
        country_codes = ({country.alpha_3 for country in pycountry.countries} | set(dataset["iso3"])) - set(EXCLUDE_CODES)
        emdat = pd.read_csv(BASE_DIR / "datasets" / "clean" / "emdat.csv", usecols=["iso3", "year", "hazard"])
        storm_years = emdat.loc[emdat["hazard"].notna() & emdat["iso3"].isin(country_codes), ["iso3", "year"]].drop_duplicates().sort_values(["iso3", "year"])
        dataset = storm_years.merge(dataset.drop_duplicates(["iso3", "year"], keep="last"), on=["iso3", "year"], how="left")

    if dataset_name == "EM-DAT":
        dataset["hazard"] = dataset["disaster_subtype"].map(HAZARDS)
        # Only storms and records that may cascade with one: same country, starts within LAG_DAYS
        records = dataset[dataset["hazard"].notna() | dataset["disaster_type"].isin(CASCADE_TYPES)].copy()
        # Earliest possible start (no day: the 1st, as Jaeger et al.)
        month_start = pd.to_datetime(dict(year=records["year"], month=records["start_month"], day=1), errors="coerce")
        month_end = month_start + pd.offsets.MonthEnd(0)
        start_lo = month_start + pd.to_timedelta(pd.to_numeric(records["start_day"]).fillna(1) - 1, unit="D")
        records["start"] = start_lo.where(start_lo <= month_end, month_end)
        storm_recs = records[records["hazard"].notna()]
        storm_pairs = storm_recs[["iso3", "start"]].merge(records[["disasterno", "iso3", "start"]], on="iso3", suffixes=("_storm", ""))
        within_lag = (storm_pairs["start"] - storm_pairs["start_storm"]).abs() <= pd.Timedelta(days=LAG_DAYS)
        candidates = pd.MultiIndex.from_frame(pd.concat([storm_recs[["disasterno", "iso3"]], storm_pairs.loc[within_lag, ["disasterno", "iso3"]]]).drop_duplicates())
        print(f"[EM-DAT] {len(dataset):,} rows -> {len(candidates):,} storms and possible cascade partners")
        dataset = dataset[pd.MultiIndex.from_frame(dataset[["disasterno", "iso3"]]).isin(candidates)]
    elif dataset_name == "Geo-Disasters":
        # Point inside the largest part, geodesic area: centroids fall at sea, date line wraps
        from pyproj import Geod
        from shapely.geometry.polygon import orient
        from shapely.ops import transform
        geometry = (geometry.set_crs(epsg=4326) if geometry.crs is None else geometry.to_crs(epsg=4326)).loc[dataset.index]
        parts = geometry.explode(index_parts=True)
        wraps = (parts.bounds["maxx"] - parts.bounds["minx"]) > 180
        parts[wraps] = parts[wraps].apply(lambda polygon: transform(lambda longitudes, latitudes: (np.where(longitudes < 0, longitudes + 360, longitudes), latitudes), polygon))
        geodesic = Geod(ellps="WGS84")
        part_areas = parts.apply(lambda polygon: geodesic.geometry_area_perimeter(orient(polygon))[0] / 1e6)
        largest_part_point = parts.loc[part_areas.groupby(level=0).idxmax()].representative_point().droplevel(1).reindex(dataset.index)
        dataset = dataset.assign(lat=largest_part_point.y, lon=((largest_part_point.x + 180) % 360) - 180, area_km2=part_areas.groupby(level=0).sum().round(1).reindex(dataset.index))
        dataset = dataset[["disasterno", "iso3", "admin_level", "adm1_code", "adm1_name", "adm2_code", "adm2_name", "lat", "lon", "area_km2", "geocoding_q"]]
        # Dated by EM-DAT year, else id year; countries mapped to EM-DAT's
        dataset = dataset.drop_duplicates()
        emdat = pd.read_csv(BASE_DIR / "datasets" / "clean" / "emdat.csv", low_memory=False)
        year = dataset["disasterno"].map(emdat.drop_duplicates("disasterno").set_index("disasterno")["year"]).fillna(dataset["disasterno"].str[:4].astype(int))
        inside = year.between(FIRST_YEAR, LAST_YEAR)
        print(f"[Geo-Disasters] {(~inside).sum():,} units dated outside {FIRST_YEAR}-{LAST_YEAR} dropped")
        dataset = dataset[inside]
        # Only units of EM-DAT's kept rows (storms, possible cascade partners); geocoding errors go too
        kept_pairs = set(zip(emdat["disasterno"], emdat["iso3"]))
        used = pd.Series([(disaster_number, country_code) in kept_pairs for disaster_number, country_code in zip(dataset["disasterno"], dataset["iso3"])], index=dataset.index)
        print(f"[Geo-Disasters] {used.sum():,} of {len(dataset):,} units belong to a "
              f"storm or a possible cascade partner")
        dataset = dataset[used].drop_duplicates()
        AREA_TOLERANCE_DEG = 0.01
        # One area per event x country: Geo-Disasters' own dissolve (its national file), dissolved again from the kept units only where a unit
        # was dropped; flagged by its worst unit (Teber et al. 2025) and its share of districts
        keys = ["disasterno", "iso3"]
        flags = dataset.assign(district_share=pd.to_numeric(dataset["admin_level"], errors="coerce").eq(2).astype(float)).groupby(keys).agg(
            geocoding_q=("geocoding_q", "max"), district_share=("district_share", "mean"))
        national = gpd.read_file(path / "disaster_national_90_23.gpkg", columns=["DisNo."])
        national = national.set_index(pd.MultiIndex.from_arrays([national["DisNo."].str.strip().str[:-4], national["DisNo."].str.strip().str[-3:]], names=keys)).geometry
        redone = gpd.GeoDataFrame(dataset[keys], geometry=geometry.loc[dataset.index], crs=4326)
        redone = redone[pd.MultiIndex.from_frame(dataset[keys]).isin(list(lost))].dissolve(keys).geometry
        shapes = pd.concat([national.set_crs(4326, allow_override=True).reindex(flags.index.difference(redone.index)), redone])
        areas = gpd.GeoDataFrame(flags.join(shapes.rename("geometry")), geometry="geometry", crs=4326)
        areas = areas[areas.geometry.notna()]
        areas["geometry"] = areas.geometry.simplify(AREA_TOLERANCE_DEG).make_valid()
        areas.reset_index().to_file(AREAS, driver="GPKG")
        print(f"[Geo-Disasters] {len(redone)} areas dissolved again after a dropped unit")
        print(f"[Geo-Disasters] {len(areas):,} event x country areas -> {AREAS.name}")
        # One coordinate per storm x country: largest unit, else EM-DAT's point, else none
        storms = emdat.loc[emdat["hazard"].notna(), ["disasterno", "iso3", "lat", "lon"]]
        largest = dataset.dropna(subset=["lat", "lon"]).sort_values("area_km2", ascending=False).drop_duplicates(["disasterno", "iso3"])
        points = storms.merge(largest[["disasterno", "iso3", "lat", "lon", "area_km2"]], on=["disasterno", "iso3"], how="left", suffixes=("_emdat", ""))
        unit = points["lat"].notna()
        points["lat"], points["lon"] = points["lat"].where(unit, points["lat_emdat"]), points["lon"].where(unit, points["lon_emdat"])
        largest_part_point = points["lat"].notna()
        points["coord_source"] = np.select([unit, largest_part_point], ["geodisasters", "emdat"], None)
        points["coord_anchor"] = np.select([unit, largest_part_point], ["largest_unit", "emdat_point"], None)
        points["coord_status"] = np.select([points["lat"].isna(), points["lat"] == 0], ["not_recorded", "zero"], "reported")
        points = points.rename(columns={"area_km2": "unit_area_km2"})
        EVENT_POINTS.parent.mkdir(parents=True, exist_ok=True)
        points[["disasterno", "iso3", "lat", "lon", "coord_source", "coord_anchor", "coord_status", "unit_area_km2"]].to_csv(EVENT_POINTS, index=False)
        print(f"[Geo-Disasters] {len(points):,} storm x country rows, coordinates {points['coord_anchor'].value_counts(dropna=False).to_dict()} "
              f"-> {EVENT_POINTS.name}")

    assert len(dataset) >= dataset_spec.get("min_rows", 1), f"[{dataset_name}] Too few rows: {len(dataset)}"
    folder = BASE_DIR / "datasets" / "clean"
    folder.mkdir(parents=True, exist_ok=True)
    dataset.to_csv(folder / f"{dataset_spec['name']}.csv", index=False)
    print(f"[{dataset_name}] Clean: {len(dataset):,} rows, columns {list(dataset.columns)} -> {folder / dataset_spec['name']}.csv")
    return dataset


def link__emdat_geodisasters__areas() -> pd.DataFrame:
    """Geo-Disasters event areas on EM-DAT storms: each storm x country's area source, quality and share of districts."""
    units = gpd.read_file(AREAS).set_index(["disasterno", "iso3"])
    single_side_units = units[units.bounds["maxx"] - units.bounds["minx"] <= 180]
    points = pd.read_csv(EVENT_POINTS)
    point_keys = pd.MultiIndex.from_frame(points[["disasterno", "iso3"]].astype(str))
    has_units = point_keys.isin(single_side_units.index)
    points["area_source"] = np.select([has_units, points["coord_source"].notna()], ["units", "point_buffer"], None)
    points["area_quality"] = pd.Series(single_side_units["geocoding_q"].reindex(point_keys).to_numpy()).where(has_units).astype("Int64")
    points["area_district_share"] = pd.Series(single_side_units["district_share"].reindex(point_keys).to_numpy()).where(has_units).round(3)
    points.to_csv(EVENT_POINTS, index=False)
    print(f"[AREAS] {points['area_source'].value_counts(dropna=False).to_dict()}")
    return points


def match__ibtracs_emdat__eberenz_tracks() -> pd.DataFrame:
    """Each cyclone-type storm x country's IBTrACS track by Eberenz et al. (2021), levels 1-5 with CLIMADA's wind fields: the tracks that began 0 to 49 days
    before EM-DAT's start and whose wind reached 17.5 m/s in the country, the one alone in both windows of the first level that has one; the rest by the
    storm EM-DAT names within NAME_KM; compared with Eberenz et al.'s own assignments -> EVENT_POINTS."""
    import shapely
    from climada.hazard import Centroids, TCTracks, TropCyclone
    keys = ["disasterno", "iso3"]
    emdat = pd.read_csv(CLEAN / "emdat.csv", usecols=[*keys, "disaster_subtype", "year", "start_month", "start_day"], low_memory=False)
    rows = emdat[emdat["disaster_subtype"].isin(TRACK_SUBTYPES)].drop_duplicates(keys)
    # A missing start day is the 1st (Eberenz, Jaeger)
    start_date = pd.to_datetime(dict(year=rows["year"], month=rows["start_month"], day=rows["start_day"].fillna(1)), errors="coerce")
    day_known = dict(zip(zip(rows["disasterno"], rows["iso3"]), rows["start_day"].notna()))
    tracks = TCTracks.from_ibtracs_netcdf(year_range=(FIRST_YEAR, LAST_YEAR + 1), estimate_missing=True, file_name=str(RAW["IBTrACS"]))
    tracks.equal_timestep(time_step_h=1)
    tracks_by_id = {track.sid: track for track in tracks.data}
    # Each track's first day (Eberenz et al. compare day ordinals)
    genesis_day = pd.Series({track_id: pd.Timestamp(track.time.values[0]).normalize() for track_id, track in tracks_by_id.items()})
    areas = gpd.read_file(AREAS).set_index(keys).geometry
    countries = gpd.read_file(RAW["Countries"])
    countries = countries.set_index(countries["ISO_A3"].where(countries["ISO_A3"] != "-99", countries["ADM0_A3"])).geometry
    # EM-DAT's historical and territory codes read as the country that holds them now
    country_of = lambda iso3: iso3 if iso3 in countries.index else next((code for code, emdat_code in ISO_TO_EMDAT.items() if emdat_code == iso3 and code in countries.index), None)
    # The coast: the outer edge of all countries' land (Eberenz et al.'s CLIMADA 1.4.1 measured to Natural Earth coastlines)
    coastline = countries.union_all().boundary
    table = pd.DataFrame(index=pd.MultiIndex.from_frame(rows[keys]), columns=[*TRACK_FIELDS, *[f"{field}_gap" for field in TRACK_FIELDS]], dtype=object)

    def grid__geodisasters_country__centroids(polygon) -> tuple:
        """Latitudes, longitudes and coast distances (m) every 300 arc-seconds in a Geo-Disasters area or country."""
        longitudes, latitudes = (axis.ravel() for axis in np.meshgrid(np.arange(polygon.bounds[0], polygon.bounds[2], 1 / 12) + 1 / 24,
                                                                       np.arange(polygon.bounds[1], polygon.bounds[3], 1 / 12) + 1 / 24))
        inside = shapely.contains_xy(polygon, longitudes, latitudes)
        latitudes, longitudes = (latitudes[inside], longitudes[inside]) if inside.any() else (
            np.array([polygon.representative_point().y]), np.array([polygon.representative_point().x]))
        # Distance to the coast in a projection centred on the polygon, the coastline simplified to 5 km
        centre = polygon.representative_point()
        projection = f"+proj=aeqd +lat_0={centre.y} +lon_0={centre.x} +units=m"
        min_lon, min_lat, max_lon, max_lat = polygon.bounds
        coast = gpd.GeoSeries([coastline.intersection(shapely.box(min_lon - 20, min_lat - 20, max_lon + 20, max_lat + 20))], crs=4326).to_crs(projection).iloc[0].simplify(5_000)
        return latitudes, longitudes, gpd.GeoSeries(gpd.points_from_xy(longitudes, latitudes), crs=4326).to_crs(projection).distance(coast).to_numpy()

    country_centroids, peak_wind_in_country, candidates = {}, {}, {}
    for key, start in zip(zip(rows["disasterno"], rows["iso3"]), start_date):
        country = country_of(key[1])
        if pd.isna(start) or country is None:
            table.loc[key, [f"{field}_gap" for field in TRACK_FIELDS]] = "no_event_date" if pd.isna(start) else "no_boundary"
            continue
        # Tracks that began 0 to 49 days before EM-DAT's start (CLIMADA's emdat_possible_hit, delta_t 50)
        days_before_start = (start.normalize() - genesis_day).dt.days
        track_ids = days_before_start[(days_before_start >= 0) & (days_before_start < max(TRACK_LEVELS[0]))].index
        # A track hits the country when its wind reaches 17.5 m/s at a centroid of the country (CLIMADA's hit_country_per_hazard)
        if country not in country_centroids:
            # Eberenz et al.'s centroids: the country's land within 1,500 km of the coast, between 70S and 70N
            latitudes, longitudes, coast_m = grid__geodisasters_country__centroids(countries[country])
            coastal = (np.abs(latitudes) <= 70) & (coast_m <= 1_500_000)
            country_centroids[country] = (latitudes[coastal], longitudes[coastal], coast_m[coastal]) if coastal.any() else (latitudes, longitudes, coast_m)
        new_tracks = [track_id for track_id in track_ids if (track_id, country) not in peak_wind_in_country]
        if new_tracks:
            latitudes, longitudes, coast_m = country_centroids[country]
            # CLIMADA's own rule then keeps the centroids within 1,000 km of the coast (max_dist_inland_km), reading dist_coast
            peak_winds = TropCyclone.from_tracks(TCTracks([tracks_by_id[track_id] for track_id in new_tracks]),
                                                 centroids=Centroids(lat=latitudes, lon=longitudes, dist_coast=coast_m)).intensity.max(axis=1).toarray().ravel()
            peak_wind_in_country.update({(track_id, country): wind for track_id, wind in zip(new_tracks, peak_winds)})
        hit_tracks = np.array([track_id for track_id in track_ids if peak_wind_in_country[(track_id, country)] > 0])
        candidates[key] = (country, hit_tracks, days_before_start[hit_tracks].to_numpy() if len(hit_tracks) else np.array([]))
        table.loc[key, [f"{field}_gap" for field in TRACK_FIELDS]] = "ambiguous_track" if len(hit_tracks) else "no_track_match"
    taken = set()
    for level, (first_window_days, second_window_days) in enumerate(TRACK_LEVELS, 1):
        for key, (country, hit_tracks, days_before) in candidates.items():
            if pd.notna(table.at[key, "track_sid"]):
                continue
            in_first, in_second = hit_tracks[days_before < first_window_days], hit_tracks[days_before < second_window_days]
            if len(in_first) == 1 and len(in_second) == 1 and in_first[0] == in_second[0] and (in_first[0], key[1]) not in taken:
                taken.add((in_first[0], key[1]))
                # The assigned track's strongest modelled wind over the event area (else the country), in knots
                latitudes, longitudes, coast_m = grid__geodisasters_country__centroids(areas[key]) if key in areas.index else country_centroids[country]
                area_wind = TropCyclone.from_tracks(TCTracks([tracks_by_id[in_first[0]]]), centroids=Centroids(lat=latitudes, lon=longitudes, dist_coast=coast_m)).intensity.max()
                table.loc[key, TRACK_FIELDS] = [in_first[0], tracks_by_id[in_first[0]].name, level,
                                                f"eberenz_level_{level}_{first_window_days}_{second_window_days}d" + ("" if day_known[key] else "_month"),
                                                "high" if level <= 3 else "medium", round(float(area_wind) * 1.944, 1)]
                table.loc[key, [f"{field}_gap" for field in TRACK_FIELDS]] = None
    # The rest by the storm EM-DAT names: the one track whose name, or a part of a compound name, is a word of EM-DAT's name (one letter off from five
    # letters), that passed within NAME_KM of the event area in the 50 days from EM-DAT's start
    words = lambda text: [word.replace("-", "") for word in re.split(r"[^A-Z0-9-]+", str(text).upper()) if word.strip("-")]
    same = lambda word, part: word == part or (len(part) >= 5 and len(word) >= 4 and SequenceMatcher(None, word, part).ratio() >= 1 - 1 / len(part))
    named = lambda storm, emdat: storm not in ("NOT_NAMED", "UNNAMED") and any(same(word, re.sub(r"[^A-Z0-9]", "", part)) for part in str(storm).split(":")
                                                                              for word in [*words(emdat), *map("".join, zip(words(emdat), words(emdat)[1:]))])
    event_names = pd.read_csv(CLEAN / "emdat.csv", usecols=[*keys, "event_name"]).drop_duplicates(keys).set_index(keys)["event_name"]
    for key, start in zip(zip(rows["disasterno"], rows["iso3"]), start_date):
        if pd.notna(table.at[key, "track_sid"]) or pd.isna(start) or key not in areas.index or pd.isna(event_names.get(key)):
            continue
        area, found = areas[key], set()
        for track_id, track in tracks_by_id.items():
            times = pd.to_datetime(track.time.values)
            passing = (times >= start - pd.Timedelta(days=1)) & (times <= start + pd.Timedelta(days=50))
            if passing.any() and named(track.name, event_names[key]) and min(area.distance(shapely.Point(lon, lat)) for lon, lat in
                                                                            zip(track.lon.values[passing], track.lat.values[passing])) * 111 <= NAME_KM:
                found.add(track_id)
        if len(found) == 1:
            track_id = found.pop()
            table.loc[key, TRACK_FIELDS] = [track_id, tracks_by_id[track_id].name, None, "emdat_name" + ("" if day_known[key] else "_month"), "medium", None]
            table.loc[key, [f"{field}_gap" for field in TRACK_FIELDS]] = None
            table.loc[key, ["track_level_gap", "raw__climada__holland_wind__knots__max_gap"]] = "not_applicable"
    # Our hand checks: the track (or none) and why
    hand = pd.read_csv(HAND_TRACKS, dtype={"disasterno": str, "track_sid": str}).set_index(keys)
    for key, row in hand[hand.index.isin(table.index)].iterrows():
        table.loc[key, TRACK_FIELDS] = [row["track_sid"], None, None, f"hand_{row['reason']}", "checked", None]
        table.loc[key, [f"{field}_gap" for field in TRACK_FIELDS]] = None if pd.notna(row["track_sid"]) else "no_track_match"
        if pd.notna(row["track_sid"]):
            table.at[key, "track_name"] = tracks_by_id[row["track_sid"]].name if row["track_sid"] in tracks_by_id else None
            table.loc[key, ["track_level_gap", "raw__climada__holland_wind__knots__max_gap"]] = "not_applicable"
    # Agreement with Eberenz et al.'s own assignments, where both assigned a track
    theirs = pd.read_csv(RAW["Eberenz"], encoding="utf-8-sig", dtype=str)
    theirs = theirs.rename(columns={"EM_ID": "disasterno", "hit_country": "iso3"}).dropna(subset=["ibtracsID"]).drop_duplicates(keys).set_index(keys)["ibtracsID"]
    both = table["track_sid"].dropna().index.intersection(theirs.index)
    print(f"[TRACKS] agreement with Eberenz et al. (2021): {int((table.loc[both, 'track_sid'] == theirs[both]).sum()):,} of {len(both):,} records matched by both")
    points = pd.read_csv(EVENT_POINTS)
    points = points.drop(columns=[column for column in points if column.removesuffix("_gap").removesuffix("_status") in TRACK_FIELDS])
    points = points.merge(table.reset_index(), on=keys, how="left")
    # Records of the other subtypes are never matched to a track
    for field in TRACK_FIELDS:
        points[f"{field}_gap"] = points[f"{field}_gap"].where(points[f"{field}_gap"].notna() | points["track_sid"].notna(), "not_applicable")
    points.to_csv(EVENT_POINTS, index=False)
    print(f"[TRACKS] {table['track_sid'].notna().sum():,} of {len(table):,} cyclone-type records assigned (levels {table['track_level'].value_counts().sort_index().to_dict()}, "
          f"by name {int(table['track_method'].astype('string').str.startswith('emdat_name').fillna(False).sum()):,}); "
          f"gaps {table['track_sid_gap'].value_counts().to_dict()}")
    return table


def find__emdat_geodisasters__overlaps(emdat: pd.DataFrame) -> pd.DataFrame:
    """EM-DAT records whose Geo-Disasters areas overlap (Jaeger et al. 2025) -> cascades.csv."""
    typed_records = emdat[emdat["disaster_type"].isin(CASCADE_TYPES)].copy()
    # Start dates: a missing day is the 1st (Jaeger et al.)
    typed_records["start"] = pd.to_datetime(dict(year=typed_records["year"], month=typed_records["start_month"], day=typed_records["start_day"].fillna(1)), errors="coerce")
    typed_records["day_known"] = typed_records["start_day"].notna()
    columns_kept = ["disasterno", "iso3", "disaster_type", "disaster_subtype", "hazard", "associated_types", "start", "day_known"]
    typed_records = gpd.read_file(AREAS)[["disasterno", "iso3", "geometry"]].merge(typed_records[columns_kept].dropna(subset=["start"]), on=["disasterno", "iso3"]).reset_index(drop=True)
    typed_records = gpd.GeoDataFrame(typed_records, geometry="geometry", crs=4326)
    typed_records["geometry"] = typed_records.geometry.make_valid()
    # Each record's area in Web Mercator, km² (Jaeger et al.)
    typed_records["area"] = typed_records.geometry.to_crs(3857).area / 10**6
    # Cheap filters first (country, lag, bounding boxes), exact intersections on the rest
    boxes = typed_records.geometry.bounds
    pairs = typed_records[["iso3"]].reset_index(names="a").merge(typed_records[["iso3"]].reset_index(names="b"), on="iso3")
    pairs = pairs[pairs["a"] < pairs["b"]]
    start = typed_records["start"]
    pairs = pairs[np.abs(start[pairs["b"]].to_numpy() - start[pairs["a"]].to_numpy()) <= np.timedelta64(LAG_DAYS, "D")]
    first_boxes, second_boxes = boxes.loc[pairs["a"]].to_numpy(), boxes.loc[pairs["b"]].to_numpy()
    pairs = pairs[(first_boxes[:, 0] <= second_boxes[:, 2]) & (second_boxes[:, 0] <= first_boxes[:, 2]) & (first_boxes[:, 1] <= second_boxes[:, 3]) & (second_boxes[:, 1] <= first_boxes[:, 3])][["a", "b"]]
    # Intersection in WGS84, its area in Web Mercator; each share rounded to 2 decimals, the larger kept (Jaeger et al.)
    intersection_areas = gpd.GeoSeries([typed_records.geometry[first_record].intersection(typed_records.geometry[second_record])
                                        for first_record, second_record in zip(pairs["a"], pairs["b"])], crs=4326).to_crs(3857).area.to_numpy() / 10**6
    first_shares = np.round(intersection_areas / typed_records["area"][pairs["a"]].to_numpy(), 2)
    second_shares = np.round(intersection_areas / typed_records["area"][pairs["b"]].to_numpy(), 2)
    pairs = pairs.assign(overlap=np.maximum(first_shares, second_shares))
    pairs = pairs[(intersection_areas > 0) & (pairs["overlap"] >= OVERLAP_MIN)]
    # Jaeger's influence: the overlapping record started on or before the other
    pairs = pd.concat([pairs, pairs.rename(columns={"a": "b", "b": "a"})])
    pairs = pairs[start[pairs["a"]].to_numpy() <= start[pairs["b"]].to_numpy()]
    # EM-DAT associated hazard -> disaster types (Jaeger et al. 2025, Table 2)
    ASSOCIATED = {"Flood": ["Flood"], "Storm": ["Storm"], "Slide (land, mud, snow, rock)": ["Mass movement (wet)", "Mass movement (dry)"],
                  "Avalanche (Snow, Debris)": ["Mass movement (wet)", "Mass movement (dry)"], "Cold wave": ["Extreme temperature"],
                  "Heat wave": ["Extreme temperature"], "Drought": ["Drought"], "Earthquake": ["Earthquake"],
                  "Volcanic activity": ["Volcanic activity"]}
    named = lambda storm_record, other_record: (pd.notna(typed_records.at[storm_record, "hazard"]) and pd.notna(typed_records.at[storm_record, "associated_types"])
                                  and typed_records.at[other_record, "disaster_type"] in {partner_type for associated_hazard in typed_records.at[storm_record, "associated_types"].split("|") for partner_type in ASSOCIATED.get(associated_hazard, [])})
    dated_to_day = typed_records["day_known"]
    cascades = pd.DataFrame({
        "from_disasterno": typed_records["disasterno"][pairs["a"]].to_numpy(), "to_disasterno": typed_records["disasterno"][pairs["b"]].to_numpy(), "iso3": typed_records["iso3"][pairs["a"]].to_numpy(),
        "days": (start[pairs["b"]].to_numpy() - start[pairs["a"]].to_numpy()) // np.timedelta64(1, "D"), "overlap_pct": (100 * pairs["overlap"]).round(1).to_numpy(),
        "date_precision": np.where(dated_to_day[pairs["a"]].to_numpy() & dated_to_day[pairs["b"]].to_numpy(), "day", "month"),
        "named_by_emdat": [named(first_record, second_record) or named(second_record, first_record) for first_record, second_record in zip(pairs["a"], pairs["b"])]})
    cascade_storms = set(typed_records.loc[typed_records["hazard"].notna(), "disasterno"])
    cascades = cascades[cascades["from_disasterno"].isin(cascade_storms) | cascades["to_disasterno"].isin(cascade_storms)].reset_index(drop=True)
    cascades["confidence"] = np.select([cascades["named_by_emdat"], cascades["date_precision"] == "day"], ["high", "medium"], "low")
    print(f"[CASCADE] {len(typed_records):,} records with an area; {len(cascades):,} influences, {int(cascades['named_by_emdat'].sum())} named by EM-DAT, "
          f"date precision {cascades['date_precision'].value_counts().to_dict()}")
    cascades.to_csv(BASE_DIR / "datasets" / "linked" / "cascades.csv", index=False)
    return cascades


def create__emdat_geodisasters__cascades() -> pd.DataFrame:
    """EM-DAT records whose Geo-Disasters areas overlap -> cascades.csv (reused while newer than EM-DAT and the areas); then both cut (notes.txt)."""
    emdat = pd.read_csv(BASE_DIR / "datasets" / "clean" / "emdat.csv", low_memory=False)
    output = BASE_DIR / "datasets" / "linked" / "cascades.csv"
    if output.exists() and output.stat().st_mtime > max(path.stat().st_mtime for path in [BASE_DIR / "datasets" / "clean" / "emdat.csv", AREAS]):
        cascades = pd.read_csv(output)
        print(f"[CASCADE] {output.name} newer than its inputs: reused")
    else:
        cascades = find__emdat_geodisasters__overlaps(emdat)
    # EM-DAT cut to the storms and their cascade partners, Geo-Disasters to the storms' units
    storms = set(emdat.loc[emdat["hazard"].notna(), "disasterno"])
    records = storms | set(cascades["from_disasterno"]) | set(cascades["to_disasterno"])
    for name in ("emdat", "geodisasters"):
        table = pd.read_csv(CLEAN / f"{name}.csv", keep_default_na=False, na_values=[""], low_memory=False)
        kept_rows = table["disasterno"].isin(records if name == "emdat" else storms)
        # EM-DAT's own point serves only event_points, so it leaves the table
        table[kept_rows].drop(columns=["lat", "lon"] if name == "emdat" else []).to_csv(LINKED / f"{name}.csv", index=False)
        print(f"[KEEP] {name:14s} {len(table):>8,} -> {int(kept_rows.sum()):>7,} rows")
    return cascades


# Run order: EM-DAT first (indicators and Geo-Disasters use its storms); then the links (areas, then the CLIMADA tracks), cascades last (they cut EM-DAT and Geo-Disasters)
STEPS = [*[(name, partial(clean__emdat_hdi_wdi_wgi_geodisasters_lecz__to_csv, name)) for name in ["EM-DAT", "HDI", "WDI", "WGI", "Geo-Disasters", "LECZ"]],
         ("Areas", link__emdat_geodisasters__areas), ("Tracks", match__ibtracs_emdat__eberenz_tracks),
         ("Cascades", create__emdat_geodisasters__cascades)]

if __name__ == "__main__":
    # Every step in order, each failure reported; everything printed also goes to logs/<script>_<timestamp>.log
    import sys
    import traceback
    from datetime import datetime


    class Tee:
        """Write to the console and the log file at once."""

        def __init__(self, *streams):
            self.streams = streams

        def write(self, data):
            for stream in self.streams:
                stream.write(data)
                stream.flush()

        def flush(self):
            for stream in self.streams:
                stream.flush()


    LOG_DIR.mkdir(exist_ok=True)
    log_path = LOG_DIR / f"run2_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
    log_file = open(log_path, "w", encoding="utf-8")
    sys.stdout, sys.stderr = Tee(sys.__stdout__, log_file), Tee(sys.__stderr__, log_file)
    print(f"[LOG] Writing to {log_path}")
    print(f"\nStarted: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} \n Steps: {[step_name for step_name, _ in STEPS]}")
    results = []
    for name, step in STEPS:
        print(f"\n{'=' * 60}\n[{datetime.now().strftime('%H:%M:%S')}] {name}\n{'=' * 60}")
        try:
            step_output = step()
            results.append({"name": name, "out": f"{len(step_output):,} rows" if hasattr(step_output, "columns") else "done", "error": None})
        except KeyboardInterrupt:
            print("\n\n[ABORT] Interrupted by user")
            break
        except Exception as error:
            results.append({"name": name, "out": None, "error": f"{type(error).__name__}: {error}"})
            print(f"\n[ERROR] {name} failed: {type(error).__name__}: {error}")
            traceback.print_exc()
    failed_steps = [result["name"] for result in results if result["error"]]
    print(f"\n[DONE] {len(results) - len(failed_steps)}/{len(results)} OK" + (f" | FAILED: {', '.join(failed_steps)}" if failed_steps else ""))
    for result in results:
        print(f"  {result['name']:18s} {result['out'] or '-'}  {result['error'] or ''}")
    print(f"\n[LOG] Full output and tracebacks: {log_path}")
    if failed_steps:
        sys.exit(1)
