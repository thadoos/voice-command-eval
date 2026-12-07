"""A name for this machine, so that timings from different machines are never mixed."""
import platform
import subprocess


def _output(args: list[str]) -> str:
    return subprocess.run(args, capture_output=True, text=True, check=True, timeout=10).stdout


def detect_hardware(system: str | None = None, run=_output) -> str | None:
    """For example 'M3 Pro 18GB' or 'RTX 5070 12GB'. None if it cannot be told for sure.

    The wording decides which earlier results are reused, so changing it reruns everything.
    """
    try:
        if (system or platform.system()) == "Darwin":
            chip = run(["sysctl", "-n", "machdep.cpu.brand_string"]).strip().removeprefix("Apple ")
            memory = int(run(["sysctl", "-n", "hw.memsize"]))
            return f"{chip} {round(memory / 2**30)}GB"
        # Elsewhere the graphics card is what sets the speed.
        card, mebibytes = run(["nvidia-smi", "--query-gpu=name,memory.total",
                               "--format=csv,noheader,nounits"]).splitlines()[0].rsplit(",", 1)
        card = card.strip().removeprefix("NVIDIA ").removeprefix("GeForce ")
        return f"{card} {round(int(mebibytes) / 1024)}GB"
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None
