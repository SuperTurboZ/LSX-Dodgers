"""Build an MZ-2000 or MZ-700/1500 LSX-Dodgers D88 image."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent
DEFAULT_ASSEMBLER = r"AILZ80ASM.exe"
DEFAULT_OUTPUTS = {
    "mz2000": ROOT / "disk" / "ldmz2000.d88",
    "mz700": ROOT / "disk" / "ldmz700hdd.d88",
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", nargs="?", choices=("mz2000", "mz700", "m2k", "m7"),
                        help="target model (default: mz2000)")
    parser.add_argument("--model", dest="model_option",
                        choices=("mz2000", "mz700", "m2k", "m7"),
                        help="target model; equivalent to the positional form")
    parser.add_argument("--assembler", default=None,
                        help="path to AILZ80ASM (or use AILZ80ASM environment variable)")
    parser.add_argument("-o", "--output", type=Path,
                        help="output D88 path (default depends on the model)")
    parser.add_argument("--driver", type=Path, default=None,
                        help="HDD driver path; used by the MZ-700/1500 image")
    args = parser.parse_args()
    if args.model and args.model_option and args.model != args.model_option:
        parser.error("positional model and --model specify different targets")
    args.model = args.model_option or args.model or "mz2000"
    args.model = {"m2k": "mz2000", "m7": "mz700"}.get(args.model, args.model)
    args.assembler = args.assembler or os.environ.get("AILZ80ASM") or DEFAULT_ASSEMBLER
    args.output = args.output or DEFAULT_OUTPUTS[args.model]
    return args


def run(args: argparse.Namespace) -> None:
    if args.model == "mz700":
        command = [sys.executable, str(ROOT / "M7D88.py"),
                   "--assembler", args.assembler, "--output", str(args.output)]
        if args.driver:
            command.extend(("--driver", str(args.driver)))
        subprocess.run(command, cwd=ROOT, check=True)
        return

    # M2KD88 predates this dispatcher and writes its standard image path.
    # Keep that implementation as the source of truth, then honor -o here.
    standard_output = DEFAULT_OUTPUTS["mz2000"]
    environment = os.environ.copy()
    environment["AILZ80ASM"] = args.assembler
    subprocess.run([sys.executable, str(ROOT / "M2KD88.py")],
                   cwd=ROOT, env=environment, check=True)
    if args.output.resolve() != standard_output.resolve():
        args.output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(standard_output, args.output)
        print(f"Copied {standard_output} to {args.output}")


if __name__ == "__main__":
    run(parse_args())
