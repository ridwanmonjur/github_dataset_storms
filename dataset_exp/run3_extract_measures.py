"""GTSM and Earth Engine measures per administrative unit (raw layers, footprints, area vulnerability, best tracks), then each record's hazard agreement.
Run after run2: python run3_extract_measures.py"""

import json
import logging
import math
from functools import lru_cache
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

import cdsapi
import ee
import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
import rasterio.mask
import xarray as xr
from shapely.geometry import MultiPolygon, Point, mapping, shape
from tqdm import tqdm

from constants import BASE_DIR, EVENT_POINTS, ISO_TO_EMDAT, KEPT_AS_STATUS, NOT_COVERED

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger(__name__)

LINKED = BASE_DIR / "datasets" / "linked"
# Each record's units read on their own (a unit a row, keyed "<disasterno>#<n>"): their polygons, the units as areas, the two working tables, then unit_features.csv
UNITS_RAW = BASE_DIR / "datasets" / "raw" / "geodisasters" / "disaster_subnational_90_23.gpkg"
UNIT_AREAS = BASE_DIR / "datasets" / "clean" / "geodisasters_units.gpkg"
UNIT_GTSM_OUTPUT, UNIT_GEE_OUTPUT, UNIT_OUTPUT = LINKED / "unit_gtsm_read.csv", LINKED / "unit_gee_read.csv", LINKED / "unit_features.csv"
# An area smaller than four cells of a grid is read at 5 km (nearest cell), so a small district still takes the cell that covers it
SMALL_AREA_SCALE_M = 5000
KEYS = ["disasterno", "iso3"]
# Buffer radius around a coordinate without units: from the largest unit's area, 5-300 km; 50 km without an area
MIN_BUFFER_M, MAX_BUFFER_M, DEFAULT_BUFFER_M = 5_000, 300_000, 50_000
ERA5, ERA5LAND, IMERG, PERSIANN, CHIRPS = "ECMWF/ERA5/HOURLY", "ECMWF/ERA5_LAND/DAILY_AGGR", "NASA/GPM_L3/IMERG_V07", "NOAA/PERSIANN-CDR", "UCSB-CHG/CHIRPS/DAILY"
WORLDCOVER, SRTM, MERIT, MERRA2, IBTRACS = "ESA/WorldCover/v200", "USGS/SRTMGL1_003", "MERIT/DEM/v1_0_3", "NASA/GSFC/MERRA/aer/2", "NOAA/IBTrACS/v4"
# Subnational vulnerability (community catalog): Kummu et al.'s gridded GDP per capita by admin 2 (1990-2022) and HDI (1990-2015); Meta's Relative Wealth Index
GDP, HDI = "projects/sat-io/open-datasets/GRIDDED_HDI_GDP/adm2_gdp_perCapita_1990_2022", "projects/sat-io/open-datasets/GRIDDED_HDI_GDP/HDI_1990_2015_v2"
RWI = "projects/sat-io/open-datasets/facebook/relative_wealth_index"
# Climatologies saved in the Earth Engine project, 1991-2020: daily maximum 10 m wind's 98th percentile (its mean inside the main footprint), the wettest day (IMD's record)
WIND_P98_ASSET, RAIN_MAX_ASSET = "assets/storms_datasets/era5_wind10m_dailymax_p98_1991_2020", "assets/storms_datasets/era5_precip_daily_max_1991_2020"
# Each subtype's raw layers; every other raw layer is not_applicable (footprints by FOOTPRINT_LAYERS, tracks for TRACK_SUBTYPES)
LAYERS = {"Tropical cyclone": ("srtm", "ghsl", "ghslpop", "era5", "windloss", "exposure", "imerg", "persiann", "waves", "gust", "chirps"),
          "Extra-tropical storm": ("srtm", "ghsl", "ghslpop", "era5", "windloss", "exposure", "imerg", "persiann", "waves", "lowland", "gust"),
          "Storm (General)": ("srtm", "ghsl", "ghslpop", "era5", "windloss", "exposure", "imerg", "persiann", "rainrate", "convective", "waves", "lowland", "gust", "chirps"),
          "Tornado": ("srtm", "ghsl", "ghslpop", "era5", "windloss", "exposure", "imerg", "persiann", "rainrate", "convective"),
          "Hail": ("srtm", "ghsl", "ghslpop", "era5", "windloss", "exposure", "imerg", "persiann", "rainrate", "convective"),
          "Lightning/Thunderstorms": ("srtm", "ghsl", "ghslpop", "era5", "windloss", "exposure", "imerg", "persiann", "rainrate", "convective"),
          "Severe weather": ("srtm", "ghsl", "ghslpop", "era5", "windloss", "exposure", "imerg", "persiann", "rainrate", "convective", "gust"),
          "Derecho": ("srtm", "ghsl", "ghslpop", "era5", "windloss", "exposure", "imerg", "persiann", "rainrate", "convective", "gust"),
          "Sand/Dust storm": ("srtm", "ghsl", "ghslpop", "era5", "windloss", "exposure", "gust", "dust"),
          "Blizzard/Winter storm": ("srtm", "ghsl", "ghslpop", "era5", "windloss", "exposure", "imerg", "persiann", "snow", "gust"),
          "Storm surge": ("srtm", "ghsl", "ghslpop", "era5", "windloss", "exposure", "imerg", "persiann", "waves", "lowland", "gust")}
# Each subtype's means, read only inside the storm's main footprint (MEAN_LAYERS): those of its raw layers that have one
LAYERS = {subtype: layers + tuple(f"{layer}_fp" for layer in ("era5", "windloss", "imerg", "persiann", "chirps") if layer in layers) for subtype, layers in LAYERS.items()}
# ERA5's ground (sub-grid orography, vegetation cover: they do not change) for every subtype, its top soil layer's water for the storms that flood rivers
# (the statistics repo's two layers, 2026-12-30)
RIVER_SUBTYPES = ["Tropical cyclone", "Extra-tropical storm", "Storm (General)"]
LAYERS = {subtype: layers + ("ground",) + (("soil",) if subtype in RIVER_SUBTYPES else ()) for subtype, layers in LAYERS.items()}
# ERA5's bands of the ground and soil layers, in FIELDS_BY_LAYER's order, read on ERA5's land cells only (land-sea mask above LAND_MASK)
GROUND_BANDS = ["standard_deviation_of_orography", "slope_of_sub_gridscale_orography", "high_vegetation_cover", "low_vegetation_cover"]
SOIL_BAND, LAND_MASK = "volumetric_soil_water_layer_1", 0.5
MEAN_LAYERS = ["srtm", "snow", "era5_fp", "windloss_fp", "imerg_fp", "persiann_fp", "chirps_fp"]
# Subtypes matched to an IBTrACS best track (tornadoes and European windstorms never are)
TRACK_SUBTYPES = ["Tropical cyclone", "Storm surge", "Storm (General)"]
LAND_LAYERS = {"srtm", "lowland", "ghsl", "ghslpop", "chirps"}
DAILY_LAYERS = {"era5", "windloss", "exposure", "convective", "waves", "rainrate", "snow", "gust", "dust", "chirps", "imerg", "persiann", "soil",
                "era5_fp", "windloss_fp", "imerg_fp", "persiann_fp", "chirps_fp"}
# Footprint thresholds: wind and gusts in m/s at Beaufort gale, storm and hurricane force (Peduzzi et al. 2012); the wettest day's rain in mm at IMD's
# heavy, very heavy and extremely heavy; window snowfall in m of water (about 10 and 30 cm of snow: no accepted global threshold)
WIND_MS = {"17": 17.5, "25": 25, "33": 33}
# A severe thunderstorm environment: WMAXSHEAR above 500 m2/s2 (Taszarek et al. 2020; to verify against the paper)
WMAXSHEAR_SEVERE = 500
GUST_MS, RAIN_MM, SNOW_M = WIND_MS, {"heavy": 64.5, "very_heavy": 115.6, "extremely_heavy": 204.5}, {"10cm": 0.01, "30cm": 0.03}
FOOTPRINTS = {"fp_tc_wind": ["footprint__ibtracs__holland_gale_wind__people__sum", "footprint__ibtracs__holland_storm_wind__people__sum", "footprint__ibtracs__holland_hurricane_wind__people__sum"], "fp_gust": ["footprint__era5__gale_gust__people__sum", "footprint__era5__storm_gust__people__sum", "footprint__era5__hurricane_gust__people__sum"],
              "fp_rain": ["footprint__imerg__heavy_rain__people__sum", "footprint__imerg__very_heavy_rain__people__sum", "footprint__imerg__extremely_heavy_rain__people__sum"], "fp_rain_record": ["footprint__era5__record_rain__people__sum"],
              "fp_snow": ["footprint__era5__snowfall_10_centimetres__people__sum", "footprint__era5__snowfall_30_centimetres__people__sum"], "footprint__gtsm__surge__people__sum": ["footprint__gtsm__surge__people__sum"], "fp_low": ["footprint__merit__land_below_10_metres__people__sum"],
              "fp_convective": ["footprint__era5__severe_convection__people__sum"], "area_gdp": ["index__kummu__gross_domestic_product_per_capita__dollars__population_mean"], "index__kummu__human_development__unitless__population_mean": ["index__kummu__human_development__unitless__population_mean"], "index__meta__relative_wealth__unitless__mean": ["index__meta__relative_wealth__unitless__mean"]}
# The main hazard: the first of these footprints that reached someone in the area (each at its lowest limit)
MAIN_HAZARDS = ["footprint__ibtracs__holland_gale_wind__people__sum", "footprint__era5__gale_gust__people__sum", "footprint__imerg__heavy_rain__people__sum"]
# Each footprint read only for the subtypes whose raw layers include this one (the gust's for every subtype: the main footprint of every storm without a track)
FOOTPRINT_LAYERS = {"fp_rain": "imerg", "fp_rain_record": "imerg", "fp_snow": "snow", "fp_convective": "convective", "footprint__gtsm__surge__people__sum": "waves", "fp_low": "waves"}
# The best track: the point closest to the area, the Holland wind over it, the whole track
TRACK_FIELDS = ["track_sid", "track_name", "track_basin", "track_method", "raw__ibtracs__distance__kilometres__closest",
                "raw__ibtracs__wind__knots__closest", "raw__ibtracs__radius_of_maximum_wind__nautical_miles__closest", "raw__ibtracs__radius_of_outermost_closed_isobar__nautical_miles__closest", "raw__ibtracs__radius_of_34_knot_wind_largest_quadrant__nautical_miles__closest", "raw__ibtracs__translation_speed__knots__closest",
                "raw__ibtracs__holland_wind__knots__max", "raw__ibtracs__wind__knots__lifetime_max", "raw__ibtracs__pressure__millibars__lifetime_min", "raw__ibtracs__saffir_simpson_category__category__lifetime_max", "raw__ibtracs__duration__hours__lifetime"]
