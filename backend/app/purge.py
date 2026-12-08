"""Remove all data that came from one source, e.g. if an external catalogue licence ends.

    docker compose exec backend python -m app.purge colnect          # dry run: shows what would change
    docker compose exec backend python -m app.purge colnect --yes    # actually does it
"""

import argparse
import sys

from sqlalchemy import select

from .db import SessionLocal
from .models import CatalogueEntry, Item
from .services.provenance import SOURCES, USER, purge_source


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", choices=[s for s in SOURCES if s != USER])
    ap.add_argument("--yes", action="store_true", help="actually delete (default is a dry run)")
    args = ap.parse_args()

    with SessionLocal() as db:
        items = [i for i in db.scalars(select(Item)).all()
                 if args.source in (i.field_sources or {}).values()]
        n_fields = sum(list((i.field_sources or {}).values()).count(args.source) for i in items)
        n_entries = len(db.scalars(select(CatalogueEntry.id).where(CatalogueEntry.source == args.source)).all())
        print(f"{args.source}: {n_fields} field(s) on {len(items)} item(s), {n_entries} catalogue entr(y/ies)")
        if args.source == "colnect":
            from .services.colnect import stored_counts
            c = stored_counts()
            print(f"stored Colnect responses: {c['stamp_records']} stamp record(s), {c['lists']} list(s)")
        if not args.yes:
            print("Dry run; nothing changed. Re-run with --yes to delete.")
            return 0
        print(purge_source(db, args.source))
    return 0


if __name__ == "__main__":
    sys.exit(main())
