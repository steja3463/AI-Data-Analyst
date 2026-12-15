"""Build and package the app for ZIP deployment to Linux Azure App Service."""

import argparse
import os
from pathlib import Path
import subprocess
from zipfile import ZIP_DEFLATED, ZipFile


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="Output ZIP path outside the frontend build")
    parser.add_argument("--revision", help="Git commit served as a deployment marker")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    frontend = root / "frontend"
    dist = frontend / "dist"
    output = args.output.resolve()
    if output.suffix.lower() != ".zip" or output.is_relative_to(dist):
        parser.error("output must be a .zip file outside frontend/dist")

    npm = "npm.cmd" if os.name == "nt" else "npm"
    build_env = {**os.environ, "VITE_API_BASE_URL": ""}
    subprocess.run([npm, "run", "build"], cwd=frontend, env=build_env, check=True)

    with ZipFile(output, mode="w", compression=ZIP_DEFLATED) as archive:
        archive.write(root / "backend" / "requirements.txt", "requirements.txt")
        for directory in (root / "agents", root / "backend" / "app"):
            for source in sorted(directory.rglob("*.py")):
                archive.write(source, source.relative_to(root).as_posix())
        for asset in sorted(dist.rglob("*")):
            if asset.is_file():
                archive.write(asset, asset.relative_to(root).as_posix())
        if args.revision:
            archive.writestr("frontend/dist/deployment.txt", args.revision + "\n")
    print(f"Created {output}")


if __name__ == "__main__":
    main()
