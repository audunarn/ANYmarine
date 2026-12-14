"""Optional native OrcaWave interchange for the headless application and Qt viewer."""
import json
from pathlib import Path


def _bridge():
    try:
        from anyhydro import orcawave
    except ImportError as exc:
        raise RuntimeError("Install ANYhydro with the OrcaWave bridge and pressure dependencies") from exc
    return orcawave


def create_model(mesh, output, **settings):
    return _bridge().create_model(mesh, output, **settings)


def solve_model(model, output):
    return _bridge().solve_model(model, output)


def read_pressures(path, *, body_id, heading_degrees, composition="fixed_diffraction"):
    return _bridge().read_pressures(path, body_id=body_id, heading_degrees=heading_degrees,
                                    composition=composition)


def read_raos(path):
    """Build the same hashed, portable reference the RAO viewer consumes."""
    from .reference_comparison import build

    data = _bridge().read_raos(path)
    source = dict(label="OrcaWave", program="OrcaWave", version=data["provider_version"],
                  method="Displacement RAOs", raos=data["raos"],
                  details={k: data[k] for k in ("source_sha256", "phasor", "reporting_origin_m", "units")})
    return build(title=f"OrcaWave — {Path(path).stem}", notes=["External displacement RAOs, unqualified."],
                 body=data["body"], periods_s=data["periods_s"], headings_deg=data["headings_deg"],
                 sources=[source], environment={"water_depth_m": data["water_depth_m"]})


def add_parser(commands):
    group = commands.add_parser("orcawave", help="Create, solve or import native OrcaWave files")
    actions = group.add_subparsers(dest="action", required=True)
    for action, source, target in (
        ("create", "mesh.gdf", "model.owd"), ("solve", "model.owd", "results.owr"),
        ("raos", "results.owr", "reference.json"), ("pressures", "results.owr", "bank.json"),
    ):
        parser = actions.add_parser(action)
        parser.add_argument("source", metavar=source)
        parser.add_argument("output", metavar=target, type=Path)
        if action == "create":
            parser.add_argument("--periods-s", type=float, nargs="+", required=True)
            parser.add_argument("--headings-deg", type=float, nargs="+", required=True)
            parser.add_argument("--radii-m", type=float, nargs=3, required=True)
            parser.add_argument("--cog-z-m", type=float, required=True)
            parser.add_argument("--depth-m", type=float)
        elif action == "pressures":
            parser.add_argument("--body-id", type=int, required=True)
            parser.add_argument("--heading-deg", type=float, required=True)
            parser.add_argument("--composition", default="fixed_diffraction",
                                choices=["fixed_diffraction", "total_with_source_motion"])


def run(args):
    from .services import ServiceError
    try:
        if args.action == "create":
            create_model(args.source, args.output, periods_s=args.periods_s, headings_deg=args.headings_deg,
                         radii_m=args.radii_m, cog_z_m=args.cog_z_m, depth_m=args.depth_m)
        elif args.action == "solve":
            solve_model(args.source, args.output)
        else:
            if args.output.suffix.lower() != ".json":
                raise ValueError("Expected a .json output")
            if args.output.exists():
                raise FileExistsError(args.output)
            if args.action == "raos":
                payload = read_raos(args.source)
            else:
                payload = read_pressures(args.source, body_id=args.body_id, heading_degrees=args.heading_deg,
                                         composition=args.composition).to_dict()
            text = json.dumps(payload, allow_nan=False)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            # Publish only the complete JSON. Cancellation cannot expose a
            # truncated file under the requested pressure or RAO filename.
            import os
            import tempfile
            with tempfile.TemporaryDirectory(dir=args.output.parent) as stage:
                ready = Path(stage)/args.output.name
                ready.write_text(text, encoding="utf-8")
                if os.name == "nt":
                    ready.rename(args.output)
                else:
                    os.link(ready, args.output)
    except Exception as exc:
        raise ServiceError(f"OrcaWave {args.action} failed: {exc}") from exc
    print(args.output)
    return 0
