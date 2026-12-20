"""Require actual engine evidence in addition to orders in the isolated Axe drill."""

from pathlib import Path
import sys


def check(lines):
    stamps, steps = {}, []
    blink = None
    for line in lines:
        if any(
            bad in line
            for bad in (
                "Script Runtime Error",
                "Script Compile Error",
                "AXE_DROP",
                "cannot be seen",
                "not a teammate",
                "FATAL ERROR",
                "currently running bot",
            )
        ):
            raise ValueError(line)
        fields = line.split()
        if not fields:
            continue
        if fields[0] == "MIND_DRILL":
            event = fields[1]
            if event in stamps:
                raise ValueError("duplicate server event")
            stamps[event] = float(fields[2]) if len(fields) > 2 else 0
        elif (
            fields[0] == "AXE_OUT"
            and fields[-1] == "sent"
            and fields[-2] in ("blink", "mail", "blade")
        ):
            if fields[-2] == "blink":
                blink = fields[1:4]
            steps.append(fields[-2])
        elif fields[0] == "AXE_CHAIN":
            if fields[1:4] != blink:
                raise ValueError("chain not linked to original blink")
            steps.append(fields[-1])
        elif fields[0] == "MIND_AXE_DRILL_END":
            steps.append(fields[1])
    if steps != ["blink", "sent", "cooldown", "mail", "blade", "ok"]:
        raise ValueError(f"unexpected action trace {steps}")
    if list(stamps) != ["setup", "taunted", "reflecting", "threshold", "blade"] or not (
        0
        <= stamps["taunted"]
        <= stamps["reflecting"]
        <= stamps["threshold"]
        <= stamps["blade"]
        <= 16
    ):
        raise ValueError(f"missing server confirmation {stamps}")
    return stamps


if __name__ == "__main__":
    with Path(sys.argv[1]).open(errors="replace") as stream:
        print("Axe drill passed", check(stream))