FIELDS_BY_LAYER = {"srtm": ["footprint__srtm__elevation__metres__mean"], "lowland": ["raw__lecz__land_below_10_metres__fraction__share"], "ghsl": ["raw__ghsl__built_up__square_kilometres__sum"], "ghslpop": ["raw__ghsl__population__people__sum"],
                   "era5": ["raw__era5__sea_level_pressure__hectopascals__min", "raw__era5__precipitation__millimetres__max", "raw__era5__wind__metres_per_second__max", "raw__era5__temperature__celsius__min", "raw__era5__window__hours__count"],
                   "windloss": ["raw__gpw__population__people__sum"],
                   "exposure": ["footprint__era5__gale_wind__people__sum", "footprint__era5__storm_wind__people__sum", "footprint__era5__hurricane_wind__people__sum", "footprint__era5__rain_100_millimetres__people__sum"],
                   "convective": ["raw__era5__convective_available_potential_energy__joules_per_kilogram__max", "raw__era5__wind_shear_500_hectopascals__metres_per_second__max", "raw__era5__wind_shear_850_hectopascals__metres_per_second__max", "raw__era5__convective_precipitation__millimetres__max"],
                   "waves": ["raw__era5__wave_height__metres__max"], "rainrate": ["raw__era5__precipitation_rate__millimetres_per_hour__max"], "snow": ["footprint__era5__snowfall__millimetres__mean", "footprint__era5_land__snow_depth__metres__mean"],
                   "gust": ["raw__era5__gust__metres_per_second__max"], "ground": ["raw__era5__orography_standard_deviation__metres__mean", "raw__era5__orography_slope__unitless__mean", "raw__era5__high_vegetation_cover__fraction__mean", "raw__era5__low_vegetation_cover__fraction__mean"], "soil": ["raw__era5__soil_moisture__cubic_metres_per_cubic_metre__mean"], "dust": ["raw__merra2__dust_surface_concentration__micrograms_per_cubic_metre__max", "raw__merra2__dust_optical_depth__unitless__max"], "chirps": ["raw__chirps__precipitation__millimetres__max"],
                   "imerg": ["raw__imerg__precipitation__millimetres__max", "raw__imerg__precipitation_rate__millimetres_per_hour__max"], "persiann": ["raw__persiann__precipitation__millimetres__max"],
                   "era5_fp": ["footprint__era5__precipitation__millimetres__mean"], "windloss_fp": ["footprint__era5__wind_98th_percentile__metres_per_second__mean"], "imerg_fp": ["footprint__imerg__precipitation__millimetres__mean"],
                   "persiann_fp": ["footprint__persiann__precipitation__millimetres__mean"], "chirps_fp": ["footprint__chirps__precipitation__millimetres__mean"],
                   **FOOTPRINTS, "track": TRACK_FIELDS}
# Read scales (m): ERA5 and PERSIANN-CDR 0.25 deg, ERA5-Land and IMERG 0.1 deg, waves and MERRA-2 0.5 deg, CHIRPS 0.05 deg, SRTM and GHSL averaged to 1 km
ERA5_SCALE_M, ERA5LAND_SCALE_M, WAVE_SCALE_M, CHIRPS_SCALE_M, LAND_SCALE_M = 27_830, 11_132, 55_660, 5_566, 1000
# People exposed after Peduzzi et al. 2012, from ERA5: strongest wind at gale, storm or hurricane force, or the window's rain at 100 mm
EXPOSURE_WIND_MS, EXPOSURE_RAIN_M = {"wind17": 17.5, "wind25": 25, "wind33": 33}, 0.1
# IMERG from June 2000; IMERG and PERSIANN-CDR cover 60 S-60 N; GPW from 2000; GHSL every 5 years, mapped to 2020
IMERG_FIRST_DAY, PRECIP_MAX_LATITUDE = pd.Timestamp("2000-06-01"), 60
GHSL_EPOCHS, GPW_YEARS, LAST_GHSL_MAPPED_YEAR = [1975, 1980, 1985, 1990, 1995, 2000, 2005, 2010, 2015, 2020, 2025, 2030], range(2000, 2021, 5), 2020
# LECZ v3 grid on disk (5 = 0-5 m, 10 = 5-10 m, 31 = other land): the share of the area's land below 10 m
LECZ, LECZ_BELOW_10M, LECZ_LAND = BASE_DIR / "datasets" / "raw" / "lecz" / "merit_leczs.tif", [5, 10], [5, 10, 31]
# Low-lying land: at most 10 m above the sea and within 100 km of it; surge: below the GTSM peak and within 10 km of the sea
LOW_M, LOW_KM, SURGE_KM = 10, 100, 10
# Holland (1980) profile: shape parameter bounds and default, radius of maximum wind without one in the track (km), air density (kg/m3)
B_RANGE, DEFAULT_B, DEFAULT_RMW_KM, AIR_DENSITY = (1.0, 2.5), 1.5, 40, 1.15
# The record's best track (run2: Eberenz et al. 2021's rule with CLIMADA): its points within TRACK_KM of the unit give the closest point; points within FIELD_KM build the wind field
TRACK_KM, FIELD_KM = 500, 600
# Gaps that send a row back to be read again: never read, failed, or data not there yet
RESUME_GAPS = ["not_extracted", "error", "not_yet_available"]
# Every read at its stated scale or not at all (no bestEffort: it would coarsen a large area silently); the largest area holds 9.3 million 1 km pixels
MAX_PIXELS = 1e11


def save__gaps__statuses(table: pd.DataFrame, output: Path):
    """Each field's _gap kept only where it is empty, its _status from it, the table written."""
    saved = table.reset_index()
    for field in [column[:-4] for column in saved.columns if column.endswith("_gap")]:
        saved[f"{field}_gap"] = gap_reasons = saved[f"{field}_gap"].where(saved[field].isna())
        saved[f"{field}_status"] = np.select([gap_reasons.isin(KEPT_AS_STATUS), gap_reasons.isin(NOT_COVERED), gap_reasons.notna() | saved[field].isna(), saved[field] == 0],
                                             [gap_reasons, "not_covered", "not_recorded", "zero"], "reported")
    saved.to_csv(output, index=False)


