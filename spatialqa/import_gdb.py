"""Import FileGDB layers into local PostGIS.

Usage: python -m spatialqa.import_gdb [--gdb PATH] [--layers LAYER1,LAYER2,...] [--all]
"""

import argparse
import hashlib
import os
import sys
import time
from dotenv import load_dotenv

load_dotenv()

import fiona
import geopandas as gpd
import geoalchemy2.admin as ga_admin
import geoalchemy2.admin.dialects.common as ga_common
import geoalchemy2.admin.dialects.postgresql as ga_postgresql
from sqlalchemy import create_engine

GDB_PATH = "/tmp/feidu_gdb/Liveability_Unified_Database_20250905.gdb"

# Demo 核心图层 — 直接对应 5 个场景
DEMO_LAYERS = [
    "Mosque_Existing",
    "BusStop_Existing",
    "School_Public_Existing",
    "Hospital_Existing",
    "Park_Local_Existing",
    "District_Overview_Scores",
    "Pharmacy_Existing",
    "Park_Neighbourhood_Existing",
]

# 全量导入：34 种设施 × Existing 阶段
ALL_EXISTING_PATTERN = "_Existing"

# PostgreSQL identifier limit (table / index names)
PG_IDENT_MAX = 63


def pg_ident(name: str) -> str:
    """Fit a name into PostgreSQL's 63-character identifier limit."""
    name = name.lower()
    if len(name) <= PG_IDENT_MAX:
        return name
    digest = hashlib.md5(name.encode()).hexdigest()[:8]
    return f"{name[: PG_IDENT_MAX - 9]}_{digest}"


def _spatial_idx_name(table_name: str, column_name: str) -> str:
    return pg_ident(f"idx_{table_name}_{column_name}")


def get_engine():
    host = os.getenv("PG_HOST", "localhost")
    port = os.getenv("PG_PORT", "5432")
    db = os.getenv("PG_DB", "spatialqa")
    user = os.getenv("PG_USER", "postgres")
    pw = os.getenv("PG_PASSWORD", "spatialqa")
    return create_engine(f"postgresql://{user}:{pw}@{host}:{port}/{db}")


def import_layer(gdb_path: str, layer_name: str, engine, table_name: str | None = None):
    """Import a single GDB layer into PostGIS."""
    table = pg_ident(table_name or layer_name)
    try:
        gdf = gpd.read_file(gdb_path, layer=layer_name)
        rows = len(gdf)
        if rows == 0:
            print(f"  ⏭️  {layer_name}: empty, skipped")
            return 0

        # Clean column names: lowercase, replace spaces
        gdf.columns = [c.lower().replace(' ', '_').replace('/', '_') for c in gdf.columns]

        has_geometry = "geometry" in gdf.columns and gdf["geometry"].notna().any()
        if has_geometry:
            # Normalize geometry to 2D if needed (PostGIS prefers 2D for indexing)
            geom = gdf["geometry"]
            if not geom.is_empty.all():
                first = geom.dropna().iloc[0]
                if hasattr(first, "has_z") and first.has_z:
                    from shapely.ops import transform
                    gdf["geometry"] = geom.apply(
                        lambda g: transform(lambda x, y, z=None: (x, y), g) if g and g.has_z else g
                    )
            # geoalchemy2 names spatial indexes idx_{table}_{col}; patch to stay ≤63 chars
            old = (
                ga_common._spatial_idx_name,
                ga_postgresql._spatial_idx_name,
                ga_admin._spatial_idx_name,
            )
            ga_common._spatial_idx_name = _spatial_idx_name
            ga_postgresql._spatial_idx_name = _spatial_idx_name
            ga_admin._spatial_idx_name = _spatial_idx_name
            try:
                gdf.to_postgis(
                    table, engine, if_exists="replace", index=True, index_label="gid"
                )
            finally:
                ga_common._spatial_idx_name, ga_postgresql._spatial_idx_name, ga_admin._spatial_idx_name = old
            print(f"  ✅ {layer_name} → {table} ({rows} rows)")
        else:
            df = gdf.drop(columns=["geometry"], errors="ignore")
            df.to_sql(table, engine, if_exists="replace", index=True, index_label="gid")
            print(f"  ✅ {layer_name} → {table} ({rows} rows, attribute-only)")
        return rows
    except Exception as e:
        print(f"  ❌ {layer_name}: {e}")
        return 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--gdb", default=GDB_PATH)
    parser.add_argument("--layers", help="Comma-separated layer names")
    parser.add_argument("--all-existing", action="store_true", help="Import all *_Existing layers")
    parser.add_argument("--full", action="store_true", help="Import ALL 958 layers (slow)")
    args = parser.parse_args()

    if not os.path.exists(args.gdb):
        print(f"❌ GDB not found: {args.gdb}")
        sys.exit(1)

    all_layers = fiona.listlayers(args.gdb)
    print(f"📁 GDB: {args.gdb} ({len(all_layers)} layers)")

    engine = get_engine()

    if args.layers:
        targets = [l.strip() for l in args.layers.split(",")]
    elif args.all_existing:
        targets = [l for l in all_layers if l.endswith(ALL_EXISTING_PATTERN)]
    elif args.full:
        targets = all_layers
    else:
        targets = DEMO_LAYERS

    print(f"🚀 Importing {len(targets)} layers...")
    start = time.time()
    total_rows = 0

    for layer in targets:
        if layer not in all_layers:
            print(f"  ⚠️  {layer}: not found in GDB, skipped")
            continue
        total_rows += import_layer(args.gdb, layer, engine)

    elapsed = time.time() - start
    print(f"\n✅ Done: {total_rows} rows imported in {elapsed:.1f}s")


if __name__ == "__main__":
    main()
