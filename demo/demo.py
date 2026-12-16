#!/usr/bin/env python3
"""Print the local URL for the self-contained demo."""

from pathlib import Path


HERE = Path(__file__).resolve().parent
ASSETS = ("index.html", "demo.css", "simulation.js", "demo.js")


def main():
    for name in ASSETS:
        if not (HERE / name).is_file():
            raise FileNotFoundError("Required demo asset is missing: " + name)
    print("DEMO / SIMULATION:", (HERE / "index.html").as_uri())


if __name__ == "__main__":
    main()
