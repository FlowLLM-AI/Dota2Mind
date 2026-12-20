"""Reconcile both bots with the coordinator and the server-only damage witness."""
from collections import namedtuple
import math
from pathlib import Path
import sys

Row = namedtuple("Row", "plan player t real event seq value x y distance taunt cd phase blink queue")
ERRORS = ("Script Runtime Error", "Script Compile Error", "FATAL ERROR", "MIND_ERROR",
          "rror loading script", "tried to execute invalid order", "currently running bot or its minions",
          "cannot be seen", "not a teammate")


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def parse(line, rounds=3):
    (_, plan, actor, t, real, event, seq, value, x, y, d, taunt, cd, phase, blink, queue) = line.split()
    row = Row(int(plan), int(actor), float(t), float(real), event, int(seq), value, float(x),
              float(y), float(d), int(taunt), float(cd), int(phase), float(blink), int(queue))
    require(1 <= row.plan <= rounds and row.player in (1, 2) and row.taunt in (0, 1)
            and row.phase in (0, 1) and row.queue >= 0 and row.cd >= 0 and row.blink >= 0
            and all(map(math.isfinite, (row.t, row.real, row.x, row.y, row.distance, row.cd, row.blink))),
            "invalid sample")
    return row


def one(rows, event, value=None):
    found = [r for r in rows if r.event == event and (value is None or r.value == value)]
    require(len(found) == 1, f"expected one {event} {value}, got {len(found)}")
    return found[0]


def pair_messages(rows, service, run, scoring):
    sends, replies = {}, {}
    last = {1: 0, 2: 0}
    for r in rows:
        key = r.plan, r.player, r.seq
        if r.event == "send":
            require(r.seq == last[r.player] + 1, "non-monotone send")
            last[r.player] = r.seq
            sends[key] = r
        elif r.event == "read":
            require(key in sends and key not in replies and 0 <= r.real - sends[key].real < .150,
                    f"missing, duplicate or expired request {key}")
            replies[key] = r
    require(sends.keys() == replies.keys(), "missing response")
    require(service and service[0].strip() == "ready " + run, "wrong match")
    decisions = {}
    for line in service[1:]:
        label, plan, actor, seq, event, intent, delay = line.split()
        key = int(plan), int(actor), int(seq)
        require(label == "decision" and key in sends and key not in decisions
                and event == '"' + sends[key].value + '"' and replies[key].value == intent,
                f"unexpected Rust decision {key}")
        ms = 105 if not scoring and key[0] > 1 and intent == "follow" else 0
        require(int(delay) == ms and (replies[key].real - sends[key].real) * 1000 >= ms - .01,
                "delay mismatch")
        decisions[key] = intent
    require(sends.keys() == decisions.keys(), "missing Rust decision")
    return sends, decisions


def reconcile(rows, service, run, scoring=False):
    sends, decisions = pair_messages(rows, service, run, scoring)
    for plan in (1, 2, 3):
        actions = [v for k, v in decisions.items() if k[0] == plan and v not in ("wait", "issued")]
        expected = ["blink", "ack", "follow"] + (["ack"] if plan == 1 else ["stop", "stop"])
        if scoring:
            expected = [["blink", "ack", "follow", "ack"],
                        ["hold", "blink", "ack", "follow", "ack"], ["stop", "stop"]][plan-1]
        require(actions == expected, f"plan {plan} unexpected decisions {actions}")
    return sends


def check_trace(rows, actions, cooling=False):
    require([r.event for r in rows if r.event not in ("tick", "send", "read")] ==
            ["start"] + actions + ["end"], "unexpected action sequence")
    start, end = rows[0], rows[-1]
    require(start.event == "start" and end.event == "end" and end.t - start.t >= 5.99
            and bool(start.cd) == cooling and not (start.taunt or start.phase or start.blink or end.queue)
            and all(0 <= b.t-a.t <= .25 and a.real <= b.real for a, b in zip(rows, rows[1:])),
            "incomplete trace")


