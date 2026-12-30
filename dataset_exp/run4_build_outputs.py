"""SQLite, RDF graph and EM-DAT-free release from all tables, with the SHACL and competency-question checks.
Run after run3: python run4_build_outputs.py"""

import gzip
import sqlite3
from urllib.parse import quote

import pandas as pd
import yaml
from pathlib import Path
from rdflib import RDF, RDFS, XSD, Graph, Literal, URIRef

BASE = Path(__file__).parent.parent / "datasets"
DOCS = Path(__file__).parent.parent / "docs"
# The main classes; the competency questions (query1.rq to query6.rq; query1 reads Wikidata live)
MAIN_CLASSES, QUERIES = DOCS / "main_classes.ttl", sorted((DOCS / "queries").glob("query*.rq"))
RELEASE = BASE / "outputs" / "release"
# Each table's columns, kinds, units, meanings and status values
DICTIONARY = DOCS / "data_dictionary.csv"


def load__all_tables__checked() -> tuple:
    """Every table of schema.yaml (clean and linked) whose CSV exists; data dictionary checked."""
    # Every CSV's path under datasets/, primary key and foreign keys
    SCHEMA = DOCS / "schema.yaml"
    schema = yaml.safe_load(SCHEMA.read_text(encoding="utf-8"))
    missing = [name for name, table_spec in schema.items() if not (BASE / table_spec["csv"]).exists()]
    print(f"[TABLES] not run yet, left out: {missing}" if missing else "[TABLES] every table present")
    schema = {name: table_spec for name, table_spec in schema.items() if name not in missing}
    # Only an empty cell is missing (NA, North Atlantic basin, stays text); integers stay Int64
    frames = {name: pd.read_csv(BASE / table_spec["csv"], keep_default_na=False, na_values=[""], low_memory=False).convert_dtypes() for name, table_spec in schema.items()}
    # Every column described in the data dictionary, and nothing described that no table has
    dictionary_rows = pd.read_csv(DICTIONARY)
    described = set(zip(dictionary_rows["table"], dictionary_rows["column"]))
    missing = [(table_name, column) for table_name, table_frame in frames.items() for column in table_frame.columns if (table_name, column) not in described]
    extra = [(table_spec, column) for table_spec, column in described if table_spec in frames and column not in frames[table_spec].columns]
    assert not missing and not extra, f"data dictionary: undescribed {missing}, described but absent {extra}"
    print(f"[DICTIONARY] {len(dictionary_rows)} rows describe every column of {len(frames)} tables")
    return schema, frames


def build__all_tables__sqlite(schema: dict, frames: dict):
    """All source and extract tables into storms.sqlite with primary and foreign keys (notes.txt)."""
    path = BASE / "outputs" / "storms.sqlite"
    path.unlink(missing_ok=True)
    connection = sqlite3.connect(path)
    for name, table_spec in schema.items():
        table_frame = frames[name]
        SQL_TYPES = {"Int64": "INTEGER", "boolean": "INTEGER", "Float64": "REAL"}
        column_definitions = [f'"{column}" {SQL_TYPES.get(str(table_frame[column].dtype), "TEXT")}' + (" NOT NULL" if column in table_spec["key"] else "") for column in table_frame.columns]
        column_definitions += [f"PRIMARY KEY ({', '.join(table_spec['key'])})"] if table_spec["key"] else []
        column_definitions += [f"FOREIGN KEY ({', '.join(reference['columns'])}) REFERENCES {reference['table']} ({', '.join(schema[reference['table']]['key'])})" for reference in table_spec["references"]]
        connection.execute(f'CREATE TABLE "{name}" ({", ".join(column_definitions)})')
        connection.executemany(f'INSERT INTO "{name}" VALUES ({", ".join("?" * len(table_frame.columns))})', table_frame.astype(object).where(table_frame.notna(), None).itertuples(index=False, name=None))
    connection.commit()
    broken = connection.execute("PRAGMA foreign_key_check").fetchall()
    assert not broken, f"SQLite found {len(broken):,} foreign keys that point nowhere, first {broken[:3]}"
    connection.close()
    print(f"[SQLITE] {len(schema)} tables, primary keys unique, foreign keys point to rows -> {path}")