def extract__gtsm_emdat_geodisasters__storm_surge(events: pd.DataFrame, output: Path):
    """GTSM surge per EM-DAT storm x country (or per unit): missing years fetched, then rows read from cache -> output."""
    # SEA LEVEL (GTSM): SETUP
    # - Copernicus needs a personal key. It is stored in secrets/cds_key.json. Without it, the script stops here.
    # - A storm needs a location to find the coast near it. Storms without a location are skipped.
    #
    # THE STORM'S DAYS (the "window")
    # - We read the weather only on the days of the storm.
    # - EM-DAT gives a start date and an end date.
    # - We add one day before and one day after. Dates can be off by a day because of time zones.
    # - The window is at most 14 days. Some EM-DAT records cover a whole season; we do not want a season's maximum.
    # - If EM-DAT gives only the month, we use the whole month (at most 31 days).
    # - If the start day is missing, we use the 1st. Earlier studies (Eberenz 2021, Jaeger 2025) did the same.
    # - The same rules are written again in the Earth Engine part below.
    #
    # WHAT A REVIEWER MAY QUESTION
    # - Why 14 days and not 7 or 21? It is a choice.
    # - A whole month may include a different storm.
    # [reintroduction] CDS_KEY_FILE: the Copernicus key, {"key": "<token>"}, from the profile page of cds.climate.copernicus.eu.
    CDS_KEY_FILE = Path(__file__).parent.parent / "secrets" / "cds_key.json"
    # [reintroduction] GTSM_DATASET: the name of the sea-level dataset on Copernicus; its licence must be accepted once.
    GTSM_DATASET = "sis-water-level-change-timeseries-cmip6"
    # [reintroduction] MISSING_DAY: the day used when EM-DAT gives no start day (the 1st, as Eberenz and Jaeger).
    MISSING_DAY = 1
    # [reintroduction] START_PAD_DAYS: one day added before the start, for time zones and loose reporting.
    START_PAD_DAYS = 1
    # [reintroduction] END_PAD_DAYS: two days added after the end date: one because the window's end is excluded, one as padding.
    END_PAD_DAYS = 2
    # [reintroduction] MAX_WINDOW_DAYS: the longest window when the days are known; longer EM-DAT spans are cut.
    MAX_WINDOW_DAYS = 14
    # [reintroduction] MAX_MONTH_WINDOW_DAYS: the longest window when only the month is known (a whole month).
    MAX_MONTH_WINDOW_DAYS = 31
    assert CDS_KEY_FILE.exists(), (
        f"Copernicus needs a key: copy your ECMWF personal access token (profile page of cds.climate.copernicus.eu) "
        f"into {CDS_KEY_FILE} as {{\"key\": \"<token>\"}} and accept the {GTSM_DATASET} licence on its Download tab")
    events = events[events["coord_source"].notna()].copy()
    start = pd.to_datetime(dict(year=events["year"], month=events["start_month"], day=events["start_day"].fillna(MISSING_DAY)), errors="coerce")
    end = pd.to_datetime(dict(year=events["end_year"], month=events["end_month"], day=events["end_day"]), errors="coerce") + pd.Timedelta(days=END_PAD_DAYS)
    known_days = events["start_day"].notna() & end.notna()
    month_start = start.dt.to_period("M").dt.to_timestamp()
    events["window_start"] = start.where(~known_days, start - pd.Timedelta(days=START_PAD_DAYS))
    events["window_end"] = end.where(known_days, month_start + pd.offsets.MonthBegin(1)).clip(upper=events["window_start"] + pd.to_timedelta(
        known_days.map({True: MAX_WINDOW_DAYS, False: MAX_MONTH_WINDOW_DAYS}), unit="D"))
    log.info(f"  Event windows: {known_days.sum():,} exact days, {(~known_days & start.notna()).sum():,} month, {start.isna().sum():,} none")

    # SEA LEVEL (GTSM): THE TABLE
    # - One line per storm and country.
    # - Columns: the size of the search box, the station with the highest water, four measures, and the date read.
    # - Only storms that push sea water onto land are read: storm surge, tropical cyclone, extra-tropical storm, general storm.
    # - Tornadoes, hail, lightning, dust storms and blizzards get "not_applicable".
    # - Lines read in an earlier run are kept. Lines that failed are read again.
    # - The model covers 1950 to 2024. Storms outside these years get "outside_coverage".
    #
    # WHAT A REVIEWER MAY QUESTION
    # - "General storm" mixes coastal and inland storms.
    # - Some winter storms flood coasts, but EM-DAT calls them blizzards, so they are skipped.
    # [reintroduction] GTSM_RAW: the folder of downloaded sea-level files, one netCDF per measure and month.
    GTSM_RAW = Path(__file__).parent.parent / "datasets" / "raw" / "gtsm"
    # [reintroduction] GTSM_OUTPUT: the sea-level table this function writes; also read back to resume a stopped run.
    GTSM_OUTPUT = output
    # [reintroduction] GTSM_SUBTYPES: the EM-DAT storm types that raise coastal water; the others are not_applicable.
    GTSM_SUBTYPES = ["Storm surge", "Tropical cyclone", "Extra-tropical storm", "Storm (General)"]
    # [reintroduction] GTSM_YEARS: the years the sea-level model covers (1950-2024); outside them, outside_coverage.
    GTSM_YEARS = range(1950, 2025)
    # [reintroduction] GTSM_VARIABLES: the two measures: surge (water raised by the storm) and total water level (surge plus tide).
    GTSM_VARIABLES = ["storm_surge_residual", "total_water_level"]
    # [reintroduction] GTSM_COLUMNS: the table's columns, after the keys disasterno and iso3.
    GTSM_COLUMNS = ["box_km", "gtsm_lat", "gtsm_lon", "raw__gtsm__surge__metres__max", "raw__gtsm__surge__date__at_max", "raw__gtsm__total_water_level__metres__max", "raw__gtsm__coastal_stations__stations__count",
                    "raw__gtsm__surge__metres__max_gap", "raw__gtsm__surge__date__at_max_gap", "raw__gtsm__total_water_level__metres__max_gap", "raw__gtsm__coastal_stations__stations__count_gap", "gtsm_date"]
    # [reintroduction] RESUME_GAPS: gaps that send a row back to be read again: never read, failed, or data not there yet.
    RESUME_GAPS = ["not_extracted", "error", "not_yet_available"]
    GTSM_RAW.mkdir(parents=True, exist_ok=True)
    table = pd.DataFrame(index=pd.MultiIndex.from_frame(events[["disasterno", "iso3"]].astype(str)), dtype=object, columns=GTSM_COLUMNS)
    gap_cols = [column for column in table.columns if column.endswith("_gap")]
    table[gap_cols] = np.repeat(np.where(events["disaster_subtype"].isin(GTSM_SUBTYPES).to_numpy(), "not_extracted", "not_applicable")[:, None], len(gap_cols), axis=1)
    if GTSM_OUTPUT.exists():
        previous_read = pd.read_csv(GTSM_OUTPUT, dtype={"disasterno": str, "iso3": str}).set_index(["disasterno", "iso3"])
        previous_read = previous_read.reindex(columns=table.columns).fillna({column: "not_extracted" for column in gap_cols if column not in previous_read.columns})
        previous_read = previous_read[~previous_read[gap_cols].isin(RESUME_GAPS).any(axis=1)]
        already_read = previous_read.index.intersection(table.index)
        table.loc[already_read] = previous_read.loc[already_read].to_numpy()
    rows_to_read = events[pd.MultiIndex.from_frame(events[["disasterno", "iso3"]].astype(str)).isin(table.index[table[gap_cols].eq("not_extracted").any(axis=1)])].sort_values(
        "deaths", ascending=False, na_position="last")
    dated_rows = rows_to_read[rows_to_read["window_start"].notna() & rows_to_read["year"].isin(GTSM_YEARS)]
    months = {month for window_start, window_end in zip(dated_rows["window_start"], dated_rows["window_end"])
              for month in pd.date_range(window_start.to_period("M").to_timestamp(), window_end - pd.Timedelta(days=1), freq="MS")}
    variable_years = sorted({(variable_name, month.year) for variable_name in GTSM_VARIABLES for month in months
                             if not (GTSM_RAW / f"{variable_name}_daily_max_{month.year}_{month.month:02d}.nc").exists()})
    log.info(f"[gtsm] {len(rows_to_read):,} of {len(events):,} rows to read; {len(variable_years)} variable-years to request")

    # SEA LEVEL (GTSM): THE DOWNLOAD
    # - One request asks for one measure and one whole year.
    # - Two measures: the surge (water raised by the storm) and the total water level (surge plus tide).
    # - Each value is the highest of the day. The hour is not known.
    # - The answer is one file, or a zip of files. It is cut into one file per month.
    # - A file is saved as ".part" first and renamed when complete. A broken download never looks finished.
    # - Copernicus accepts only a few requests at once. If its queue is full, we wait a minute and try again.
    # - We send 3 requests at the same time.
    def download__gtsm__year(variable: str, year: int):
        """One CDS GTSM request per variable-year, split into cached month files; retried when queued."""
        # [reintroduction] CDS_URL: the address of the Copernicus data store's API.
        CDS_URL = "https://cds.climate.copernicus.eu/api"
        # [reintroduction] CDS_KEY_FILE: the Copernicus key, {"key": "<token>"}.
        CDS_KEY_FILE = Path(__file__).parent.parent / "secrets" / "cds_key.json"
        # [reintroduction] GTSM_DATASET: the name of the sea-level dataset on Copernicus.
        GTSM_DATASET = "sis-water-level-change-timeseries-cmip6"
        # [reintroduction] GTSM_RAW: the folder of downloaded sea-level files, one netCDF per measure and month.
        GTSM_RAW = Path(__file__).parent.parent / "datasets" / "raw" / "gtsm"
        # [reintroduction] QUEUE_WAIT_S: seconds to wait when the Copernicus queue is full, before asking again.
        QUEUE_WAIT_S = 60
        client = cdsapi.Client(url=CDS_URL, quiet=True, key=json.loads(CDS_KEY_FILE.read_text())["key"])
        download_path = GTSM_RAW / f"{variable}_daily_max_{year}.download"
        while not download_path.exists():
            try:
                client.retrieve(GTSM_DATASET, {"variable": [variable], "experiment": "reanalysis", "temporal_aggregation": "daily_maximum",
                                "year": [str(year)], "month": [f"{month:02d}" for month in range(1, 13)], "version": "v3"}, str(download_path.with_suffix(".part")))
                download_path.with_suffix(".part").rename(download_path)
            except Exception as error:
                if "queued requests" not in str(error):
                    raise
                time.sleep(QUEUE_WAIT_S)
        parts = [download_path]
        if zipfile.is_zipfile(download_path):
            with zipfile.ZipFile(download_path) as archive:
                parts = [download_path.with_suffix(f".{index}.nc") for index, member_name in enumerate(member_name for member_name in archive.namelist() if member_name.endswith(".nc"))]
                for part, member_name in zip(parts, [member_name for member_name in archive.namelist() if member_name.endswith(".nc")]):
                    part.write_bytes(archive.read(member_name))
            download_path.unlink()
        # One-month files kept as served; several-month files split by month
        for part in parts:
            with xr.open_dataset(part) as dataset:
                months = pd.DatetimeIndex(dataset["time"].values).to_period("M").unique()
                if len(months) > 1:
                    for month in months:
                        if not (GTSM_RAW / f"{variable}_daily_max_{month.year}_{month.month:02d}.nc").exists():
                            dataset.sel(time=str(month)).to_netcdf(GTSM_RAW / f"{variable}_daily_max_{month.year}_{month.month:02d}.nc")
            if len(months) == 1 and not (GTSM_RAW / f"{variable}_daily_max_{months[0].year}_{months[0].month:02d}.nc").exists():
                part.rename(GTSM_RAW / f"{variable}_daily_max_{months[0].year}_{months[0].month:02d}.nc")
            else:
                part.unlink()

    # [reintroduction] GTSM_WORKERS: requests sent to Copernicus at the same time, about its queue limit per user.
    GTSM_WORKERS = 3
    with ThreadPoolExecutor(GTSM_WORKERS) as download_pool:
        download_jobs = {download_pool.submit(download__gtsm__year, variable_name, year_number): (variable_name, year_number) for variable_name, year_number in variable_years}
        for download_job in tqdm(as_completed(download_jobs), total=len(download_jobs), desc="gtsm years"):
            if download_job.exception():
                log.warning(f"  [gtsm {download_jobs[download_job]}] {type(download_job.exception()).__name__}: {str(download_job.exception())[:200]}")

    # SEA LEVEL (GTSM): ONE STORM
    # - We draw a square box around the storm's location.
    # - Its size comes from the area hit: the radius of a circle with that area, from 5 to 300 km.
    #   Without a known area, the radius is 50 km. We add 50 km so the box reaches the sea.
    # - Kilometres become degrees: 1 degree of latitude is about 111 km.
    # - We look at every station inside the box.
    # - We keep the highest surge, its station and its day, the highest total water, and the number of stations.
    # - If no station is in the box, the gap is "no_coastal_station".
    #
    # WHAT A REVIEWER MAY QUESTION
    # - A square box does not follow the coastline.
    # - A bigger box has more stations, so it is more likely to find a high value.
    # - The 50 km and the 5-300 km limits are choices.
    # [reintroduction] MIN_BUFFER_M: the smallest radius, 5 km, so a tiny district still reaches some stations.
    MIN_BUFFER_M = 5_000
    # [reintroduction] MAX_BUFFER_M: the largest radius, 300 km, so a huge district does not take half a coast.
    MAX_BUFFER_M = 300_000
    # [reintroduction] DEFAULT_BUFFER_M: the radius when the district's area is unknown, 50 km.
    DEFAULT_BUFFER_M = 50_000
    # [reintroduction] BOX_MARGIN_KM: kilometres added to the radius so the box reaches stations off the coast.
    BOX_MARGIN_KM = 50
    # [reintroduction] KM_PER_DEGREE: about 111 km in one degree of latitude.
    KM_PER_DEGREE = 111
    # [reintroduction] MIN_COS_LATITUDE: floor on cos(latitude), so boxes near the poles do not become endless in longitude.
    MIN_COS_LATITUDE = 0.1
    # [reintroduction] GTSM_YEARS: the years the sea-level model covers (1950-2024).
    GTSM_YEARS = range(1950, 2025)
    # [reintroduction] GTSM_VARIABLES and GTSM_VALUE_FIELDS: each measure read and the column it fills.
    GTSM_VARIABLES = ["storm_surge_residual", "total_water_level"]
    GTSM_VALUE_FIELDS = ("raw__gtsm__surge__metres__max", "raw__gtsm__total_water_level__metres__max")
    # [reintroduction] GTSM_FIELDS: the four measured columns, each with its _gap.
    GTSM_FIELDS = ["raw__gtsm__surge__metres__max", "raw__gtsm__surge__date__at_max", "raw__gtsm__total_water_level__metres__max", "raw__gtsm__coastal_stations__stations__count"]
    # [reintroduction] GTSM_RAW: the folder of downloaded sea-level files, one netCDF per measure and month.
    GTSM_RAW = Path(__file__).parent.parent / "datasets" / "raw" / "gtsm"
    # A storm's month files opened once for all its rows (its units share them)
    open__gtsm__months = lru_cache(maxsize=64)(lambda variable, months: xr.concat(
        [xr.load_dataset(GTSM_RAW / f"{variable}_daily_max_{month.year}_{month.month:02d}.nc") for month in months], "time"))
    for _, row in tqdm(rows_to_read.iterrows(), total=len(rows_to_read), desc="gtsm rows"):
        half_km = (max(MIN_BUFFER_M, min(int(math.sqrt(row["unit_area_km2"] * 1e6 / math.pi)), MAX_BUFFER_M))
                   if pd.notna(row["unit_area_km2"]) and row["unit_area_km2"] > 0 else DEFAULT_BUFFER_M) / 1000 + BOX_MARGIN_KM
        row_values = {"box_km": round(2 * half_km, 1), "gtsm_date": datetime.now().strftime("%Y-%m-%d"), **{f"{field_name}_gap": None for field_name in GTSM_FIELDS}}
        reason = "no_event_date" if pd.isna(row["window_start"]) else "outside_coverage" if row["year"] not in GTSM_YEARS else None
        if reason is None:
            try:
                station_values = {}
                for variable, field in zip(GTSM_VARIABLES, GTSM_VALUE_FIELDS):
                    months = pd.date_range(row["window_start"].to_period("M").to_timestamp(), row["window_end"] - pd.Timedelta(days=1), freq="MS")
                    dataset = open__gtsm__months(variable, tuple(months))
                    level = dataset[next(iter(dataset.data_vars))].sel(time=slice(row["window_start"], row["window_end"] - pd.Timedelta(days=1)))
                    station_latitudes, station_longitudes, half_degrees = dataset["station_y_coordinate"].values, dataset["station_x_coordinate"].values, half_km / KM_PER_DEGREE
                    near_stations = np.flatnonzero((np.abs(station_latitudes - row["coord_lat"]) <= half_degrees) &
                                                   (np.abs((station_longitudes - row["coord_lon"] + 180) % 360 - 180) <= half_degrees / max(np.cos(np.radians(row["coord_lat"])), MIN_COS_LATITUDE)))
                    if len(near_stations) == 0:
                        station_values = {"raw__gtsm__coastal_stations__stations__count": 0, **{f"{field_name}_gap": "no_coastal_station" for field_name in GTSM_FIELDS if field_name != "raw__gtsm__coastal_stations__stations__count"}}
                        break
                    station_peaks = level.isel(stations=near_stations).max("time").values
                    peak_station = near_stations[int(np.nanargmax(station_peaks))]
                    station_values.update({"raw__gtsm__coastal_stations__stations__count": len(near_stations), field: round(float(np.nanmax(station_peaks)), 2)})
                    if variable == "storm_surge_residual":
                        station_values.update({"gtsm_lat": round(float(station_latitudes[peak_station]), 3), "gtsm_lon": round(float(station_longitudes[peak_station]), 3),
                                               "raw__gtsm__surge__date__at_max": pd.Timestamp(level.isel(stations=peak_station).idxmax("time").values).strftime("%Y-%m-%d")})
                row_values.update(station_values)
            except Exception as error:
                log.warning(f"  [gtsm {row['disasterno']} {row['iso3']}] {type(error).__name__}: {str(error)[:200]}")
                reason = "error"
        if reason:
            row_values.update({f"{field_name}_gap": reason for field_name in GTSM_FIELDS})
        table.loc[(str(row["disasterno"]), str(row["iso3"]))] = [row_values.get(column) for column in table.columns]

    # SAVING: FROM GAP TO STATUS
    # - The _gap is kept only when the value is empty.
    # - The _status is one word, chosen in this order:
    #   "not_applicable" or "not_extracted": copied from the gap.
    #   "not_covered": the map does not cover that place or time (for example, no station, or outside the years).
    #   "not_recorded": any other reason the value is empty.
    #   "zero": the value is 0.
    #   "reported": a real value.
    # - The same code is written again for the Earth Engine table.
    #
    # WHAT A REVIEWER MAY QUESTION
    # - "not_yet_available" counts as "not_covered", though the data may arrive later.
    # [reintroduction] KEPT_AS_STATUS: gap reasons that are their own status.
    KEPT_AS_STATUS = ["not_applicable", "not_extracted"]
    # [reintroduction] NOT_COVERED: gap reasons meaning the source does not cover that place or time; status not_covered.
    NOT_COVERED = {"outside_coverage", "no_land_cell", "no_sea_cell", "coord_off_land", "not_yet_available", "no_coastal_station", "no_track_match"}
    # [reintroduction] GTSM_OUTPUT: the sea-level table written here.
    GTSM_OUTPUT = output
    saved_table = table.reset_index()
    for field_name in [column[:-4] for column in saved_table.columns if column.endswith("_gap")]:
        saved_table[f"{field_name}_gap"] = gap_reasons = saved_table[f"{field_name}_gap"].where(saved_table[field_name].isna())
        saved_table[f"{field_name}_status"] = np.select([gap_reasons.isin(KEPT_AS_STATUS), gap_reasons.isin(NOT_COVERED),
                                                         gap_reasons.notna() | saved_table[field_name].isna(), saved_table[field_name] == 0],
                                                        [gap_reasons, "not_covered", "not_recorded", "zero"], "reported")
    saved_table.to_csv(GTSM_OUTPUT, index=False)
    log.info(f"[gtsm] {len(table):,} rows -> {GTSM_OUTPUT}; {len(table.index[table[gap_cols].eq('not_extracted').any(axis=1)]):,} not yet read")


