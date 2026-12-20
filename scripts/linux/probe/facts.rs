//! Only level-one spells in this calibrated experiment. Timings measured in matches stay separate.
use super::{metadata::Metadata, tactics::BUILD};
use std::{env, fs, io, io::Write, path::PathBuf, process::{Command, Stdio}};

pub const SNAPSHOT: &str = "27523821-347c2a080616d56b";
const FILE_SHA256: &str = "feac82aff8bd58e7a2a2a122bddf7b4f03902458aa8de543f5e977b42b00aa42";

#[derive(Clone, Copy, Debug)]
pub struct Facts {
    pub damage: i32,
    pub duration_ms: u32,
    pub radius: i32,
    pub blink: i32,
}

impl Facts {
    pub fn read(db: &Metadata<'_>) -> Result<Self, &'static str> {
        let number = |kind, name, field, scale: f64| {
            let value = db.at_level(kind, name, field, 1).ok_or("missing level-one field")? * scale;
            if !(1.0..=60000.0).contains(&value) || (value - value.round()).abs() > 1e-6 {
                return Err("invalid level-one field");
            }
            Ok(value.round() as i32)
        };
        Ok(Self {
            damage: number("ability", "bane_brain_sap", "brain_sap_damage", 1.0)?,
            duration_ms: number("ability", "axe_berserkers_call", "duration", 1000.0)? as u32,
            radius: number("ability", "axe_berserkers_call", "radius", 1.0)?,
            blink: number("item", "item_blink", "blink_range", 1.0)?,
        })
    }
}

fn invalid(reason: &'static str) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, reason)
}

pub enum Mode { Live, Replay, Export(Option<PathBuf>) }

pub fn verified_table(mode: &Mode) -> io::Result<String> {
    let mut path = match mode {
        Mode::Export(Some(file)) => file.clone(),
        _ => env::current_exe()?.with_file_name("numbers.tsv"),
    };
    // A separately rebuilt replay binary can use the calibration archive on the host.
    if matches!(mode, Mode::Replay) && !path.try_exists()? {
        let home = env::var_os("DOTA2_HOME").ok_or_else(|| invalid("set DOTA2_HOME for offline replay"))?;
        path = PathBuf::from(home).join("metadata").join(SNAPSHOT).join("numbers.tsv");
    }
    let text = fs::read_to_string(&path)?;
    // Check exactly the bytes we parse, including the header. Linux host and match image use coreutils.
    let mut hash = Command::new("sha256sum").stdin(Stdio::piped()).stdout(Stdio::piped()).spawn()?;
    hash.stdin.take().unwrap().write_all(text.as_bytes())?;
    let out = hash.wait_with_output()?;
    if !out.status.success() || out.stdout.split(|&v| v == b' ').next() != Some(FILE_SHA256.as_bytes()) {
        return Err(invalid("numbers.tsv does not match calibrated snapshot"));
    }
    Ok(text)
}

pub fn load(mode: Mode) -> io::Result<Facts> {
    let text = verified_table(&mode)?;
    let db = Metadata::parse(&text, BUILD.parse().unwrap()).map_err(invalid)?;
    let facts = Facts::read(&db).map_err(invalid)?;
    if matches!(mode, Mode::Export(_)) {
        println!("-- snapshot={SNAPSHOT} build={} client={} table_sha256={}", db.build, db.client, db.digest);
        println!("return {{blink={}, radius={}, duration_ms={}, damage={}}}",
                 facts.blink, facts.radius, facts.duration_ms, facts.damage);
    }
    Ok(facts)
}

#[cfg(test)]
pub const FIXTURE: Facts = Facts { damage: 90, duration_ms: 2100, radius: 315, blink: 1200 };

#[cfg(test)]
mod tests {
    use super::*;

    fn sample(damage: &str, duration: &str) -> Result<Facts, &'static str> {
        let text = format!(
            "dota2mind-v1\t123\t42\t4\t{}\n\
             ability\tbane_brain_sap\tbrain_sap_damage\t{damage} 160\n\
             ability\taxe_berserkers_call\tduration\t{duration} 2.4\n\
             ability\taxe_berserkers_call\tradius\t315\n\
             item\titem_blink\tblink_range\t1200\n", "a".repeat(64));
        Facts::read(&Metadata::parse(&text, 123)?)
    }

    #[test]
    fn select_level_one_and_preserve_integer_units() {
        let f = sample("88", "2.1").unwrap();
        assert_eq!((f.damage, f.duration_ms, f.radius, f.blink), (88, 2100, 315, 1200));
        assert!(sample("90.5", "2.1").is_err());
        assert!(sample("90", "0").is_err());
        assert!(sample("90", "2.1001").is_err());
    }

    #[test]
    fn short_control_changes_v1_but_long_control_keeps_the_measured_cap() {
        let choose = |duration| crate::tactics::decide(1650, false, sample("90", duration).unwrap()).0;
        assert_eq!(choose("1.9"), "stop");
        assert_eq!(choose("2.1"), "blink");
        assert_eq!(crate::tactics::decide(1700, false, sample("90", "2.1").unwrap()).0, "stop");
    }

    #[test]
    fn damage_changes_v1_trace_v2_and_v3_returns() {
        let sight = crate::motion::Sight { span: 300, before: 390, distance: 390, range: 625 };
        for (damage, v2, v3) in [("40", "stop", "stop"), ("88", "blink", "stop"), ("90", "blink", "blink")] {
            let f = sample(damage, "2.1").unwrap();
            let (_, trace) = crate::tactics::decide(0, true, f);
            assert_eq!(trace.split_whitespace().nth(5), Some(damage));
            assert_eq!(sight.decide(0, 0, true, f.damage).0, v2);
            assert_eq!(crate::adaptive::decide(sight, 0, 0, 0, f.damage).0, v3);
        }
    }
}