# === The knowledge graph === (names and classes: notes.txt)
NS = "https://w3id.org/storms/"
V = NS + "vocab/"
CLASSES = {"emdat": "DisasterRecord", "geodisasters": "AffectedUnit", "hdi": "HumanDevelopment", "wdi": "Economy", "wgi": "Governance", "lecz": "CoastalPopulation",
           "event_points": "EventLocation", "unit_features": "UnitExposure", "cascades": "EventCascade"}
# Key column -> (thing it names, predicate from the row to it)
LINKS = {"disasterno": ("event", "event"), "from_disasterno": ("event", "fromEvent"), "to_disasterno": ("event", "toEvent"), "iso3": ("country", "country"),
         "sid": ("track", "track"), "track_sid": ("track", "track")}
KINDS = {"event": "Event", "country": "Country", "track": "Track"}
# (table, subject column, relation, object column): facts between things
FACTS = [("emdat", "disasterno", "hitCountry", "iso3"), ("event_points", "disasterno", "hitCountry", "iso3"),
         ("cascades", "from_disasterno", "influences", "to_disasterno"), ("event_points", "disasterno", "matchedTrack", "track_sid")]
TYPE = RDF.type.n3()


GEO = "http://www.opengis.net/ont/geosparql#"
LABEL, SAME = "<http://www.w3.org/2000/01/rdf-schema#label>", "<http://www.w3.org/2002/07/owl#sameAs>"


# Every class of the graph under one main class of docs/main_classes.ttl
subclass_names = [str(subject).removeprefix(V) for subject in Graph().parse(MAIN_CLASSES).subjects(RDFS.subClassOf)]
assert sorted(subclass_names) == sorted({*CLASSES.values(), *KINDS.values(), "Storm"} - {"Event"}), subclass_names


def make__graph__iri(*parts) -> str:
    """Graph IRI under NS for any table's row or thing, parts escaped."""
    return URIRef(NS + "/".join(quote(str(int(part) if isinstance(part, float) and part.is_integer() else part), safe="") for part in parts)).n3()


def get__any_table__row_key(name: str, table_spec: dict, record: dict, row_number: int) -> list:
    """A row's key: primary key, else position (Geo-Disasters units)."""
    return [record[key_column] for key_column in table_spec["key"]] if table_spec["key"] else [row_number]


