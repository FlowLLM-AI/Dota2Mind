//! Pure, single-target calculations. No game API, disk access, clock or random draws.
//! Inputs are calibrated values at impact. The caller verifies the build and spell variants.

/// Physical spell after a known flat block, with signed armor.
pub fn physical(raw: f64, armor: f64, block: f64) -> f64 {
    let x = 0.06 * armor;
    (raw - block).max(0.0) * (1.0 - x / (1.0 + x.abs()))
}

/// A measured integer Pipe pool. Only post-resistance magic reaches this layer.
#[derive(Clone, Copy, Debug)]
pub struct Pipe {
    pub remaining: u32,
}

impl Pipe {
    pub fn absorb(&mut self, incoming: f64) -> f64 {
        let used = incoming.min(f64::from(self.remaining));
        self.remaining -= used.floor() as u32;
        incoming - used
    }
}

pub fn magic(raw: f64, resistance: f64) -> f64 {
    raw * (1.0 - resistance)
}

/// Use this only after checking that the calibrated snapshot supplies an integer.
pub fn points(value: f64) -> Result<u32, &'static str> {
    if value.fract() == 0.0 && (1.0..=f64::from(u32::MAX)).contains(&value) {
        Ok(value as u32)
    } else {
        Err("expected positive integer points")
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Spell {
    Pure(u32),
    Blade(u32),
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Impact {
    pub spell: Spell,
    pub before: u32,
    pub after: u32,
    pub grave: bool,
    pub executed: bool,
}

/// Ordinary pure damage respects Shallow Grave. A successful execution bypasses it.
pub fn hit(hp: u32, spell: Spell, grave: bool) -> Impact {
    let points = match spell { Spell::Pure(n) | Spell::Blade(n) => n };
    let executed = hp > 0 && matches!(spell, Spell::Blade(_)) && hp <= points;
    let floor = u32::from(hp > 0 && grave && !executed);
    Impact { spell, before: hp, after: hp.saturating_sub(points).max(floor), grave, executed }
}

/// Two integer impacts on the same time axis. No other damage or healing except
/// the supplied upper bound on whole HP regenerated between the two impacts.
#[derive(Clone, Copy, Debug)]
pub struct Pair {
    pub hp: u32,
    pub max_hp: u32,
    pub sap: u32,
    pub blade: u32,
    pub sap_ms: u32,
    pub blade_ms: u32,
    /// Exclusive end. Zero means no Grave, None means unknown protection.
    pub grave_until_ms: Option<u32>,
    pub max_regen: u32,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Outcome { Dead, Alive, Uncertain }

#[derive(Clone, Copy, Debug)]
pub struct Trace {
    pub first: Impact,
    pub second: Option<Impact>,
}

impl Trace {
    fn remaining(self) -> u32 {
        self.second.unwrap_or(self.first).after
    }
}

#[derive(Clone, Copy, Debug)]
pub struct Forecast {
    /// Recovery endpoints for a known order, or both orders for a tie.
    pub traces: [Trace; 2],
    pub outcome: Outcome,
}

impl Pair {
    pub fn forecast(self) -> Result<Forecast, &'static str> {
        let end = self.grave_until_ms.ok_or("unknown protection")?;
        if self.hp == 0 || self.hp > self.max_hp || self.sap == 0 || self.blade == 0 {
            return Err("invalid target or spell");
        }
        let sap = (self.sap_ms, Spell::Pure(self.sap));
        let blade = (self.blade_ms, Spell::Blade(self.blade));
        let trace = |a: (u32, Spell), b: (u32, Spell), regen| {
            let first = hit(self.hp, a.1, a.0 < end);
            let second = (first.after > 0).then(|| {
                let hp = first.after.saturating_add(regen).min(self.max_hp);
                hit(hp, b.1, b.0 < end)
            });
            Trace { first, second }
        };
        // With fixed order, final HP is monotone in recovery for these two spells.
        // At equal timestamps there is no recovery, but either order is possible.
        let traces = if sap.0 == blade.0 {
            [trace(sap, blade, 0), trace(blade, sap, 0)]
        } else {
            let (a, b) = if sap.0 < blade.0 { (sap, blade) } else { (blade, sap) };
            [trace(a, b, 0), trace(a, b, self.max_regen)]
        };
        let outcome = match traces.map(|t| t.remaining() == 0) {
            [true, true] => Outcome::Dead,
            [false, false] => Outcome::Alive,
            _ => Outcome::Uncertain,
        };
        Ok(Forecast { traces, outcome })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const BASE: Pair = Pair { hp: 350, max_hp: 760, sap: 90, blade: 275, sap_ms: 500,
        blade_ms: 1500, grave_until_ms: Some(2000), max_regen: 6 };

    #[test]
    fn signed_armor_and_flat_block() {
        assert_eq!(physical(300.0, 0.0, 0.0), 300.0);
        assert!((physical(300.0, 15.0, 0.0) - 157.89474).abs() < 0.001);
        assert!((physical(300.0, -9.0, 0.0) - 405.19481).abs() < 0.001);
        assert!((physical(300.0, 3.0, 16.0) - 240.678).abs() < 0.001);
    }

    #[test]
    fn pipe_carries_integer_pool() {
        let mut pipe = Pipe { remaining: 425 };
        assert_eq!(pipe.absorb(159.252), 0.0);
        assert_eq!(pipe.remaining, 266);
        assert!((pipe.absorb(318.504) - 52.504).abs() < 0.001);
        assert_eq!(pipe.remaining, 0);
    }

    #[test]
    fn order_changes_survival() {
        let sap = BASE.forecast().unwrap();
        assert_eq!(sap.outcome, Outcome::Dead);
        assert!(sap.traces.iter().all(|t| t.first.after == 260 && t.second.unwrap().executed));
        let reversed = Pair { blade_ms: 100, ..BASE };
        let blade = reversed.forecast().unwrap();
        assert_eq!(blade.outcome, Outcome::Alive);
        assert!(blade.traces.iter().all(|t| t.first.after == 75 && t.second.unwrap().after == 1));
        assert_eq!(Pair { grave_until_ms: Some(500), ..reversed }.forecast().unwrap().outcome,
                   Outcome::Dead);
    }

    #[test]
    fn simultaneous_hits_explore_both_orders_without_regen() {
        let result = Pair { blade_ms: 500, ..BASE }.forecast().unwrap();
        assert_ne!(result.traces[0].first.spell, result.traces[1].first.spell);
        assert_eq!(result.outcome, Outcome::Uncertain);
        assert_eq!(Pair { grave_until_ms: Some(0), blade_ms: 500, ..BASE }.forecast().unwrap().outcome,
                   Outcome::Dead);
    }

    #[test]
    fn regen_crossing_threshold_and_death_stop() {
        let close = Pair { hp: 365, ..BASE }.forecast().unwrap();
        assert_eq!(close.outcome, Outcome::Uncertain);
        assert_eq!(close.traces[0].second.unwrap().before, 275);
        assert_eq!(close.traces[1].second.unwrap().after, 6);
        let lethal = Pair { hp: 90, grave_until_ms: Some(0), ..BASE }.forecast().unwrap();
        assert!(lethal.traces[0].second.is_none());
        assert_eq!(lethal.outcome, Outcome::Dead);
    }

    #[test]
    fn bounds_cover_intermediate_regeneration() {
        for hp in 1..=760 {
            for blade_ms in [100, 1500] {
                for end in [0, 300, 1000, 2000] {
                    let pair = Pair { hp, blade_ms, grave_until_ms: Some(end), ..BASE };
                    let [lo, hi] = pair.forecast().unwrap().traces.map(Trace::remaining);
                    for gain in 0..=pair.max_regen {
                        let test = Pair { max_regen: gain, ..pair }.forecast().unwrap();
                        assert!((lo..=hi).contains(&test.traces[1].remaining()));
                    }
                }
            }
        }
    }

    #[test]
    fn missing_or_invalid_inputs_fail() {
        assert!(Pair { grave_until_ms: None, ..BASE }.forecast().is_err());
        assert!(Pair { hp: 761, ..BASE }.forecast().is_err());
        assert!(Pair { sap: 0, ..BASE }.forecast().is_err());
        for invalid in [f64::NAN, f64::INFINITY, -1.0, 0.0, 300.5] {
            assert!(points(invalid).is_err());
        }
    }
}