def check(plan, rows, sends, damage, lost, scoring=False):
    bane, axe = ([r for r in rows if r.player == i and r.plan == plan] for i in (1, 2))
    attack = scoring or plan == 1
    held = scoring and plan == 2
    check_trace(axe, (["hold"] if held else []) + ["blink", "call"] + ([] if attack else ["stop"]))
    check_trace(bane, ["sap"] if attack else ["stop", "blocked"], cooling=held)
    blink, call, hit = one(axe, "blink"), one(axe, "call"), one(axe, "send", "hit")
    start = sends[plan, 2, blink.seq]
    order = one(axe, "read", "blink")
    require(start.value == "ready" and order.seq == blink.seq and order.real <= blink.real < call.real
            and call.real - start.real < .150 and 600 <= blink.distance <= 1050
            and math.hypot(call.x-blink.x, call.y-blink.y) > 500 and 0 <= call.distance <= 315
            and call.blink > 0 and not call.cd and hit.cd > 0 and hit.taunt
            and any(call.t < r.t < hit.t and r.phase for r in axe)
            and one(axe, "read", "ack").seq == hit.seq, "unconfirmed Blink or Call")
    follow = one(bane, "read", "follow")
    ask = sends[plan, 1, follow.seq]
    age = (follow.real - ask.real)*1000
    ready = [r for r in bane if r.event == "send" and r.value == "ready"]
    require(ask.value == "check" and ask.taunt and hit.real <= follow.real
            and ready and (scoring or len(ready) == 1) and ready[0].real < blink.real,
            "unsupported follow")
    if attack:
        sap, effect = one(bane, "sap"), one(bane, "send", "cooldown")
        require(sap.seq == follow.seq and follow.real <= sap.real < ask.real + .150
                and sap.taunt and sap.distance >= 0 and not sap.cd and effect.cd > 0
                and one(bane, "read", "ack").seq == effect.seq and any(
                    sap.t < r.t < effect.t and r.phase for r in bane), "unconfirmed Brain Sap")
        _, t, name, amount, controlled = damage.split()
        require(name == "bane_brain_sap" and controlled == "1" and sap.t < float(t) <= effect.t
                and 0 < float(amount) < math.inf, "damage outside control")
        return f"follow {age:.2f} ms, hit {hit.t:.3f}, sap {sap.t:.3f}, damage {amount} at {t}"
    a, b = one(axe, "stop"), one(bane, "stop")
    block = one(bane, "blocked", "castable" if plan == 2 else "lost")
    require(ask.real < b.real <= follow.real <= block.real and block.seq == follow.seq
            and not any(r.phase or r.cd or r.value == "cooldown" for r in bane)
            and math.hypot(axe[-1].x+2250, axe[-1].y-1350) < 110
            and math.hypot(bane[-1].x+2410, bane[-1].y-700) < 110, "failed to block and retreat")
    if plan == 2:
        require(a.value == "danger" and b.value == "ordered" and a.real < b.real
                and one(axe, "send", "cancel").real < b.real and block.taunt
                and one(bane, "read", "stop").real < follow.real, "missing shared cancellation")
    else:
        require(a.value == b.value == "lost" and a.distance == b.distance == block.distance == -1
                and ask.t < lost <= min(a.t, b.t) and max(a.t,b.t) - lost < .25,
                "missing loss of visibility")
    return f"{b.value} at {b.t:.3f}, blocked {age:.2f} ms reply, no cast, both retreated"


def analyze(lines, service, run):
    evidence, rows = [], []
    active = False
    for line in lines:
        require(not any(e in line for e in ERRORS), line.strip()[:180])
        if "DOTA_GAMERULES_STATE_GAME_IN_PROGRESS" in line:
            active = True
        if line.startswith("MIND_PAIR "):
            require(active and "MIND_DUO_SETUP 1 bane" in evidence and "MIND_DUO_END ok" not in evidence,
                    "unexpected sample")
            rows.append(parse(line))
        if line.startswith(("MIND_BLINK_SETUP ", "MIND_DUO_")):
            evidence.append(line.strip())
    require(len(evidence) == 5 and set(evidence[:2]) == {"MIND_BLINK_SETUP 2 axe 6 lycan item_blink",
            "MIND_DUO_SETUP 1 bane"} and evidence[2].startswith("MIND_DUO_DAMAGE ")
            and evidence[3].startswith("MIND_DUO_LOST ") and evidence[-1] == "MIND_DUO_END ok",
            "missing or duplicate setup, damage, target loss or completion")
    sends = reconcile(rows, list(service), run)
    return [check(i, rows, sends, evidence[2], float(evidence[3].split()[1])) for i in (1, 2, 3)]


if __name__ == "__main__":
    log = Path(sys.argv[1]).resolve()
    try:
        with log.open(errors="replace") as lines, log.with_name("duo.log").open() as service:
            print(*analyze(lines, service, log.parent.name), sep="\n")
    except (OSError, ValueError, IndexError, KeyError) as exc:
        sys.exit(f"duo failed: {exc}")
