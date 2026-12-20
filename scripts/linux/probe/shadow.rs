//! Conditional damage and follow-up forecasts. Inputs contain no server events.
use crate::{
    combat::{hit, physical, points, Spell},
    http, metadata::Metadata, tactics::BUILD,
};
use std::{io, net::TcpListener};

fn stat(s: &str) -> Result<f64, &'static str> {
    s.parse::<f64>().ok().filter(|n| n.is_finite()).ok_or("invalid stat")
}

pub fn estimate(db: &Metadata<'_>, line: &str) -> Result<String, &'static str> {
    let f: Vec<_> = line.split_whitespace().collect();
    let [id @ ("1" | "2"), kind, t, target, rest @ ..] = f.as_slice() else {
        return Err("invalid envelope");
    };
    if !matches!(*target, "5"|"6"|"7"|"8"|"9") || stat(t)? < 0.0 { return Err("wrong target or time"); }
    let key = format!("{id} {kind} {t} {target}");
    match (*kind, rest) {
        ("cast", [level, hp, cap, regen, live, old, grave, other, distance, range, speed]) => {
            let level = level.parse::<usize>().map_err(|_| "invalid level")?;
            let hp = points(stat(hp)?)?;
            let cap = points(stat(cap)?)?;
            let bane = *id == "1";
            let (ability, field) = if bane { ("bane_brain_sap","brain_sap_damage") }
                else { ("axe_culling_blade","damage") };
            let base = points(db.at_level("ability",ability,field,level).ok_or("level missing")?)?;
            let point = db.at_level("ability",ability,"AbilityCastPoint",1).ok_or("missing windup")?;
            let (distance, range, speed) = (stat(distance)?, stat(range)?, stat(speed)?);
            if hp > cap || distance < 0.0 || range < 0.0 || speed < 0.0 || stat(old)? < 0.0 {
                return Err("invalid cast observation");
            }
            let walk = (distance - range).max(0.0) / speed.max(1.0);
            let delay = point + walk;
            let gain = (stat(regen)?.max(0.0)*delay).ceil() as u32;
            let before = hp.saturating_add(gain).min(cap);
            let live = stat(live)?;
            if *other != "0" || !matches!(*grave,"0"|"1") || delay > 2.0 {
                return Ok(format!("{key} unknown"));
            }
            // Prefer the visible effective value. Zero can mean an unavailable special.
            let amount = if live > 0.0 { points(live)? } else { base };
            let spell = if bane { Spell::Pure(amount) } else { Spell::Blade(amount) };
            let after = hit(before, spell, *grave == "1").after;
            Ok(format!("{key} {base} {amount} {delay:.4} {before} {after}"))
        }
        ("risk", ["attack"|"retreat"|"other", hp, armor, distance, all, focus, eta]) => {
            let (hp, armor, all, focus, eta) = (stat(hp)?,stat(armor)?,stat(all)?,stat(focus)?,stat(eta)?);
            if stat(distance)? < 0.0 || hp <= 0.0 || focus < 0.0 || all < focus || eta < 0.0 {
                return Err("invalid risk input");
            }
            let loss = |rate| physical(3.0*rate, armor, 0.0).min(hp).round() as u32;
            Ok(format!("{key} {} {} {}", loss(focus), loss(all), u8::from(eta <= 2.0)))
        }
        _ => Err("invalid observation"),
    }
}

pub fn serve(text: &str) -> io::Result<()> {
    let db = Metadata::parse(text, BUILD.parse().unwrap())
        .map_err(|e| io::Error::new(io::ErrorKind::InvalidData, e))?;
    for connection in TcpListener::bind("127.0.0.1:4102")?.incoming() {
        let stream = connection?;
        let Ok(bytes) = http::read(&stream) else { continue };
        let Ok(body) = std::str::from_utf8(&bytes) else { continue };
        let Some(line) = body.strip_prefix('"').and_then(|s| s.strip_suffix('"')) else { continue };
        let reply = estimate(&db, line).unwrap_or_else(|err| {
            eprintln!("shadow: {err} {line}");
            "invalid".to_owned()
        });
        let _ = http::reply(stream, format!("\"{reply}\"").as_bytes());
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn predict(line: &str) -> Result<String, &'static str> {
        let table = format!("dota2mind-v1\t1\t1\t4\t{}\n\
            ability\tbane_brain_sap\tbrain_sap_damage\t90 160 230 300\n\
            ability\tbane_brain_sap\tAbilityCastPoint\t0.2\n\
            ability\taxe_culling_blade\tdamage\t275 375 475\n\
            ability\taxe_culling_blade\tAbilityCastPoint\t0.3\n", "a".repeat(64));
        estimate(&Metadata::parse(&table, 1).unwrap(), line)
    }

    #[test]
    fn effective_value_and_table_are_distinct_from_policy() {
        let line = "2 cast 120.000 5 1 260 760 0 275 250 1 0 150 175 300";
        assert_eq!(predict(line).unwrap(),"2 cast 120.000 5 275 275 0.3000 260 0");
        assert_eq!(predict(&line.replace("275 250", "0 999")).unwrap(), predict(line).unwrap());
        assert!(predict(&line.replace("275 250","305 250")).unwrap().contains("275 305"));
    }

    #[test]
    fn protection_and_walking_change_impact() {
        let line = "1 cast 1.000 6 1 80 760 4 90 90 1 0 925 625 300";
        assert_eq!(predict(line).unwrap(),"1 cast 1.000 6 90 90 1.2000 85 1");
        for variant in [line.replace("1 0 925","1 1 925"), line.replace("925", "1625")] {
            assert!(predict(&variant).unwrap().ends_with(" unknown"));
        }
        assert!(predict(&line.replace("4 90","NaN 90")).is_err());
        assert!(predict(&line.replace("6 1 80","6 0 80")).is_err());
    }

    #[test]
    fn exposure_is_capped_and_eta_is_inclusive() {
        let line = "1 risk 11.0 5 attack 150 0 520 100 30 2";
        assert_eq!(predict(line).unwrap(), "1 risk 11.0 5 90 150 1");
        assert!(predict(&line.replace("30 2", "30 2.1")).unwrap().ends_with(" 0"));
        assert!(predict(&line.replace("100 30", "10 30")).is_err());
        assert!(predict(&line.replace("5 attack","2 attack")).is_err());
    }
}
