"""Run the production jihuarst-image/jihuarst-video CLI against a real wb2api-panel
container on an isolated Docker network.

Only the *opener objects* are replaced, in this test process, with the same
factories the production module already exposes (`allow_private=True`) so that
loopback/private Docker addresses used by the isolated mock COS can be reached.
Production connection classes, redirect policy, credential isolation, HTTP
parsing, byte/format validation and atomic output behavior are unchanged.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import ssl
import sys
from pathlib import Path

PRODUCTION_IMAGE = Path("/src/jihuarst-image/scripts/generate.py")
PRODUCTION_VIDEO = Path("/src/jihuarst-video/scripts/generate.py")


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def run(skill: str, argv: list[str]) -> int:
    if skill == "image":
        module = _load(PRODUCTION_IMAGE, "jihuarst_image_production")
        module._IMAGE_OPENER = module._build_image_opener(allow_private=True)
        # Keep the production _GENERATION_OPENER unchanged: it performs no IP
        # filtering and can already reach the loopback/private Panel API.
    else:
        module = _load(PRODUCTION_VIDEO, "jihuarst_video_production")
        module._JSON_OPENER = module._build_opener(allow_private=True)
        module._DOWNLOAD_OPENER = module._build_opener(allow_private=True)
    try:
        rc = module.main(argv)
    except SystemExit as exc:
        # The production CLI signals argument/validation errors via argparse's
        # SystemExit; surface that exit code instead of aborting the batch run.
        rc = exc.code if isinstance(exc.code, int) else 1
    print(json.dumps({"skill": skill, "exit_code": rc, "argv": argv}, ensure_ascii=False))
    return rc

def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("skill", choices=["image", "video"])
    parser.add_argument("args", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    return run(args.skill, args.args)


if __name__ == "__main__":
    raise SystemExit(main())