def model__ibtracs__holland_wind(storm: pd.DataFrame):
    """Holland's (1980) wind (m/s) around each track point within FIELD_KM of the area, the highest at each cell; None without a point with a wind."""
    images = []
    for _, point in storm[storm["km"] <= FIELD_KM].iterrows():
        vmax_kt = point["wind_kt"]
        if pd.isna(vmax_kt):
            continue
        vmax, rmw = vmax_kt * 0.5144, point["USA_RMW"] * 1.852 if pd.notna(point.get("USA_RMW")) else DEFAULT_RMW_KM
        pressure = point["USA_PRES"] if pd.notna(point.get("USA_PRES")) else point.get("WMO_PRES")
        outer = point["USA_POCI"] if pd.notna(point.get("USA_POCI")) else 1010
        b = float(np.clip(vmax ** 2 * AIR_DENSITY * np.e / ((outer - pressure) * 100), *B_RANGE)) if pd.notna(pressure) and outer > pressure else DEFAULT_B
        r_km = ee.FeatureCollection([ee.Feature(ee.Geometry.Point([point["lon"], point["lat"]]))]).distance(FIELD_KM * 1000).unmask(FIELD_KM * 1000).divide(1000).max(0.5)
        ratio = r_km.pow(-1).multiply(rmw).pow(b)
        images.append(ratio.multiply(ratio.multiply(-1).add(1).exp()).sqrt().multiply(vmax))
    return ee.ImageCollection(images).max() if images else None


