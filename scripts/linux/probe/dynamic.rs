//! Field-specific interpretation for this Axe/Bane fixture on the calibrated build.
//! Only observations made before the cast enter the estimate. Missing readings stay unknown.
use crate::{http, metadata::Metadata, tactics::BUILD};
use std::io::{self, BufRead};

#[derive(Clone, Copy, Debug)]
struct Observation {
    // Skill level, then either Sap damage or Call radius, from the bot's own ability.
    level: usize,
    value: Option<f64>,
    range: Option<f64>,
    cooldown: Option<f64>,
    lens: Option<f64>,
    core_pct: Option<f64>,
}

impl Observation {
    fn range_with_lens(self) -> Option<f64> {
        Some(self.range? + self.lens?)
    }

    fn cooldown_with_core(self) -> Option<f64> {
        Some(self.cooldown? * (1.0 - self.core_pct? / 100.0))
    }
}

fn show(value: Option<f64>) -> String {
    value.map_or_else(|| "-".to_owned(), |v| format!("{v:.3}"))
}

fn estimate(db: &Metadata<'_>, line: &str) -> Result<String, &'static str> {
    let row: Vec<_> = line.split_whitespace().collect();
    let [id, level, value, range, cooldown, lens, core] = row.as_slice() else {
        return Err("expected actor level special range cooldown lens core_pct");
    };
    let level = level.parse::<usize>().map_err(|_| "invalid skill level")?;
    if !(1..=4).contains(&level) { return Err("unlearned or invalid skill level"); }
    let reading = |s: &str| -> Result<Option<f64>, &'static str> {
        if s == "-" { return Ok(None); }
        let v = s.parse::<f64>().map_err(|_| "invalid observation")?;
        if !v.is_finite() || v < 0.0 { return Err("invalid observation"); }
        Ok(Some(v))
    };
    let obs = Observation {
        level, value: reading(value)?, range: reading(range)?, cooldown: reading(cooldown)?,
        lens: reading(lens)?, core_pct: reading(core)?,
    };
    let (name, key) = match *id {
        "1" => ("bane_brain_sap", "brain_sap_damage"),
        "2" => ("axe_berserkers_call", "radius"),
        _ => return Err("invalid actor"),
    };
    for (item, field, bonus) in [
        ("item_aether_lens", "cast_range_bonus", obs.lens),
        ("item_octarine_core", "bonus_cooldown", obs.core_pct),
    ] {
        if let Some(n) = bonus {
            if n != 0.0 && db.at_level("item", item, field, 1) != Some(n) {
                return Err("unsupported equipment bonus");
            }
        }
    }
    // The special value already includes the learned talent. Never add its bonus again.
    let base = |field| db.at_level("ability", name, field, obs.level);
    let effective_range = if *id == "1" { obs.range_with_lens() } else { None };
    Ok([base(key), obs.value, base("AbilityCastRange"), effective_range,
        base("AbilityCooldown"), obs.cooldown_with_core()].map(show).join(" "))
}

pub fn replay(text: &str) -> io::Result<()> {
    let invalid = |reason: &'static str| io::Error::new(io::ErrorKind::InvalidData, reason);
    let db = Metadata::parse(text, BUILD.parse().unwrap()).map_err(invalid)?;
    for line in io::stdin().lock().lines() {
        println!("{}", estimate(&db, &line?).map_err(invalid)?);
    }
    Ok(())
}

// A single listener per isolated match. Only the envelope sees the sequence number.
pub fn serve(text: &str, run: &str) -> io::Result<()> {
    let invalid = || io::Error::new(io::ErrorKind::InvalidData, "invalid dynamic request");
    let db = Metadata::parse(text, BUILD.parse().unwrap()).map_err(|_| invalid())?;
    let prefix = format!("\"{run} ");
    let mut last = [0usize; 3];
    for incoming in std::net::TcpListener::bind("127.0.0.1:4101")?.incoming() {
        let socket = incoming?;
        let bytes = http::read(&socket)?;
        let line = std::str::from_utf8(&bytes).map_err(|_| invalid())?;
        let payload = line.strip_prefix(&prefix).and_then(|s| s.strip_suffix('"')).ok_or_else(invalid)?;
        let mut fields = payload.splitn(3, ' ');
        let mut num = || fields.next().and_then(|s| s.parse::<usize>().ok()).ok_or_else(invalid);
        let (actor, seq) = (num()?, num()?);
        if !(1..=2).contains(&actor) || seq != last[actor]+1 { return Err(invalid()); }
        let values = fields.next().ok_or_else(invalid)?;
        let result = estimate(&db, &format!("{actor} {values}")).map_err(|_| invalid())?;
        last[actor] = seq;
        let body = format!("{prefix}{actor} {seq} {result}\"");
        http::reply(socket, body.as_bytes())?;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn fixture() -> String {
        format!("dota2mind-v1\t{}\t1\t6\t{}\n\
            ability\taxe_berserkers_call\tradius\t315\n\
            ability\tbane_brain_sap\tbrain_sap_damage\t90 160 230 300\n\
            ability\tbane_brain_sap\tAbilityCastRange\t625\n\
            ability\tbane_brain_sap\tAbilityCooldown\t17 15 13 11\n\
            item\titem_aether_lens\tcast_range_bonus\t200\n\
            item\titem_octarine_core\tbonus_cooldown\t20\n", BUILD, "a".repeat(64))
    }

    #[test]
    fn talent_and_shard_are_already_applied() {
        let text = fixture();
        let db = Metadata::parse(&text, BUILD.parse().unwrap()).unwrap();
        assert_eq!(estimate(&db,"1 4 575 750 7 200 20").unwrap(),
            "300.000 575.000 625.000 950.000 11.000 5.600");
        assert_eq!(estimate(&db,"2 4 385 0 12 0 0").unwrap(),
            "315.000 385.000 - - - 12.000");
    }

    #[test]
    fn absent_item_and_unknown_item_are_different() {
        let text = fixture();
        let db = Metadata::parse(&text, BUILD.parse().unwrap()).unwrap();
        assert_eq!(estimate(&db,"1 4 - 750 7 - -").unwrap(), "300.000 - 625.000 - 11.000 -");
        assert_eq!(estimate(&db,"1 4 575 750 7 0 0").unwrap(),
            "300.000 575.000 625.000 750.000 11.000 7.000");
        for bad in ["1 0 90 625 17 0 0","1 1 NaN 625 17 0 0","1 4 575 750 7 200 40"] {
            assert!(estimate(&db,bad).is_err());
        }
    }
}
