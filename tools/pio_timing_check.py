#!/usr/bin/env python3
"""
Checks the cycle annotations in examples/pico/jiffydos.pio.

For each program it starts at the instruction whose comment says "GO"
(that instruction runs on cycle 0, the cycle the GO edge is seen), walks
forward adding 1 + delay per instruction (both ways through any jmp), and
compares the result with every "c=NN" comment. It also checks that every
"at X us" comment equals NN x 0.5 us (2 MHz state machine clock).

    python3 tools/pio_timing_check.py examples/pico/jiffydos.pio
"""
import re
import sys

CYCLE_US = 0.5


def parse(path):
    programs, current = {}, None
    for raw in open(path):
        line = raw.rstrip("\n")
        m = re.match(r"\s*\.program\s+(\w+)", line)
        if m:
            current = m.group(1)
            programs[current] = []
            continue
        if current is None:
            continue
        code, _, comment = line.partition(";")
        code = code.strip()
        if not code or code.startswith("."):
            continue
        label = None
        if code.endswith(":"):
            programs[current].append({"label": code[:-1]})
            continue
        delay = 0
        m = re.search(r"\[(\d+)\]", code)
        if m:
            delay = int(m.group(1))
            code = code[:m.start()].strip()
        programs[current].append({"code": code, "delay": delay, "comment": comment.strip()})
    return programs


def walk(instrs, start, x_value):
    """Yield (index, cycle) from the GO instruction until wrap/end/wait."""
    labels = {}
    real = []
    for item in instrs:
        if "label" in item:
            labels[item["label"]] = len(real)
        else:
            real.append(item)
    i, c = start, 0
    seen = []
    while i < len(real):
        ins = real[i]
        seen.append((i, c, ins))
        nxt = i + 1
        if ins["code"].startswith("jmp"):
            m = re.match(r"jmp\s+(!x\s+)?(\w+)", ins["code"])
            cond, target = m.group(1), m.group(2)
            if cond is None or x_value == 0:
                nxt = labels[target]
        if i > start and ins["code"].startswith(("wait", "push", "pull")):
            break  # next blocking point: timing after it is not fixed
        c += 1 + ins["delay"]
        i = nxt
    return real, seen


def main(path):
    ok = True
    for name, instrs in parse(path).items():
        real = [x for x in instrs if "label" not in x]
        start = next(i for i, x in enumerate(real) if "GO" in x["comment"])
        for x_value in (0, 1):
            _, seen = walk(instrs, start, x_value)
            for i, c, ins in seen:
                m = re.search(r"c=(\d+)", ins["comment"])
                if m and not m.group(0).startswith("c>="):
                    claimed = int(m.group(1))
                    if claimed != c:
                        print(f"{name}: '{ins['code']}' claims c={claimed}, computed c={c} (x={x_value})")
                        ok = False
                m = re.search(r"at\s+([\d.]+)\s*us", ins["comment"])
                if m and abs(float(m.group(1)) - c * CYCLE_US) > 1e-9:
                    print(f"{name}: '{ins['code']}' says {m.group(1)} us, cycle {c} = {c*CYCLE_US} us")
                    ok = False
        print(f"{name}: checked")
    print("ALL CYCLE ANNOTATIONS CORRECT" if ok else "MISMATCHES FOUND")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "examples/pico/jiffydos.pio"))
