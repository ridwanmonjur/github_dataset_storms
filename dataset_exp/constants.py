from pathlib import Path

BASE_DIR = Path(__file__).parent.parent
LOG_DIR = BASE_DIR / "logs"

# Geo-Disasters areas and event points, written by run2, read by run3 and run4
AREAS = BASE_DIR / "datasets" / "clean" / "geodisasters_areas.gpkg"
EVENT_POINTS = BASE_DIR / "datasets" / "linked" / "event_points.csv"
# EM-DAT's 11 storm subtypes; other disasters stay hazard-less, as cascade partners
HAZARDS = dict.fromkeys(["Tropical cyclone", "Storm (General)", "Tornado", "Severe weather", "Blizzard/Winter storm", "Lightning/Thunderstorms",
                         "Extra-tropical storm", "Hail", "Sand/Dust storm", "Storm surge", "Derecho"], "storm")
# Gap reasons meaning not covered (status not_covered); the rest are not_recorded
NOT_COVERED = {"outside_coverage", "no_land_cell", "no_sea_cell", "coord_off_land", "not_yet_available", "no_coastal_station", "no_track_match", "no_track", "no_boundary", "no_hazard_map", "no_hazard", "crosses_date_line"}
# Gap reasons that are their own status
KEPT_AS_STATUS = ["not_applicable", "not_extracted"]
# Cascades (Jaeger et al. 2025): starts at most LAG_DAYS apart, Jaeger's hazard types only
LAG_DAYS = 91
# Geo-Disasters' codes -> EM-DAT's historical or territory codes (IND in GAUL: Pakistani Kashmir; UKR: Krasnodar, miscoded)
ISO_TO_EMDAT = {"SRB": "SCG", "MNE": "SCG", "SSD": "SDN", "HKG": "CHN", "ESP": "SPI", "PRT": "AZO", "IND": "PAK", "DEU": "DFR", "UKR": "RUS"}
CASCADE_TYPES = ["Storm", "Flood", "Earthquake", "Drought", "Extreme temperature", "Mass movement (wet)", "Mass movement (dry)", "Volcanic activity"]

