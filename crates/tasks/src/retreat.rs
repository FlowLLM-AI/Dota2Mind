//! Emergency actions can bypass simulation. Otherwise preserve the risk
//! counts for audit, even when the hero elects to activate a defensive item.
use super::{risk::{Pool, Risk, CASES}, Situation};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Emergency {
    Recover,
    LeaveTower,
}

pub fn emergency(hp: u32, recovering: bool, tower: bool) -> Option<Emergency> {
    if recovering || hp <= 22 {
        Some(Emergency::Recover)
    } else if tower {
        Some(Emergency::LeaveTower)
    } else {
        None
    }
}

pub struct Assessment {
    pub withdraw: bool,
    pub risk: Option<Risk>,
}

pub fn assess(pool: &mut Pool, s: Situation, recently_exposed: bool) -> Assessment {
    let t = s.threat;
    let hp = s.health_pct;
    let risk = (t.enemies > 0).then(|| pool.evaluate(t));
    let danger = risk.map_or(false, |r|
        r.hold * 4 >= CASES && (r.leave < r.hold || hp <= 40));
    let alone = t.allies == 0;
    let guard = recently_exposed && (alone || (t.allies == 1 && t.enemies != 1));
    let withdraw = danger || guard
        || (alone && t.enemies > 0 && (hp < 60 || s.isolated))
        || (t.enemies > t.allies + 1 && (hp < 78 || alone))
        || (t.enemies > 0 && t.recent_loss * 5 >= t.max_hp && hp < 70);
    Assessment { withdraw, risk }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn fog_guard_needs_no_grid_and_never_suppresses_an_emergency() {
        let mut pool = Pool::new(1);
        let mut s = super::super::example();
        let a = assess(&mut pool, s, true);
        assert!(a.withdraw && a.risk.is_none());
        s.threat.allies = 2;
        assert!(!assess(&mut pool, s, true).withdraw);
        assert_eq!(emergency(22, false, true), Some(Emergency::Recover));
        assert_eq!(emergency(23, false, true), Some(Emergency::LeaveTower));
    }
}
