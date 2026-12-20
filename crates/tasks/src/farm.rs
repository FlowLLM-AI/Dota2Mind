//! Select among reachable, permitted resources. A caller can withhold a
//! teammate's creep or a reserved wave without changing the local ranking.
use super::Situation;

#[derive(Clone, Copy, Debug, Default)]
pub struct Opportunities {
    pub last_hit: bool,
    pub creep: bool,
    pub wave: bool,
    pub building: bool,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Plan {
    LastHit,
    Clear,
    ApproachWave,
    Regroup,
    Push,
    Lane,
}

pub fn choose(s: Situation, offers: Opportunities) -> Plan {
    if offers.last_hit {
        return Plan::LastHit;
    }
    if s.isolated {
        let safe = offers.wave && s.threat.enemies == 0
            && s.health_pct >= 60 && s.threat.recent_loss == 0;
        return match (safe, offers.creep) {
            (false, _) => Plan::Regroup,
            (true, true) => Plan::Clear,
            (true, false) => Plan::ApproachWave,
        };
    }
    if offers.creep {
        Plan::Clear
    } else if offers.building && s.threat.allies > 0 {
        Plan::Push
    } else {
        Plan::Lane
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn distinguish_missing_resource_from_a_safe_wave() {
        let mut s = super::super::example();
        let mut offers = Opportunities { building: true, ..Default::default() };
        assert_eq!(choose(s, offers), Plan::Lane);
        s.threat.allies = 1;
        assert_eq!(choose(s, offers), Plan::Push);
        s.threat.allies = 0;
        s.isolated = true;
        offers.wave = true;
        assert_eq!(choose(s, offers), Plan::ApproachWave);
        offers.creep = true;
        assert_eq!(choose(s, offers), Plan::Clear);
        s.threat.recent_loss = 1;
        assert_eq!(choose(s, offers), Plan::Regroup);
    }
}
