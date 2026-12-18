"""python -m app.audit_groups REF [REF ...]: which event (group_ref) each report
belongs to and whether it is the one the dashboard counts (is_main). Reads only."""


def group_lines(asked: list[str], found: dict[str, tuple[str | None, bool]]) -> list[str]:
    """found: reference -> (group_ref, is_main). One line per asked reference, in order."""
    lines = []
    for reference in asked:
        if reference not in found:
            lines.append(f"{reference}  not found")
            continue
        group_ref, is_main = found[reference]
        lines.append(f"{reference}  group={group_ref}  main={is_main}")
    return lines


def main(argv: list[str] | None = None) -> int:
    import argparse

    from . import models
    from .db import SessionLocal

    parser = argparse.ArgumentParser(prog="python -m app.audit_groups", description=__doc__.splitlines()[0])
    parser.add_argument("references", nargs="+", help="report references, e.g. 150000-6234-117503")
    args = parser.parse_args(argv)

    db = SessionLocal()
    try:
        found = {
            p.reference: (p.group_ref, bool(p.is_main))
            for p in db.query(models.ProcessedEvent)
            .filter(models.ProcessedEvent.reference.in_(args.references))
        }
    finally:
        db.rollback()
        db.close()
    print("\n".join(group_lines(args.references, found)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
