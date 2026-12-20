//! Calibrated isolated spell-damage fixture, not a general attack simulator.
use crate::metadata::Metadata;

fn physical(raw: f64, armor: f64) -> f64 {
    let x = 0.06 * armor;
    raw * (1.0 - x / (1.0 + x.abs()))
}

// Only for a fresh, magic-only barrier. Carry unused capacity into the next pulse.
fn absorb(incoming: f64, remaining: &mut f64) -> f64 {
    let used = incoming.min(*remaining);
    // The measured Pipe pair carries an integer pool into the next impact.
    *remaining -= used.floor();
    incoming - used
}

fn number(s: &str, min: f64, max: f64) -> Result<f64, &'static str> {
    s.parse::<f64>().ok().filter(|n| (min..=max).contains(n)).ok_or("unknown or invalid stat")
}

pub fn estimate(db: &Metadata<'_>, line: &str) -> Result<String, &'static str> {
    let fields: Vec<_> = line.split_whitespace().collect();
    let [actor, level, hp, armor, mr, spell_amp, pipe, grave, kaya] = fields.as_slice() else {
        return Err("invalid damage observation");
    };
    let level = level.parse::<usize>().map_err(|_| "invalid level")?;
    let hp = hp.parse::<u32>().ok().filter(|&n| n > 0).ok_or("invalid health")?;
    let armor = number(armor, -100.0, 100.0)?;
    let mr = number(mr, -1.0, 1.0)?;
    let kaya = number(kaya, 0.0, 100.0)?;
    let flag = |s: &str| match s { "0" => Ok(false), "1" => Ok(true), _ => Err("unknown protection") };
    let (pipe, grave) = (flag(pipe)?, flag(grave)?);
    if number(spell_amp, 0.0, 1.0)? != 0.0 || (pipe && grave) {
        return Err("unsupported amplifier or protection combination");
    }
    let stat = |kind, name, key, lv| db.at_level(kind, name, key, lv).ok_or("missing damage parameter");
    match *actor {
        "1" if (1..=4).contains(&level) => {
            if kaya != 0.0 && kaya != stat("item","item_kaya","spell_amp",1)? {
                return Err("unverified Kaya value");
            }
            let raw = stat("ability","bane_brain_sap","brain_sap_damage",level)?;
            let amplified = raw * (1.0 + kaya / 100.0);
            let magic = amplified * (1.0 - mr);
            if pipe {
                let mut shield = stat("item","item_pipe","barrier_block",1)?;
                let first = absorb(magic, &mut shield);
                let second = absorb(2.0*magic, &mut shield);
                return Ok(format!("fresh_pipe {raw} {first:.5} {second:.5} {shield:.5}"));
            }
            if grave {
                let loss = amplified.min((hp - 1) as f64);
                return Ok(format!("grave {raw} {amplified:.5} {loss:.5}"));
            }
            let blocked = physical((amplified - 16.0).max(0.0), armor);
            let full = physical(amplified, armor);
            Ok(format!("hits {raw} {blocked:.5} {full:.5} {magic:.5} {amplified:.5}"))
        }
        "2" if (1..=3).contains(&level) && kaya == 0.0 && !pipe => {
            let threshold = stat("ability","axe_culling_blade","damage",level)?;
            let execute = (hp as f64) <= threshold;
            Ok(format!("blade {threshold} {} {}", execute as u8, (hp as f64 - threshold).max(0.0)))
        }
        _ => Err("unsupported damage case"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn signed_armor() {
        assert_eq!(physical(300.0, 0.0), 300.0);
        assert!((physical(300.0, 15.0) - 157.89474).abs() < 0.001);
        assert!((physical(300.0, -9.0) - 405.19481).abs() < 0.001);
    }

    #[test]
    fn consecutive_pulses_do_not_refresh_pipe() {
        let mut shield = 425.0;
        assert_eq!(absorb(159.252, &mut shield), 0.0);
        assert_eq!(shield, 266.0);
        assert!((absorb(318.504, &mut shield) - 52.504).abs() < 0.001);
        assert_eq!(shield, 0.0);
    }

    #[test]
    fn do_not_model_execution_as_ordinary_damage() {
        let text = format!("dota2mind-v1\t1\t1\t2\t{}\n\
            ability\tbane_brain_sap\tbrain_sap_damage\t90 160 230 300\n\
            ability\taxe_culling_blade\tdamage\t275 375 475\n", "a".repeat(64));
        let db = Metadata::parse(&text, 1).unwrap();
        assert_eq!(estimate(&db,"1 4 200 3 0.28 0 0 1 0").unwrap(),"grave 300 300.00000 199.00000");
        assert_eq!(estimate(&db,"2 1 275 3 0.28 0 0 1 0").unwrap(),"blade 275 1 0");
        assert_eq!(estimate(&db,"2 1 276 3 0.28 0 0 0 0").unwrap(),"blade 275 0 1");
        for unknown in ["2 0 275 3 0 0 0 0 0","1 4 200 NaN 0 0 0 0 0","1 4 200 3 - 0 0 0 0",
                        "1 4 200 3 0 0 1 1 0","2 1 275 3 0 0 1 0 0"] {
            assert!(estimate(&db, unknown).is_err());
        }
    }
}