def write__all_tables_wikidata__triples(schema: dict, frames: dict):
    """All tables' rows, links and things as N-Triples, countries linked to Wikidata (notes.txt)."""
    things = {}
    for name, table_spec in schema.items():
        table_frame, class_iri = frames[name], f"<{V}{CLASSES[name]}>"
        props = {column: f"<{V}{name}/{column}>" for column in table_frame.columns}
        for row_number, row in enumerate(table_frame.astype(object).where(table_frame.notna(), None).itertuples(index=False)):
            record = dict(zip(table_frame.columns, row))
            subject = make__graph__iri(name, *get__any_table__row_key(name, table_spec, record, row_number))
            yield f"{subject} {TYPE} {class_iri} ."
            yield f"{subject} {LABEL} {Literal(CLASSES[name] + ' ' + ' '.join(map(str, get__any_table__row_key(name, table_spec, record, row_number)))).n3()} ."
            for column, value in record.items():
                if value is not None:
                    # Dates and times typed, anything else typed by Python
                    if column.endswith("_date") or column == "time":
                        date_text = str(value).replace(" ", "T")
                        rdf_term = Literal(date_text if len(date_text) != 16 else date_text + ":00", datatype=XSD.date if len(date_text) == 10 else XSD.dateTime).n3()
                    else:
                        rdf_term = Literal(value).n3()
                    yield f"{subject} {props[column]} {rdf_term} ."
                    if column in LINKS:
                        kind, predicate = LINKS[column]
                        things.setdefault((kind, value), None)
                        yield f"{subject} <{V}{predicate}> {make__graph__iri(kind, value)} ."
            POINTS = [("lat", "lon"), ("gtsm_lat", "gtsm_lon")]
            for latitude_column, longitude_column in POINTS:
                if record.get(latitude_column) is not None and record.get(longitude_column) is not None:
                    geometry_iri = subject[:-1] + "/geometry>"
                    yield f"{subject} <{GEO}hasGeometry> {geometry_iri} ."
                    yield f'{geometry_iri} <{GEO}asWKT> "POINT({record[longitude_column]} {record[latitude_column]})"^^<{GEO}wktLiteral> .'
            for reference in table_spec["references"]:
                if reference["table"] in frames and all(record[column] is not None for column in reference["columns"]):
                    predicate = "about" if reference["columns"][0] == "disasterno" else reference["columns"][0].replace("_disasterno", "Record")
                    yield f"{subject} <{V}{predicate}> {make__graph__iri(reference['table'], *[record[column] for column in reference['columns']])} ."
    facts = {(make__graph__iri(LINKS[subject_column][0], subject_iri), relation, make__graph__iri(LINKS[object_column][0], object_iri)) for name, subject_column, relation, object_column in FACTS if name in frames
             for subject_iri, object_iri in frames[name][[subject_column, object_column]].dropna().itertuples(index=False)}
    yield from (f"{subject_iri} <{V}{relation}> {object_iri} ." for subject_iri, relation, object_iri in sorted(facts))
    # Thing labels from EM-DAT and IBTrACS; storms are event_points' events
    labels = {}
    if "emdat" in frames:
        emdat_table = frames["emdat"]
        labels.update({("event", disaster_number): f"{event_name if isinstance(event_name, str) else subtype} ({disaster_number})" for disaster_number, event_name, subtype in emdat_table[["disasterno", "event_name", "disaster_subtype"]].itertuples(index=False)})
        labels.update({("country", country_code): country_name for country_code, country_name in emdat_table[["iso3", "country_name"]].drop_duplicates("iso3").itertuples(index=False)})
    if "unit_features" in frames:
        # IBTrACS ids start with the storm's year
        tracks = frames["unit_features"][["track_sid", "track_name"]].dropna().drop_duplicates("track_sid")
        labels.update({("track", track_id): f"{track_name} {track_id[:4]}" for track_id, track_name in tracks.itertuples(index=False)})
    storms = set(frames["event_points"]["disasterno"]) if "event_points" in frames else set()
    WIKIDATA = BASE / "raw" / "wikidata" / "countries.csv"
    wikidata = pd.read_csv(WIKIDATA).set_index("iso3")["wikidata"].to_dict()
    for kind, value in things:
        subject = make__graph__iri(kind, value)
        yield f"{subject} {TYPE} <{V}{KINDS[kind]}> ."
        yield f"{subject} {LABEL} {Literal(str(labels.get((kind, value), value))).n3()} ."
        if kind == "event" and value in storms:
            yield f"{subject} {TYPE} <{V}Storm> ."
        if kind == "country" and value in wikidata:
            yield f"{subject} {SAME} <{wikidata[value]}> ."


def build__all_tables__shacl_shapes(schema: dict, frames: dict) -> str:
    """SHACL shapes from schema.yaml for every table's class, keys, types and links."""
    xsd_types = {"Int64": "integer", "Float64": "double", "boolean": "boolean"}
    lines = ["@prefix sh: <http://www.w3.org/ns/shacl#> .", f"@prefix v: <{V}> .", "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> ."]
    for name, table_spec in schema.items():
        table_frame, props = frames[name], []
        for column in table_frame.columns:
            shape_property = f"sh:path <{V}{name}/{column}> ; sh:maxCount 1"
            shape_property += " ; sh:minCount 1" if column in table_spec["key"] else ""
            shape_property += f" ; sh:datatype xsd:{xsd_types[str(table_frame[column].dtype)]}" if str(table_frame[column].dtype) in xsd_types else ""
            props.append(f"[ {shape_property} ]")
        props += [f"[ sh:path v:{LINKS[column][1]} ; sh:class v:{KINDS[LINKS[column][0]]} ]" for column in table_frame.columns if column in LINKS]
        lines.append(f"<{NS}shapes/{name}> a sh:NodeShape ; sh:targetClass v:{CLASSES[name]} ; sh:property " + " , ".join(props) + " .")
    return "\n".join(lines) + "\n"