def extract__era5_srtm_ghsl_gpw_imerg_merra2_lecz_ibtracs_emdat_geodisasters__layers(events: pd.DataFrame, areas_file: Path, surge_file: Path, output: Path):
    """Each storm x country's (or unit's) Earth Engine raw layers (its subtype's), LECZ, footprints, area vulnerability and best track over its area and window -> output."""
    key_file = BASE_DIR / "secrets" / "gee_key.json"
    fields = [field for layer_fields in FIELDS_BY_LAYER.values() for field in layer_fields]
    events = events[events["coord_source"].notna()].reset_index(drop=True)
    events = events.merge(pd.read_csv(surge_file, usecols=[*KEYS, "raw__gtsm__surge__metres__max"], dtype={"disasterno": str}), on=KEYS, how="left")
    # Slivers below 1e-8 square degrees dropped: Earth Engine can read them as the whole planet
    areas = gpd.read_file(areas_file).set_index(KEYS).geometry.apply(
        lambda polygon: MultiPolygon([part for part in polygon.geoms if part.area >= 1e-8]) if polygon.geom_type == "MultiPolygon" else polygon)
    assert events.loc[events["coord_source"] == "geodisasters", KEYS].apply(tuple, axis=1).isin(areas.index).all()
    service_key = json.loads(key_file.read_text())
    ee.Initialize(credentials=ee.ServiceAccountCredentials(service_key["client_email"], str(key_file)), project=service_key["project_id"])
    wind_asset, rain_asset = f"projects/{service_key['project_id']}/{WIND_P98_ASSET}", f"projects/{service_key['project_id']}/{RAIN_MAX_ASSET}"
    first_day, world = ee.Date("1991-01-01"), ee.Geometry.Rectangle([-180, -90, 180, 90], None, False)
    # The first run on a new Earth Engine project starts building the two 1991-2020 maps there (once) and extracts meanwhile
    building = {operation["metadata"].get("description") for operation in ee.data.listOperations() if operation["metadata"].get("state") in ("PENDING", "RUNNING")}
    if not ee.data.getInfo(wind_asset) and "era5_wind_p98" not in building:
        hourly = ee.ImageCollection(ERA5)
        daily_max = lambda day: hourly.filterDate(first_day.advance(day, "day"), first_day.advance(ee.Number(day).add(1), "day")).map(
            lambda image: image.select("u_component_of_wind_10m").hypot(image.select("v_component_of_wind_10m")).rename("wind10m")).max()
        p98 = ee.ImageCollection(ee.List.sequence(0, 10956).map(daily_max)).reduce(ee.Reducer.percentile([98])).rename("wind_p98").toFloat()
        if not ee.data.getInfo(wind_asset.rsplit("/", 1)[0]):
            ee.data.createAsset({"type": "FOLDER"}, wind_asset.rsplit("/", 1)[0])
        ee.batch.Export.image.toAsset(image=p98, description="era5_wind_p98", assetId=wind_asset, scale=ERA5_SCALE_M, crs="EPSG:4326", region=world, maxPixels=1e10).start()
        building.add("era5_wind_p98")
    if not ee.data.getInfo(rain_asset) and "era5_rain_max" not in building:
        rain_hours = ee.ImageCollection(ERA5).select("total_precipitation")
        daily_rain = lambda day: rain_hours.filterDate(first_day.advance(day, "day"), first_day.advance(ee.Number(day).add(1), "day")).sum()
        wettest = ee.ImageCollection(ee.List.sequence(0, 10956).map(daily_rain)).max().rename("rain_max").toFloat()
        ee.batch.Export.image.toAsset(image=wettest, description="era5_rain_max", assetId=rain_asset, scale=ERA5_SCALE_M, crs="EPSG:4326", region=world, maxPixels=1e10).start()
        building.add("era5_rain_max")
    ready = {}

    def has__map(asset: str) -> bool:
        """Whether a 1991-2020 map exists yet, asked again at most every 5 minutes until it does."""
        found, asked = ready.get(asset, (False, 0))
        if not found and time.time() - asked > 300:
            ready[asset] = bool(ee.data.getInfo(asset)), time.time()
        return ready[asset][0]

    for name, asset, unread in [("era5_wind_p98", wind_asset, "footprint__era5__wind_98th_percentile__metres_per_second__mean"), ("era5_rain_max", rain_asset, "footprint__era5__record_rain__people__sum")]:
        if not has__map(asset):
            log.info(f"[gee] ONE-TIME SETUP, NOT AN ERROR: the 1991-2020 map {asset} is being built in your Earth Engine project (task {name}, "
                     f"about 1-5 hours on Google's servers, https://code.earthengine.google.com/tasks). The extraction goes on meanwhile; rows read before "
                     f"it exists leave {unread} not_extracted, and running this script again afterwards reads only those rows")
    era5_end = pd.Timestamp(ee.ImageCollection(ERA5).limit(1, "system:time_start", False).first().get("system:time_start").getInfo(), unit="ms").normalize() + pd.Timedelta(days=1)
    # The table: one row per storm x country; every value read before is kept (a new field not_extracted), a row reads again only its layers in RESUME_GAPS
    columns = ["area_km2", "buffer_km", "area_land_frac", "ghsl_epoch", "ghsl_extrapolated", "hazard_share_basis", *fields, *[f"{field}_gap" for field in fields], "gee_date"]
    table = pd.DataFrame(index=pd.MultiIndex.from_frame(events[KEYS].astype(str)), columns=columns, dtype=object)
    gap_cols = [column for column in columns if column.endswith("_gap")]
    table[gap_cols] = "not_extracted"
    if output.exists():
        previous = pd.read_csv(output, dtype={"disasterno": str, "iso3": str}, low_memory=False).set_index(KEYS)
        previous = previous.reindex(columns=columns).fillna({column: "not_extracted" for column in gap_cols if column not in previous.columns})
        kept = previous.index.intersection(table.index)
        table.loc[kept] = previous.loc[kept].to_numpy()
        # Best tracks read by the earlier rule (EM-DAT's name, else the closest), and units left without one whose record now has a CLIMADA track, are read again
        record_sid = events.astype({key: str for key in KEYS}).set_index(KEYS)["record_track_sid"].reindex(table.index)
        old_rule = table["track_method"].notna() & ~table["track_method"].astype("string").str.startswith("eberenz").fillna(False)
        stale = table.index[old_rule | (table["track_method_gap"].eq("no_track_match") & record_sid.notna())]
        table.loc[stale, FIELDS_BY_LAYER["track"]] = None
        table.loc[stale, [f"{field}_gap" for field in FIELDS_BY_LAYER["track"]]] = "not_extracted"
    # The footprints, area vulnerability and best track come from one request: read together
    together = {*FOOTPRINTS, "track", *MEAN_LAYERS}

    # Each row's layers to read, all at once: those whose gap is in RESUME_GAPS, the footprints, area vulnerability and best track together
    resume = pd.DataFrame({layer: table[f"{layer_fields[0]}_gap"].isin(RESUME_GAPS) for layer, layer_fields in FIELDS_BY_LAYER.items()})
    todo = {key: layers | together if layers & together else layers for key, layers in zip(resume.index, ({*resume.columns[flags]} for flags in resume.to_numpy()))}

    rows = events[pd.MultiIndex.from_frame(events[KEYS].astype(str)).isin(table.index[table[gap_cols].isin(RESUME_GAPS).any(axis=1)])]
    rows = rows.sort_values("deaths", ascending=False, na_position="last")
    log.info(f"[gee] {len(rows):,} of {len(events):,} rows to read")
    merit = ee.Image(MERIT).select("dem")
    # Distance to the sea (MERIT masks it), within LOW_KM; farther is masked, so not low-lying
    sea_m = merit.mask().Not().distance(ee.Kernel.euclidean(LOW_KM * 1000, "meters"))

    def read__row(row, todo: set) -> tuple:
        """One row's layers in todo (raw layers, LECZ, footprints, area vulnerability, best track) and their gaps."""
        layers, year = LAYERS[row["disaster_subtype"]] + tuple(FOOTPRINTS) + (("track",) if row["disaster_subtype"] in TRACK_SUBTYPES else ()), int(row["year"])
        latitude, longitude = float(row["coord_lat"]), ((float(row["coord_lon"]) + 180) % 360) - 180
        gaps, data = {}, {}
        # The area: the units; else a buffer around the coordinate, shrunk 10 km at a time (to 5 km) until half is land
        land = ee.ImageCollection(WORLDCOVER).first().neq(80).unmask(0).rename("land")
        unit, buffer_m = areas.get((row["disasterno"], row["iso3"])), None
        if unit is not None and unit.bounds[2] - unit.bounds[0] <= 180:
            area = ee.Geometry(mapping(unit), None, False)
            land_frac = land.reduceRegion(ee.Reducer.mean(), area, LAND_SCALE_M, maxPixels=MAX_PIXELS).get("land").getInfo()
            shapely_area = unit
        else:
            point = ee.Geometry.Point([longitude, latitude])
            start_radius = (max(MIN_BUFFER_M, min(int(math.sqrt(row["unit_area_km2"] * 1e6 / math.pi)), MAX_BUFFER_M))
                            if pd.notna(row["unit_area_km2"]) and row["unit_area_km2"] > 0 else DEFAULT_BUFFER_M)
            radii = list(range(start_radius, MIN_BUFFER_M, -10_000)) + [MIN_BUFFER_M]
            fractions = dict(zip(radii, land.reduceRegions(ee.FeatureCollection([ee.Feature(point.buffer(radius)) for radius in radii]), ee.Reducer.mean(),
                                                           scale=max(100, start_radius // 150)).aggregate_array("mean").getInfo()))
            buffer_m = next((radius for radius in radii if (fractions.get(radius) or 0) >= 0.5), MIN_BUFFER_M)
            area, land_frac = point.buffer(buffer_m), fractions.get(buffer_m)
            shapely_area = Point(longitude, latitude).buffer(buffer_m / 111_000)
        area_m2 = area.area(maxError=1000).getInfo()
        scale = lambda native: native if area_m2 >= 4 * native ** 2 else SMALL_AREA_SCALE_M
        has_window = pd.notna(row["window_start"])
        start, end = (row["window_start"].strftime("%Y-%m-%d"), row["window_end"].strftime("%Y-%m-%d")) if has_window else (None, None)
        for layer in layers:
            if layer in LAND_LAYERS and not land_frac:
                gaps[layer] = "coord_off_land"
            elif layer in DAILY_LAYERS and not has_window:
                gaps[layer] = "no_event_date"
            elif ((layer == "srtm" and not -56 <= latitude <= 60) or (layer.startswith("chirps") and abs(latitude) > 50) or (layer == "lowland" and not -59.49 <= latitude <= 84)
                  or (layer.removesuffix("_fp") in ("imerg", "persiann") and abs(latitude) > PRECIP_MAX_LATITUDE)
                  or (layer.startswith("imerg") and row["window_start"] < IMERG_FIRST_DAY)):
                gaps[layer] = "outside_coverage"
            elif layer in ("windloss", "exposure", "era5_fp", "windloss_fp", "snow") and row["window_end"] > era5_end:
                gaps[layer] = "not_yet_available"
            elif layer == "windloss_fp" and not has__map(wind_asset):
                gaps[layer] = "not_extracted"
        wanted = (set(layers) - set(gaps)) & todo
        ghsl_year = min(GHSL_EPOCHS, key=lambda epoch: abs(epoch - year))
        people = ee.Image(f"CIESIN/GPWv411/GPW_Population_Count/gpw_v4_population_count_rev11_{min(GPW_YEARS, key=lambda gpw_year: abs(gpw_year - year))}_30_sec")
        everyone = people.unmask(0)
        hourly = ee.ImageCollection(ERA5).filterDate(start, end) if has_window else None
        wind = lambda image: image.select("u_component_of_wind_10m").hypot(image.select("v_component_of_wind_10m")).rename("wind10m")
        stats = lambda image, reducer, scale, region=area, collection=hourly: ee.Dictionary({"n": collection.size(), "s": ee.Algorithms.If(
            collection.size().gt(0), image.reduceRegion(reducer, region, scale, maxPixels=MAX_PIXELS), ee.Dictionary({}))})
        max_mean = ee.Reducer.max().combine(ee.Reducer.mean(), sharedInputs=True)
        people_sum = lambda image: image.reduceRegion(ee.Reducer.sum(), area, crs=people.projection(), maxPixels=MAX_PIXELS, tileScale=16)
        # GHSL's built share and people per 100 m square, averaged to 1 km, times the area
        per_square = lambda image: image.divide(100 * 100).unmask(0).setDefaultProjection(image.projection()).reduceResolution(ee.Reducer.mean(), maxPixels=65535).reduceRegion(
            ee.Reducer.mean(), area, LAND_SCALE_M, maxPixels=MAX_PIXELS)
        requests = {}
        if "ghsl" in wanted:
            requests["ghsl"] = per_square(ee.Image(f"JRC/GHSL/P2023A/GHS_BUILT_S/{ghsl_year}").select("built_surface"))
        if "ghslpop" in wanted:
            requests["ghslpop"] = per_square(ee.Image(f"JRC/GHSL/P2023A/GHS_POP/{ghsl_year}").select("population_count"))
        if "era5" in wanted:
            requests["era5"] = stats(ee.Image.cat(hourly.select("mean_sea_level_pressure").min(), hourly.select("total_precipitation").sum(), hourly.map(wind).max(),
                                                  hourly.select("minimum_2m_temperature_since_previous_post_processing").min().rename("t2m_min")),
                                     ee.Reducer.min().combine(ee.Reducer.max(), sharedInputs=True), scale(ERA5_SCALE_M))
        if "windloss" in wanted:
            # The unit's people (GPW); the wind ratio and storm-loss index were removed on 2026-12-25, as they repeat the raw wind and the footprints
            requests["windloss"] = ee.Dictionary({"n": hourly.size(), "s": ee.Dictionary({"gpw": people_sum(people).get("population_count")})})
        if "exposure" in wanted:
            peak_wind, window_rain = hourly.map(wind).max(), hourly.select("total_precipitation").sum()
            exposed = ee.Image.cat(*[everyone.updateMask(peak_wind.gte(threshold)).rename(band) for band, threshold in EXPOSURE_WIND_MS.items()],
                                   everyone.updateMask(window_rain.gte(EXPOSURE_RAIN_M)).rename("rain100"))
            requests["exposure"] = ee.Dictionary({"n": hourly.size(), "s": ee.Algorithms.If(hourly.size().gt(0), people_sum(exposed), ee.Dictionary({}))})
        if "convective" in wanted:
            # Each hour's CAPE and shear (500 and 850 hPa against 10 m), the window's highest; convective rain summed (the totals index and WMAXSHEAR removed on 2026-12-25;
            # WMAXSHEAR still defines the severe-convection footprint)
            def convective(image):
                """One hour's convective ingredients."""
                cape = image.select("convective_available_potential_energy").rename("cape")
                shear = lambda level: image.select(f"u_component_of_wind_{level}hPa").subtract(image.select("u_component_of_wind_10m")).hypot(
                    image.select(f"v_component_of_wind_{level}hPa").subtract(image.select("v_component_of_wind_10m"))).rename(f"shear{level}")
                return ee.Image.cat(cape, shear(500), shear(850))
            requests["convective"] = stats(hourly.map(convective).max().addBands(hourly.select("convective_precipitation").sum().rename("conv_precip")), max_mean, scale(ERA5_SCALE_M))
        if "waves" in wanted:
            requests["waves"] = stats(hourly.select(["significant_height_of_combined_wind_waves_and_swell"]).max(), max_mean, scale(WAVE_SCALE_M), area.buffer(50_000, 1000))
        if "rainrate" in wanted:
            requests["rainrate"] = stats(hourly.select("maximum_total_precipitation_rate_since_previous_post_processing").max().rename("rate"), max_mean, scale(ERA5_SCALE_M))
        if "gust" in wanted:
            requests["gust"] = stats(hourly.select("wind_gust_since_previous_post_processing_10m").max().rename("gust"), max_mean, scale(ERA5_SCALE_M))
        if "ground" in wanted or "soil" in wanted:
            fixed = ee.Image(ee.ImageCollection(ERA5).filterDate("2000-01-01").first())
            era5_land = fixed.select("land_sea_mask").gt(LAND_MASK)
        if "ground" in wanted:
            requests["ground"] = fixed.select(GROUND_BANDS).updateMask(era5_land).reduceRegion(ee.Reducer.mean(), area, scale(ERA5_SCALE_M), maxPixels=MAX_PIXELS)
        if "soil" in wanted and has_window:
            # The soil water before the storm: 00 UTC of the window's first day
            requests["soil"] = ee.Image(hourly.first()).select([SOIL_BAND]).updateMask(era5_land).reduceRegion(ee.Reducer.mean(), area, scale(ERA5_SCALE_M), maxPixels=MAX_PIXELS)
        if "dust" in wanted:
            dust = ee.ImageCollection(MERRA2).filterDate(start, end)
            requests["dust"] = stats(dust.select(["DUSMASS", "DUEXTTAU"]).max(), max_mean, scale(WAVE_SCALE_M), collection=dust)
        if "chirps" in wanted:
            days = ee.ImageCollection(CHIRPS).filterDate(start, end)
            requests["chirps"] = stats(days.select("precipitation").sum(), ee.Reducer.max(), scale(CHIRPS_SCALE_M), collection=days)
        if "imerg" in wanted:
            imerg = ee.ImageCollection(IMERG).filterDate(start, end).select("precipitation")
            requests["imerg"] = stats(imerg.sum().multiply(0.5).rename("total").addBands(imerg.max().rename("rate")), ee.Reducer.max(), scale(ERA5LAND_SCALE_M), collection=imerg)
        if "persiann" in wanted:
            persiann = ee.ImageCollection(PERSIANN).filterDate(start, end).select("precipitation")
            requests["persiann"] = stats(persiann.sum(), ee.Reducer.max(), scale(ERA5_SCALE_M), collection=persiann)
        results = {}
        try:
            results = ee.Dictionary(requests).getInfo() if requests else {}
        except Exception as error:
            log.warning(f"  [{row['disasterno']}] GEE request: {error}; each layer on its own")
            for layer, request in requests.items():
                try:
                    results[layer] = ee.Dictionary({layer: request}).getInfo()[layer]
                except Exception as error:
                    log.warning(f"  [{row['disasterno']}] GEE {layer}: {error}")
                    gaps[layer] = "error"
        # Units: Pa -> hPa, m -> mm, K -> C, kg m-2 s-1 -> mm/h, kg -> ug; built share x area -> km2
        value = lambda statistics, name, factor=1, digits=1, offset=0: None if statistics.get(name) is None else round(float(statistics.get(name)) * factor + offset, digits)
        convert = {                   "ghsl": lambda s: {"raw__ghsl__built_up__square_kilometres__sum": value(s, "built_surface", area_m2 / 1e6, 3)},
                   "ghslpop": lambda s: {"raw__ghsl__population__people__sum": value(s, "population_count", area_m2, 0)},
                   "era5": lambda s: {"raw__era5__sea_level_pressure__hectopascals__min": value(s, "mean_sea_level_pressure_min", 0.01),
                                      "raw__era5__precipitation__millimetres__max": value(s, "total_precipitation_max", 1000), "raw__era5__wind__metres_per_second__max": value(s, "wind10m_max"),
                                      "raw__era5__temperature__celsius__min": value(s, "t2m_min_min", offset=-273.15)},
                   "windloss": lambda s: {"raw__gpw__population__people__sum": value(s, "gpw", 1, 0)},
                   "exposure": lambda s: {field: value(s, band, 1, 0) for band, field in zip(("wind17", "wind25", "wind33", "rain100"), FIELDS_BY_LAYER["exposure"])},
                   "convective": lambda s: {"raw__era5__convective_available_potential_energy__joules_per_kilogram__max": value(s, "cape_max", 1, 0), "raw__era5__wind_shear_500_hectopascals__metres_per_second__max": value(s, "shear500_max"),
                                            "raw__era5__wind_shear_850_hectopascals__metres_per_second__max": value(s, "shear850_max"),
                                            "raw__era5__convective_precipitation__millimetres__max": value(s, "conv_precip_max", 1000)},
                   "waves": lambda s: {"raw__era5__wave_height__metres__max": value(s, "significant_height_of_combined_wind_waves_and_swell_max", 1, 2)},
                   "rainrate": lambda s: {"raw__era5__precipitation_rate__millimetres_per_hour__max": value(s, "rate_max", 3600)},
                   "gust": lambda s: {"raw__era5__gust__metres_per_second__max": value(s, "gust_max")},
                   "ground": lambda s: {field: value(s, band, 1, 4) for band, field in zip(GROUND_BANDS, FIELDS_BY_LAYER["ground"])},
                   "soil": lambda s: {FIELDS_BY_LAYER["soil"][0]: value(s, SOIL_BAND, 1, 3)},
                   "dust": lambda s: {"raw__merra2__dust_surface_concentration__micrograms_per_cubic_metre__max": value(s, "DUSMASS_max", 1e9), "raw__merra2__dust_optical_depth__unitless__max": value(s, "DUEXTTAU_max", 1, 3)},
                   "chirps": lambda s: {"raw__chirps__precipitation__millimetres__max": value(s, "precipitation")},
                   "imerg": lambda s: {"raw__imerg__precipitation__millimetres__max": value(s, "total"), "raw__imerg__precipitation_rate__millimetres_per_hour__max": value(s, "rate")},
                   "persiann": lambda s: {"raw__persiann__precipitation__millimetres__max": value(s, "precipitation")}}
        for layer, result in results.items():
            data.update(convert[layer](result.get("s", result)))
            if layer == "era5":
                data["raw__era5__window__hours__count"] = result.get("n")
            if result.get("n") == 0:
                gaps[layer] = "not_yet_available"

        # Low-lying land from the LECZ grid on disk, each cell weighted by its true size
        if "lowland" in wanted:
            try:
                with rasterio.open(LECZ) as lecz:
                    cells, cell_transform = rasterio.mask.mask(lecz, [mapping(unit if buffer_m is None else shape(area.getInfo()))], crop=True, filled=False)
                weight = np.cos(np.radians(cell_transform.f + cell_transform.e * (np.arange(cells.shape[1]) + 0.5)))[:, None] * ~np.ma.getmaskarray(cells[0])
                land_cells = (weight * np.isin(cells[0].data, LECZ_LAND)).sum()
                data["raw__lecz__land_below_10_metres__fraction__share"] = round(float((weight * np.isin(cells[0].data, LECZ_BELOW_10M)).sum() / land_cells), 3) if land_cells else None
            except Exception as error:
                log.warning(f"  [{row['disasterno']}] LECZ: {error}")
                gaps["lowland"] = "error"

        if todo & together:
            # Footprints: people under each hazard above its thresholds
            masks, tc_wind = {}, None
            gaps |= {group: "not_applicable" for group, layer in FOOTPRINT_LAYERS.items() if layer not in layers}
            if "track" not in layers:
                gaps["fp_tc_wind"] = gaps["track"] = "not_applicable"
            elif not has_window:
                gaps["fp_tc_wind"] = gaps["track"] = "no_event_date"
            else:
                # The record's CLIMADA track (run2), its IBTrACS points in the window within TRACK_KM of the unit; Holland's wind profile at each point
                properties = ["SID", "NAME", "BASIN", "ISO_TIME", "USA_WIND", "WMO_WIND", "USA_PRES", "WMO_PRES", "USA_POCI", "USA_RMW", "USA_ROCI",
                              "USA_R34_NE", "USA_R34_SE", "USA_R34_SW", "USA_R34_NW", "STORM_SPEED"]
                near = ee.FeatureCollection(IBTRACS).filter(ee.Filter.eq("SID", str(row["record_track_sid"]))).filterBounds(area.buffer(TRACK_KM * 1000, 5000)).select(
                    properties).getInfo()["features"] if pd.notna(row["record_track_sid"]) else []
                # Earth Engine leaves an empty property out: every property a column
                track = pd.DataFrame([dict(feature["properties"], lon=feature["geometry"]["coordinates"][0], lat=feature["geometry"]["coordinates"][1]) for feature in near],
                                     columns=[*properties, "lon", "lat"])
                if len(track):
                    track = track[pd.to_datetime(track["ISO_TIME"]).between(row["window_start"], row["window_end"])].copy()
                if len(track):
                    track["km"] = [shapely_area.distance(Point(lon, lat)) * 111 for lon, lat in zip(track["lon"], track["lat"])]
                    sid = row["record_track_sid"]
                    storm = track.copy()
                    storm["wind_kt"] = pd.to_numeric(storm["USA_WIND"], errors="coerce").fillna(pd.to_numeric(storm["WMO_WIND"], errors="coerce"))
                    closest = storm[storm["km"] == storm["km"].min()].sort_values("wind_kt", ascending=False, na_position="last").iloc[0]
                    # The whole track: strongest wind, lowest pressure, highest Saffir-Simpson category, first and last time
                    whole = ee.FeatureCollection(IBTRACS).filter(ee.Filter.eq("SID", sid))
                    whole = ee.Dictionary({"usa_wind": whole.aggregate_max("USA_WIND"), "wmo_wind": whole.aggregate_max("WMO_WIND"), "usa_pres": whole.aggregate_min("USA_PRES"),
                                           "wmo_pres": whole.aggregate_min("WMO_PRES"), "sshs": whole.aggregate_max("USA_SSHS"), "times": whole.aggregate_array("ISO_TIME")}).getInfo()
                    times = pd.to_datetime(pd.Series(whole["times"]))
                    r34 = closest.reindex(["USA_R34_NE", "USA_R34_SE", "USA_R34_SW", "USA_R34_NW"]).astype(float)
                    data |= {"track_sid": sid, "track_name": closest["NAME"], "track_basin": closest["BASIN"],
                             "track_method": row["record_track_method"],
                             "raw__ibtracs__distance__kilometres__closest": round(float(closest["km"]), 1), "raw__ibtracs__wind__knots__closest": closest["wind_kt"],
                             "raw__ibtracs__radius_of_maximum_wind__nautical_miles__closest": closest.get("USA_RMW"), "raw__ibtracs__radius_of_outermost_closed_isobar__nautical_miles__closest": closest.get("USA_ROCI"),
                             "raw__ibtracs__radius_of_34_knot_wind_largest_quadrant__nautical_miles__closest": r34.max() if r34.notna().any() else None, "raw__ibtracs__translation_speed__knots__closest": closest.get("STORM_SPEED"),
                             "raw__ibtracs__wind__knots__lifetime_max": whole.get("usa_wind") or whole.get("wmo_wind"),
                             "raw__ibtracs__pressure__millibars__lifetime_min": whole.get("usa_pres") or whole.get("wmo_pres"), "raw__ibtracs__saffir_simpson_category__category__lifetime_max": whole.get("sshs"),
                             "raw__ibtracs__duration__hours__lifetime": round((times.max() - times.min()) / pd.Timedelta(hours=1), 1)}
                    tc_wind = model__ibtracs__holland_wind(storm)
                else:
                    gaps["track"] = "no_track_match"
                if tc_wind is not None:
                    masks |= {name: tc_wind.gte(v) for name, v in zip(FOOTPRINTS["fp_tc_wind"], WIND_MS.values())}
                else:
                    gaps["fp_tc_wind"] = "no_track"
            days = pd.date_range(row["window_start"], row["window_end"], freq="D", inclusive="left") if has_window else []
            day_range = lambda day: (day.strftime("%Y-%m-%d"), (day + pd.Timedelta(days=1)).strftime("%Y-%m-%d"))
            for group in [group for group in ["fp_gust", "fp_rain_record", "fp_snow", "fp_convective"] if group not in gaps]:
                if not has_window:
                    gaps[group] = "no_event_date"
                elif row["window_end"] > era5_end:
                    gaps[group] = "not_yet_available"
            if "fp_rain_record" not in gaps and not has__map(rain_asset):
                gaps["fp_rain_record"] = "not_extracted"
            if "fp_gust" not in gaps:
                gust = hourly.select("wind_gust_since_previous_post_processing_10m").max()
                masks |= {name: gust.gte(v) for name, v in zip(FOOTPRINTS["fp_gust"], GUST_MS.values())}
            if "fp_rain_record" not in gaps:
                # IMD's exceptionally heavy rain: the window's wettest ERA5 day at or above the place's wettest day of 1991-2020
                wettest = ee.ImageCollection([hourly.filterDate(*day_range(day)).select("total_precipitation").sum() for day in days]).max()
                masks["footprint__era5__record_rain__people__sum"] = wettest.gte(ee.Image(rain_asset))
            if "fp_convective" not in gaps:
                # A severe thunderstorm environment at any hour of the window: WMAXSHEAR, the root of twice CAPE times the 10 m-500 hPa shear
                wmaxshear = hourly.map(lambda image: image.select("convective_available_potential_energy").multiply(2).sqrt().multiply(
                    image.select("u_component_of_wind_500hPa").subtract(image.select("u_component_of_wind_10m")).hypot(
                        image.select("v_component_of_wind_500hPa").subtract(image.select("v_component_of_wind_10m"))))).max()
                masks["footprint__era5__severe_convection__people__sum"] = wmaxshear.gte(WMAXSHEAR_SEVERE)
            if "fp_snow" not in gaps:
                snowfall = hourly.select("snowfall").sum()
                masks |= {name: snowfall.gte(v) for name, v in zip(FOOTPRINTS["fp_snow"], SNOW_M.values())}
            if "fp_rain" in gaps:
                pass
            elif not has_window:
                gaps["fp_rain"] = "no_event_date"
            elif row["window_start"] < IMERG_FIRST_DAY or abs(latitude) > PRECIP_MAX_LATITUDE:
                gaps["fp_rain"] = "outside_coverage"
            else:
                # IMD's classes on the window's wettest IMERG day (half-hourly mm/h x 0.5 h)
                imerg = ee.ImageCollection(IMERG).select("precipitation")
                wettest_imerg = ee.ImageCollection([imerg.filterDate(*day_range(day)).sum().multiply(0.5) for day in days]).max()
                masks |= {name: wettest_imerg.gte(v) for name, v in zip(FOOTPRINTS["fp_rain"], RAIN_MM.values())}
            if "footprint__gtsm__surge__people__sum" in gaps:
                pass
            elif pd.isna(row["raw__gtsm__surge__metres__max"]) or row["raw__gtsm__surge__metres__max"] <= 0:
                gaps["footprint__gtsm__surge__people__sum"] = "not_applicable"
            else:
                masks["footprint__gtsm__surge__people__sum"] = merit.lte(row["raw__gtsm__surge__metres__max"]).And(sea_m.lte(SURGE_KM * 1000))
            if "fp_low" not in gaps:
                masks["footprint__merit__land_below_10_metres__people__sum"] = merit.lte(LOW_M).And(sea_m.lte(LOW_KM * 1000))
            # Area vulnerability: GDP per capita (admin 2) and HDI (its 2015 map after 2015) weighted by people; the mean RWI of the area's cells
            gdp, hdi = ee.Image(GDP).select(f"PPP_{min(year, 2022)}"), ee.Image(HDI).select(f"b{min(year, 2015) - 1989}")
            weighted = [everyone.multiply(gdp).rename("gdp_w"), everyone.updateMask(gdp.mask()).rename("gdp_p"), everyone.multiply(hdi).rename("hdi_w"), everyone.updateMask(hdi.mask()).rename("hdi_p")]
            stack = ee.Image.cat([everyone.updateMask(mask).rename(name) for name, mask in masks.items()] + weighted)
            # The means are read only inside the main hazard's footprint (below)
            means = {"srtm": (ee.Image(SRTM).select("elevation"), LAND_SCALE_M), "windloss_fp": (ee.Image(wind_asset).select("wind_p98"), scale(ERA5_SCALE_M))}
            if has_window:
                land_days, persiann_days = ee.ImageCollection(ERA5LAND).filterDate(start, end), ee.ImageCollection(PERSIANN).filterDate(start, end)
                means |= {"snow": (hourly.select("snowfall").sum().addBands(land_days.select("snow_depth_max").max().rename("depth")), scale(ERA5LAND_SCALE_M)),
                          "era5_fp": (hourly.select("total_precipitation").sum(), scale(ERA5_SCALE_M)),
                          "imerg_fp": (ee.ImageCollection(IMERG).filterDate(start, end).select("precipitation").sum().multiply(0.5), scale(ERA5LAND_SCALE_M)),
                          "persiann_fp": (persiann_days.select("precipitation").sum(), scale(ERA5_SCALE_M)),
                          "chirps_fp": (ee.ImageCollection(CHIRPS).filterDate(start, end).select("precipitation").sum(), scale(CHIRPS_SCALE_M))}
            mean_layers = [layer for layer in MEAN_LAYERS if layer in wanted]
            candidates = [name for name in MAIN_HAZARDS if name in masks]
            if not candidates:
                gaps |= {layer: "no_hazard_map" for layer in mean_layers}
            try:
                request = {"sums": people_sum(stack), "rwi": ee.FeatureCollection(RWI).filterBounds(area).aggregate_mean("rwi")}
                if tc_wind is not None:
                    request["tc_wind"] = tc_wind.rename("w").reduceRegion(ee.Reducer.max(), area, 5000, maxPixels=MAX_PIXELS).get("w")
                result = ee.Dictionary(request).getInfo()
                sums = result["sums"]
                # The main hazard's footprint: the first of MAIN_HAZARDS that reached someone in the area
                main = next((name for name in candidates if sums.get(name)), None)
                if main:
                    result |= ee.Dictionary({"means": ee.Dictionary({layer: means[layer][0].updateMask(masks[main]).reduceRegion(ee.Reducer.mean(), area, means[layer][1], maxPixels=MAX_PIXELS)
                                                                     for layer in mean_layers})}).getInfo()
                data |= {name: round(float(sums.get(name) or 0)) for name in masks}
                data["index__kummu__gross_domestic_product_per_capita__dollars__population_mean"] = round(sums["gdp_w"] / sums["gdp_p"]) if sums.get("gdp_p") else None
                data["index__kummu__human_development__unitless__population_mean"] = round(sums["hdi_w"] / sums["hdi_p"], 3) if sums.get("hdi_p") else None
                data["index__meta__relative_wealth__unitless__mean"] = None if result.get("rwi") is None else round(float(result["rwi"]), 3)
                data["raw__ibtracs__holland_wind__knots__max"] = None if result.get("tc_wind") is None else round(float(result["tc_wind"]) * 1.944, 1)
                # Units: m -> mm, as the maxima; an empty footprint leaves the mean empty
                found = result.get("means", {})
                mean = lambda layer, band, factor=1, digits=1: None if found.get(layer, {}).get(band) is None else round(float(found[layer][band]) * factor, digits)
                data |= {"footprint__srtm__elevation__metres__mean": mean("srtm", "elevation"), "footprint__era5__wind_98th_percentile__metres_per_second__mean": mean("windloss_fp", "wind_p98"),
                         "footprint__era5__snowfall__millimetres__mean": mean("snow", "snowfall", 1000), "footprint__era5_land__snow_depth__metres__mean": mean("snow", "depth", 1, 2),
                         "footprint__era5__precipitation__millimetres__mean": mean("era5_fp", "total_precipitation", 1000), "footprint__imerg__precipitation__millimetres__mean": mean("imerg_fp", "precipitation"),
                         "footprint__persiann__precipitation__millimetres__mean": mean("persiann_fp", "precipitation"), "footprint__chirps__precipitation__millimetres__mean": mean("chirps_fp", "precipitation")}
                gaps |= {layer: "no_footprint" for layer in mean_layers if layer not in gaps and data[FIELDS_BY_LAYER[layer][0]] is None}
                gaps |= {group: "no_data" for group, field in [("area_gdp", "index__kummu__gross_domestic_product_per_capita__dollars__population_mean"), ("index__kummu__human_development__unitless__population_mean", "index__kummu__human_development__unitless__population_mean")] if data[field] is None}
                gaps |= {"index__meta__relative_wealth__unitless__mean": "outside_coverage"} if data["index__meta__relative_wealth__unitless__mean"] is None else {}
                data["hazard_share_basis"] = main
            except Exception as error:
                log.warning(f"  [{row['disasterno']}] footprints: {type(error).__name__}: {str(error)[:200]}")
                gaps |= {group: "error" for group in [*FOOTPRINTS, *mean_layers] if group not in gaps}
        for layer in wanted - set(FOOTPRINTS) - {"track", *MEAN_LAYERS}:
            if layer not in gaps and data.get(FIELDS_BY_LAYER[layer][0]) is None:
                gaps[layer] = "no_land_cell" if layer in {*LAND_LAYERS, "ground", "soil"} else "no_sea_cell" if layer == "waves" else "no_data"
        values = {"area_km2": round(area_m2 / 1e6, 1), "buffer_km": None if buffer_m is None else buffer_m / 1000,
                  "area_land_frac": None if land_frac is None else round(float(land_frac), 2), "ghsl_epoch": ghsl_year, "ghsl_extrapolated": int(year > LAST_GHSL_MAPPED_YEAR),
                  "gee_date": datetime.now().strftime("%Y-%m-%d"), **({"hazard_share_basis": data.get("hazard_share_basis")} if todo & together else {}),
                  **{column: data.get(field) if column == field else gaps.get(layer, None if layer in layers else "not_applicable")
                     for layer in todo for field in FIELDS_BY_LAYER[layer] for column in (field, f"{field}_gap")}}
        return (str(row["disasterno"]), str(row["iso3"])), values

    # 4 rows at once (Earth Engine's limit); a failed row keeps its gaps for the next run
    with ThreadPoolExecutor(4) as pool:
        jobs = [pool.submit(read__row, row, todo[(str(row["disasterno"]), str(row["iso3"]))]) for _, row in rows.iterrows()]
        for count, job in enumerate(tqdm(as_completed(jobs), total=len(jobs)), 1):
            try:
                key, values = job.result()
            except Exception as error:
                log.warning(f"  a row failed and stays not_extracted: {type(error).__name__}: {str(error)[:200]}")
                continue
            table.loc[key, list(values)] = list(values.values())
            if count % 50 == 0:
                save__gaps__statuses(table, output)
    save__gaps__statuses(table, output)
    log.info(f"[gee] {len(table):,} rows -> {output}; {int(table[gap_cols].isin(RESUME_GAPS).any(axis=1).sum()):,} rows with a layer still to read")
    waiting = [asset for asset in (wind_asset, rain_asset) if not ready[asset][0] and not ee.data.getInfo(asset)]
    if waiting:
        log.info(f"[gee] NOT AN ERROR: still being built in Earth Engine: {', '.join(waiting)}; when done, run this script again to fill only the rows that waited for it")


def prepare__geodisasters__units(events: pd.DataFrame) -> pd.DataFrame:
    """Each record's Geo-Disasters units as rows of their own ("<disasterno>#<n>"), with their record's columns, point and area -> UNIT_AREAS; the rows returned.
    UNIT_AREAS is reused while it is newer than the raw units and the cleaned EM-DAT."""
    events = events[events["coord_source"].eq("geodisasters")].assign(disasterno=lambda frame: frame["disasterno"].astype(str))
    point_columns = ["disasterno", "iso3", "record", "coord_lat", "coord_lon", "unit_area_km2"]
    inputs = [UNITS_RAW, BASE_DIR / "datasets" / "clean" / "emdat.csv"]
    if UNIT_AREAS.exists() and UNIT_AREAS.stat().st_mtime > max(path.stat().st_mtime for path in inputs) and set(point_columns) <= set(gpd.read_file(UNIT_AREAS, rows=1).columns):
        units = gpd.read_file(UNIT_AREAS, ignore_geometry=True, columns=point_columns)
        log.info(f"[units] {UNIT_AREAS.name} newer than its inputs: reused")
    else:
        units = build__geodisasters__units(events)
    rows = units[point_columns].merge(events.drop(columns=["disasterno", "coord_lat", "coord_lon", "unit_area_km2"]).assign(record=events["disasterno"]), on=["record", "iso3"])
    log.info(f"[units] {len(rows):,} units of {rows[['record', 'iso3']].drop_duplicates().shape[0]:,} storm x country areas -> {UNIT_AREAS.name}")
    return rows.reset_index(drop=True)


def build__geodisasters__units(events: pd.DataFrame) -> pd.DataFrame:
    """The units from the raw Geo-Disasters file: simplified, numbered, each with its point and geodesic area -> UNIT_AREAS."""
    from pyproj import Geod
    from shapely.geometry.polygon import orient
    # The units as the event areas take them: each its record's country (a unit coded as another country, not an EM-DAT alias of it, dropped)
    units = gpd.read_file(UNITS_RAW, columns=["DisNo.", "ISO", "admin_level", "ADM1_CODE", "ADM1_NAME", "ADM2_CODE", "ADM2_NAME"])
    record = units["DisNo."].str.strip()
    units = units[units["ISO"].isna() | units["ISO"].eq(record.str[-3:]) | units["ISO"].map(ISO_TO_EMDAT).eq(record.str[-3:])]
    units = units.assign(record=record.str[:-4], iso3=record.str[-3:]).rename(columns={"ADM1_CODE": "adm1_code", "ADM1_NAME": "adm1_name", "ADM2_CODE": "adm2_code",
                                                                                       "ADM2_NAME": "adm2_name"})
    units = units.merge(events[KEYS].rename(columns={"disasterno": "record"}), on=["record", "iso3"]).drop_duplicates(["record", "iso3", "admin_level", "adm1_code", "adm2_code"])
    units["geometry"] = units.geometry.simplify(0.01).make_valid()
    units = units[units.bounds["maxx"] - units.bounds["minx"] <= 180].sort_values(["record", "iso3", "admin_level", "adm1_code", "adm2_code"])
    units["disasterno"] = units["record"] + "#" + units.groupby(["record", "iso3"]).cumcount().add(1).astype(str)
    # Each unit's point inside its largest part and geodesic area, as a record's
    parts = units.geometry.explode(index_parts=True)
    part_areas = parts.apply(lambda polygon: Geod(ellps="WGS84").geometry_area_perimeter(orient(polygon))[0] / 1e6 if polygon.geom_type == "Polygon" else 0)
    point = parts.loc[part_areas.groupby(level=0).idxmax()].representative_point().droplevel(1).reindex(units.index)
    units = units.assign(coord_lat=point.y, coord_lon=point.x, unit_area_km2=part_areas.groupby(level=0).sum().round(1).reindex(units.index))
    units[["disasterno", "iso3", "record", "admin_level", "adm1_code", "adm1_name", "adm2_code", "adm2_name", "coord_lat", "coord_lon", "unit_area_km2", "geometry"]].to_file(
        UNIT_AREAS, driver="GPKG")
    return units


def merge__units__reads():
    """The units' Earth Engine and GTSM reads, each unit beside its record and its administrative codes -> unit_features.csv."""
    units = gpd.read_file(UNIT_AREAS, ignore_geometry=True, columns=["disasterno", "iso3", "record", "admin_level", "adm1_code", "adm1_name", "adm2_code", "adm2_name"])
    unit_read = pd.read_csv(UNIT_GEE_OUTPUT, dtype={"disasterno": str, "iso3": str}, low_memory=False).merge(
        pd.read_csv(UNIT_GTSM_OUTPUT, dtype={"disasterno": str, "iso3": str}), on=KEYS, how="left")
    unit_read = units.merge(unit_read, on=KEYS, validate="1:1").rename(columns={"disasterno": "unit", "record": "disasterno"})
    unit_read.to_csv(UNIT_OUTPUT, index=False)
    log.info(f"[units] unit_features: {len(unit_read):,} units of {unit_read[KEYS].drop_duplicates().shape[0]:,} storm x country areas -> {UNIT_OUTPUT.name}")


def agree__units__hazard():
    """Each record's agreement from its units' reads: the share of its units with people under its main hazard and of their people under it -> EVENT_POINTS."""
    units = pd.read_csv(UNIT_OUTPUT, usecols=[*KEYS, "raw__gpw__population__people__sum", *MAIN_HAZARDS], dtype={"disasterno": str, "iso3": str})
    # The record's main hazard: the first of MAIN_HAZARDS that reached someone in its units, else the first read in them
    sums = units.groupby(KEYS)[MAIN_HAZARDS].sum(min_count=1)
    basis = sums.gt(0).idxmax(axis=1).where(sums.gt(0).any(axis=1), sums.notna().idxmax(axis=1).where(sums.notna().any(axis=1))).rename("hazard_share_basis")
    units = units.join(basis, on=KEYS).dropna(subset=["hazard_share_basis"])
    units["hit"] = [row[name] for name, (_, row) in zip(units["hazard_share_basis"], units.iterrows())]
    units["population"] = units["raw__gpw__population__people__sum"].where(units["hit"].notna())
    record = units.groupby(KEYS).agg(read=("hit", "count"), hit_units=("hit", lambda hit: int((hit > 0).sum())), hit=("hit", "sum"), population=("population", "sum"))
    record["area_hazard_unit_share"] = (record["hit_units"] / record["read"]).where(record["read"] > 0).round(3)
    record["area_hazard_people_share"] = (record["hit"] / record["population"]).where(record["population"] > 0).clip(upper=1).round(3)
    fields = ["area_hazard_unit_share", "area_hazard_people_share"]
    points = pd.read_csv(EVENT_POINTS, dtype={"disasterno": str, "iso3": str})
    points = points.drop(columns=[column for column in points if column.startswith("area_hazard") or column in ["hazard_share_basis", "area_main_hazard_people_nearby", "area_grade"]])
    points = points.merge(basis.reset_index(), on=KEYS, how="left").merge(record[fields].reset_index(), on=KEYS, how="left")
    has_units = points.set_index(KEYS).index.isin(sums.index)
    for field in fields:
        points[f"{field}_gap"] = np.select([~has_units & points["coord_source"].eq("geodisasters"), ~has_units, points[field].isna()],
                                            ["crosses_date_line", "not_applicable", "no_hazard_map"], None)
    save__gaps__statuses(points.set_index(KEYS), EVENT_POINTS)
    log.info(f"[agreement] {int(points['area_hazard_unit_share'].notna().sum()):,} records with a share; gaps {points['area_hazard_unit_share_gap'].value_counts().to_dict()}")


def main():
    """EM-DAT storms with their windows: each unit's GTSM and Earth Engine reads, then each record's hazard agreement."""
    emdat = pd.read_csv(BASE_DIR / "datasets" / "clean" / "emdat.csv", low_memory=False)
    # Each record's point and its CLIMADA track (run2), which every unit of the record reads
    points = pd.read_csv(EVENT_POINTS, usecols=[*KEYS, "lat", "lon", "coord_source", "coord_anchor", "unit_area_km2", "track_sid", "track_method"]).rename(
        columns={"lat": "coord_lat", "lon": "coord_lon", "track_sid": "record_track_sid", "track_method": "record_track_method"})
    events = emdat[emdat["hazard"].notna()].merge(points, on=KEYS, how="left", validate="1:1").reset_index(drop=True)
    # The event window: EM-DAT's dates from one day before to one day after, at most 14 days; the start month (at most 31 days) without days
    start = pd.to_datetime(dict(year=events["year"], month=events["start_month"], day=events["start_day"].fillna(1)), errors="coerce")
    end = pd.to_datetime(dict(year=events["end_year"], month=events["end_month"], day=events["end_day"]), errors="coerce") + pd.Timedelta(days=2)
    known = events["start_day"].notna() & end.notna()
    events["window_start"] = start.where(~known, start - pd.Timedelta(days=1))
    events["window_end"] = end.where(known, start.dt.to_period("M").dt.to_timestamp() + pd.offsets.MonthBegin(1)).clip(
        upper=events["window_start"] + pd.to_timedelta(known.map({True: 14, False: 31}), unit="D"))
    assert not events.duplicated(KEYS).any() and set(events["hazard"]) == {"storm"}
    print(f"[EVENTS] {len(events):,} storm x country rows, {int(events['coord_source'].notna().sum()):,} with a coordinate; windows {int(known.sum()):,} days, "
          f"{int((~known & start.notna()).sum()):,} month, {int(start.isna().sum()):,} none")
    units = prepare__geodisasters__units(events.copy())
    extract__gtsm_emdat_geodisasters__storm_surge(units, UNIT_GTSM_OUTPUT)
    extract__era5_srtm_ghsl_gpw_imerg_merra2_lecz_ibtracs_emdat_geodisasters__layers(units, UNIT_AREAS, UNIT_GTSM_OUTPUT, UNIT_GEE_OUTPUT)
    merge__units__reads()
    agree__units__hazard()


if __name__ == "__main__":
    main()
