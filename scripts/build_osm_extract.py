#!/usr/bin/env python3
"""Turn an OpenStreetMap .osm.pbf extract into the small database Sellbird searches.

    pip install osmium
    python scripts/build_osm_extract.py france-latest.osm.pbf data/osm_businesses.db

Extracts: https://download.geofabrik.de. With the file in place, the free source
answers from it instead of the public Overpass servers, for any search inside the
map. Reads the map a few times and keeps its working data on disk, so a whole
country fits on a machine with 2 GB of memory. Data (c) OpenStreetMap contributors, ODbL.
"""
import json
import os
import sqlite3
import sys

import osmium

KEYS = ("craft", "shop", "office", "healthcare", "amenity", "man_made")
AMENITIES = {"dentist", "doctors", "veterinary", "pharmacy", "clinic", "restaurant", "cafe",
             "bar", "driving_school", "conference_centre", "exhibition_centre", "events_venue"}
KEEP = {"name", "website", "contact:website", "phone", "contact:phone", "addr:city",
        "addr:state", "addr:housenumber", "addr:street", *KEYS}


# An id filter takes one bit per id up to the highest it holds in each stretch, so
# corners are looked up one stretch of ids at a time: about 250 MB each.
ID_STRETCH = 2_000_000_000


def wanted(tags):
    return bool(tags.get("name")) and (
        any(k in tags for k in ("craft", "shop", "office", "healthcare"))
        or tags.get("amenity") in AMENITIES or tags.get("man_made") == "works")


def main(source, target):
    box = osmium.io.Reader(source).header().box()
    bounds = [box.bottom_left.lat, box.bottom_left.lon, box.top_right.lat, box.top_right.lon]
    tmp = target + ".tmp"
    if os.path.exists(tmp):
        os.remove(tmp)
    db = sqlite3.connect(tmp)
    db.executescript("""
        CREATE TABLE meta (bounds TEXT);
        CREATE TABLE business (id INTEGER PRIMARY KEY, kind TEXT, osm_id INTEGER,
                               lat REAL, lon REAL, tags TEXT);
        CREATE TABLE way (corner INTEGER, osm_id INTEGER, tags TEXT);
        CREATE TABLE tag (k TEXT, v TEXT, lat REAL, lon REAL, business INTEGER);
    """)
    db.execute("INSERT INTO meta VALUES (?)", (json.dumps(bounds),))
    count = 0

    def save(kind, osm_id, lat, lon, tags):
        nonlocal count
        count += 1
        lat, lon = round(lat, 5), round(lon, 5)
        db.execute("INSERT INTO business VALUES (?,?,?,?,?,?)",
                   (count, kind, osm_id, lat, lon, json.dumps(tags, ensure_ascii=False)))
        db.executemany("INSERT INTO tag VALUES (?,?,?,?,?)",
                       [(k, tags[k], lat, lon, count) for k in KEYS if k in tags])

    # A building is placed at its first corner: metres off, and no index of every
    # node in the country is needed to find it.
    for obj in (osmium.FileProcessor(source, osmium.osm.NODE | osmium.osm.WAY)
                .with_filter(osmium.filter.KeyFilter(*KEYS))):
        tags = {k: v for k, v in dict(obj.tags).items() if k in KEEP}
        if not wanted(tags):
            continue
        if obj.is_node():
            save("node", obj.id, obj.location.lat, obj.location.lon, tags)
        elif len(obj.nodes):
            db.execute("INSERT INTO way VALUES (?,?,?)",
                       (obj.nodes[0].ref, obj.id, json.dumps(tags, ensure_ascii=False)))
    db.execute("CREATE INDEX way_corner ON way (corner)")
    db.commit()
    print(f"{count} placed, looking up buildings", flush=True)
    top = db.execute("SELECT max(corner) FROM way").fetchone()[0] or 0
    for start in range(0, top + 1, ID_STRETCH):
        ids = [i for (i,) in db.execute("SELECT DISTINCT corner FROM way WHERE corner >= ? "
                                        "AND corner < ?", (start, start + ID_STRETCH))]
        if not ids:
            continue
        for node in (osmium.FileProcessor(source, osmium.osm.NODE)
                     .with_filter(osmium.filter.IdFilter(ids))):
            for way_id, raw in db.execute("SELECT osm_id, tags FROM way WHERE corner = ?",
                                          (node.id,)).fetchall():
                save("way", way_id, node.location.lat, node.location.lon, json.loads(raw))
        db.commit()
        print(f"{count} placed", flush=True)
    db.execute("DROP TABLE way")
    db.execute("CREATE INDEX tag_place ON tag (k, v, lat)")
    db.execute("CREATE INDEX place ON business (lat, lon)")
    db.commit()
    db.execute("VACUUM")
    db.close()
    os.replace(tmp, target)
    print(f"{count} businesses, bounds {bounds}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(*sys.argv[1:])
