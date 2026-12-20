//! Predict all three controlled schedules before either actor casts.
//! Timing and bounded recovery are experiment assumptions, never post-hit inputs.
use crate::{combat::{points, Outcome, Pair}, metadata::Metadata};

pub fn estimate(db: &Metadata<'_>, line: &str) -> Result<String, &'static str> {
    let fields: Vec<_> = line.split_whitespace().collect();
    let ["1", hp, cap, "1", "1", "1", "0"] = fields.as_slice() else {
        return Err("expected Bane, level-one spells, Grave and no Pipe");
    };
    let spell = |name, key| points(db.at_level("ability", name, key, 1).ok_or("missing damage")?);
    let start = Pair {
        hp: hp.parse().map_err(|_| "invalid HP")?,
        max_hp: cap.parse().map_err(|_| "invalid cap")?,
        sap: spell("bane_brain_sap", "brain_sap_damage")?,
        blade: spell("axe_culling_blade", "damage")?,
        sap_ms: 500, blade_ms: 1500, grave_until_ms: Some(2000), max_regen: 6,
    };
    let reversed = Pair { sap_ms: 1500, blade_ms: 500, ..start };
    let mut reply = Vec::new();
    for (label, pair) in [("sap-first", start), ("blade-first", reversed),
        ("expire", Pair { grave_until_ms: Some(1000), ..reversed })] {
        let forecast = pair.forecast()?;
        let [low, high] = forecast.traces;
        let min = low.second.ok_or("requires two impacts")?;
        let max = high.second.ok_or("requires two impacts")?;
        let verdict = match forecast.outcome {
            Outcome::Dead => "dead", Outcome::Alive => "alive", Outcome::Uncertain => "unknown",
        };
        reply.push(format!("{label} {} {} {} {} {verdict}",
            low.first.after, max.before, min.after, max.after));
    }
    Ok(reply.join(" "))
}