def build__all_tables__graph(schema: dict, frames: dict, path: Path):
    """All tables' graph -> gzipped Turtle, with its vocabulary (QUDT units) and SHACL shapes."""
    triples, classes = 0, {}
    with gzip.open(path, "wt", encoding="utf-8") as graph_file:
        for line in write__all_tables_wikidata__triples(schema, frames):
            graph_file.write(line + "\n")
            triples += 1
            predicate_text, object_text = line.split(" ", 2)[1:]
            if predicate_text == TYPE:
                classes[object_text[1:-3]] = classes.get(object_text[1:-3], 0) + 1
    # One node of a table's class per row of its CSV
    rows = {CLASSES[name]: len(frames[name]) for name in schema}
    nodes = {class_name: classes.get(V + class_name, 0) for class_name in rows}
    assert nodes == rows, {class_name: (nodes[class_name], rows[class_name]) for class_name in rows if nodes[class_name] != rows[class_name]}
    print(f"[GRAPH] one node per row in each of {len(rows)} tables")
    file_stem = path.name.split(".")[0]
    # Vocabulary: main classes, each table's class, each property with label, table and QUDT unit
    lines = [MAIN_CLASSES.read_text(encoding="utf-8"), "@prefix qudt: <http://qudt.org/schema/qudt/> ."]
    lines += [f'v:{class_name} a rdfs:Class ; rdfs:label "{class_name}" ; rdfs:comment "One row of the table {table_name}." .' for table_name, class_name in CLASSES.items()]
    lines += [f'v:{property_name} a rdf:Property ; rdfs:label "{property_name}" .'.replace("rdf:Property", f"<{RDF}Property>") for property_name in
              sorted({property_name for _, property_name in LINKS.values()} | {relation for _, _, relation, _ in FACTS} | {"about", "fromRecord", "toRecord"})]
    # A column's QUDT unit by its name's ending
    UNITS = {"_ms": "M-PER-SEC", "_kt": "KN", "_mb": "HectoPA", "_hpa": "HectoPA", "_mm": "MilliM", "_mmh": "MilliM-PER-HR", "_m": "M", "_km": "KiloM",
             "_km2": "KiloM2", "_nmi": "MI_N", "_jkg": "J-PER-KiloGM", "_c": "DEG_C", "_k": "K", "_deg": "DEG", "_usd": "http://qudt.org/vocab/currency/USD",
             "_pct": "PERCENT", "_share": "FRACTION", "_ugm3": "MicroGM-PER-M3"}
    QUDT = "http://qudt.org/vocab/unit/"
    for name in schema:
        for column in frames[name].columns:
            unit_iri = next((unit_iri for name_ending, unit_iri in sorted(UNITS.items(), key=lambda unit_item: -len(unit_item[0])) if column.endswith(name_ending)), None)
            unit_iri = unit_iri if unit_iri is None or unit_iri.startswith("http") else QUDT + unit_iri
            lines.append(f'<{V}{name}/{column}> a <{RDF}Property> ; rdfs:label "{column}" ; rdfs:domain v:{CLASSES[name]}' + (f" ; qudt:unit <{unit_iri}>" if unit_iri else "") + " .")
    (path.parent / f"{file_stem}_vocab.ttl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (path.parent / f"{file_stem}_shapes.ttl").write_text(build__all_tables__shacl_shapes(schema, frames), encoding="utf-8")
    print(f"[GRAPH] {triples:,} triples, {sum(classes.values()):,} typed nodes -> {path}")


def check__graph__shacl_queries(schema: dict, frames: dict, path: Path):
    """SHACL (pyshacl, about 2 minutes) and competency questions (Oxigraph) on the whole graph."""
    from pyshacl import validate
    data_graph = Graph()
    with gzip.open(path, "rt", encoding="utf-8") as graph_file:
        data_graph.parse(graph_file, format="nt")
    conforms, _, report = validate(data_graph, shacl_graph=Graph().parse(data=build__all_tables__shacl_shapes(schema, frames), format="turtle"), inplace=True)
    assert conforms, report[:3000]
    print(f"[SHACL] all {len(data_graph):,} triples conform to the shapes")
    run__graph__competency_queries(path)


def run__graph__competency_queries(path: Path):
    """Each competency question on a whole graph (Oxigraph), with its first answer."""
    from pyoxigraph import RdfFormat, Store
    store = Store()
    with gzip.open(path, "rb") as graph_file:
        store.bulk_load(input=graph_file, format=RdfFormat.N_TRIPLES)
    for query in QUERIES:
        rows = list(store.query(query.read_text(encoding="utf-8")))
        print(f"[QUERY] {query.name}: {len(rows)} rows; first: {[str(value) for value in rows[0]] if rows else '-'}")


def build__all_tables_but_emdat__release(schema: dict, frames: dict):
    """Public release: every table but EM-DAT, with data dictionary and supplement (notes.txt)."""
    # The extracts of run2 and run3 that the release needs
    RELEASE_FILES = ["unit_features.csv"]
    missing = [name for name in RELEASE_FILES if not (BASE / "linked" / name).exists()]
    assert not missing, f"[RELEASE] not run yet: {missing} (run2_clean_link.py, run3_extract_measures.py); the release needs every extract"
    RELEASE.mkdir(parents=True, exist_ok=True)
    for old_file in RELEASE.iterdir():
        old_file.unlink()
    public = {name: {**table_spec, "csv": Path(table_spec["csv"]).name, "references": [reference for reference in table_spec["references"] if reference["table"] != "emdat"]}
              for name, table_spec in schema.items() if name != "emdat"}
    (RELEASE / DICTIONARY.name).write_bytes(DICTIONARY.read_bytes())
    SUPPLEMENT = Path(__file__).parent.parent.parent / "manuscript_dataset_storms" / "latex_data_in_brief" / "supplement.pdf"
    (RELEASE / "supplementary_information.pdf").write_bytes(SUPPLEMENT.read_bytes())
    for name in public:
        frames[name].to_csv(RELEASE / public[name]["csv"], index=False)
    (RELEASE / "schema.yaml").write_text(yaml.safe_dump(public, sort_keys=False), encoding="utf-8")
    for query in QUERIES:
        (RELEASE / query.name).write_bytes(query.read_bytes())
    print(f"[RELEASE] {len(public)} tables without EM-DAT -> {RELEASE}")


if __name__ == "__main__":
    schema, frames = load__all_tables__checked()
    build__all_tables__sqlite(schema, frames)
    graphed = {table_name: table_spec for table_name, table_spec in schema.items() if table_name in CLASSES}
    build__all_tables__graph(graphed, frames, BASE / "outputs" / "storms.ttl.gz")
    check__graph__shacl_queries(graphed, frames, BASE / "outputs" / "storms.ttl.gz")
    # Release and public graph without EM-DAT: its table, foreign keys and own points
    points_table = frames["event_points"]
    points_table.loc[points_table["coord_source"] == "emdat", ["lat", "lon"]] = None
    build__all_tables_but_emdat__release(schema, frames)
    public = {table_name: {**table_spec, "references": [reference for reference in table_spec["references"] if reference["table"] != "emdat"]} for table_name, table_spec in graphed.items() if table_name != "emdat"}
    build__all_tables__graph(public, {table_name: frames[table_name] for table_name in public}, RELEASE / "storms_public.ttl.gz")
    run__graph__competency_queries(RELEASE / "storms_public.ttl.gz")
