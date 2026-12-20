"""Compare public Valve data with the reviewed watch list. No game installation needed."""

import argparse
import hashlib
import json
import math
import re
import time
from pathlib import Path
from urllib.request import urlopen

BASELINE = Path(__file__).with_name("baseline.json")
VERSION = "https://api.steampowered.com/IGCVersion_570/GetClientVersion/v1/"
FEED = "https://www.dota2.com/datafeed/"
WATCH = {
    "axe_berserkers_call": ("radius", "duration", "bonus_armor"),
    "axe_culling_blade": ("damage",),
    "bane_brain_sap": ("brain_sap_damage",),
    "item_blink": ("blink_range", "blink_range_clamp", "blink_damage_cooldown"),
}
IMPACT = {
    "axe_berserkers_call": "吼叫覆盖和队友跟进窗口，重跑 --blink 与 --duo",
    "axe_culling_blade": "斩杀阈值和施法距离，核对各级伤害与目标保护状态",
    "bane_brain_sap": "蚀脑跟进距离和等待收益，重跑 --duo 与 --tactics",
    "item_blink": "跳刀落点、受伤冷却和购入时机，重跑 --blink 与 --tactics",
    "heroes": "核对英雄 ID 映射和选人配置",
    "items": "核对物品 ID 映射和购买脚本",
    "client": "检查 Linux 安装的 ClientVersion、Steam buildid 与 VPK 差异",
    "patch": "阅读补丁说明，检查未纳入字段监测的改动",
}


def fetch(url):
    for attempt in range(3):
        try:
            with urlopen(url, timeout=20) as response:
                return json.load(response)
        except (OSError, ValueError) as exc:
            if attempt == 2:
                raise RuntimeError(f"Valve request failed: {url}") from exc
            time.sleep(2**attempt)


def index(rows):
    pairs = sorted((r["id"], r["name"]) for r in rows)
    if (
        not pairs
        or len({i for i, _ in pairs}) != len(pairs)
        or len({name for _, name in pairs}) != len(pairs)
        or any(type(i) is not int or not name or not isinstance(name, str) for i, name in pairs)
    ):
        raise ValueError("Incomplete or ambiguous Valve catalog")
    return {"count": len(pairs), "sha256": hashlib.sha256(json.dumps(pairs).encode()).hexdigest()}


def one(rows, name):
    matches = [r for r in rows if r["name"] == name]
    if len(matches) != 1:
        raise ValueError(f"Expected one record for {name}")
    return matches[0]


def sample(get=fetch):
    def data(endpoint, query=""):
        return get(f"{FEED}{endpoint}?language=english{query}")["result"]["data"]

    version = get(VERSION)["result"]
    notes = get(FEED + "patchnoteslist?language=english")
    client = version["active_version"]
    patch = max(notes["patches"], key=lambda p: p["patch_timestamp"])["patch_number"]
    if (
        version["success"] is not True
        or not notes["success"]
        or type(client) is not int
        or client <= 0
        or not re.fullmatch(r"\d+\.\d+[a-z]?", patch)
    ):
        raise ValueError("Invalid Valve version")
    heroes = data("herolist")["heroes"]
    items = data("itemlist")["itemabilities"]
    result = {"client": client, "patch": patch, "heroes": index(heroes), "items": index(items)}
    abilities = []
    for name in ("npc_dota_hero_axe", "npc_dota_hero_bane"):
        hero_id = one(heroes, name)["id"]
        details = data("herodata", f"&hero_id={hero_id}")["heroes"]
        abilities.extend(one(details, name)["abilities"])
    blink_id = one(items, "item_blink")["id"]
    abilities.extend(data("itemdata", f"&item_id={blink_id}")["items"])
    for name, fields in WATCH.items():
        record = one(abilities, name)
        values = {k: record[k] for k in ("cast_ranges", "cast_points", "mana_costs", "cooldowns")}
        if name == "item_blink":
            values["item_cost"] = [record["item_cost"]]
        for field in fields:
            values[field] = one(record["special_values"], field)["values_float"]
        for field, levels in values.items():
            if (
                not isinstance(levels, list)
                or not levels
                or any(type(x) not in (int, float) or not math.isfinite(x) for x in levels)
            ):
                raise ValueError(f"Invalid values for {name}.{field}")
        result[name] = values
    return result


def report(old, new):
    if old.keys() != new.keys():
        raise ValueError("Baseline schema mismatch")
    changes, impact = [], []
    for name, value in new.items():
        before = old[name]
        if value == before:
            continue
        impact.append(IMPACT[name])
        if isinstance(value, dict):
            if value.keys() != before.keys():
                raise ValueError(f"Baseline schema mismatch: {name}")
            for field, levels in value.items():
                if before[field] != levels:
                    changes.append(f"- `{name}.{field}`  {before[field]} → {levels}")
        else:
            changes.append(f"- `{name}`  {before} → {value}")
    if not changes:
        return ""
    return "\n".join(
        [
            "## Valve 数据与仓库基线有差异",
            "",
            *changes,
            "",
            "## 可能影响与建议复测",
            "",
            *[f"- {line}" for line in impact],
            "",
            "以上为官网信号。先在 Linux 核对同版游戏配置并验证相关场景，再通过 PR 更新基线。",
            f"[官方补丁说明](https://www.dota2.com/patches/{new['patch']})",
        ]
    )


def confirmed_report(old, current, read_again=sample):
    diff = report(old, current)
    if diff and read_again() != current:
        raise ValueError("Valve data changed between requests; skipping notification")
    return diff


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--report", type=Path, help="Write only actionable differences here")
    mode.add_argument("--snapshot", action="store_true", help="Print a candidate baseline to stdout")
    args = parser.parse_args()
    current = sample()
    if args.snapshot:
        print(json.dumps(current, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        diff = confirmed_report(json.loads(BASELINE.read_text()), current)
        if args.report:
            args.report.write_text(diff)
        print(
            diff
            or f"已检查 Valve 客户端版本 {current['client']}、补丁 {current['patch']}、英雄与物品索引及关注字段，未发现变化。"
        )
