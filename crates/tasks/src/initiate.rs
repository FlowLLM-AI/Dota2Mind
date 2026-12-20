//! A ready control at the current location takes precedence over moving in.
//! Only the hero adapter can offer a valid gap closer and its follow-up.
use super::Situation;

#[derive(Clone, Copy, Debug)]
pub struct Control {
    pub in_range: bool,
    pub can_close: bool,
    pub min_entry_hp: u32,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Plan {
    Direct,
    CloseThenControl,
}

pub fn choose(s: Situation, control: Control) -> Option<Plan> {
    if control.in_range {
        Some(Plan::Direct)
    } else if control.can_close && s.health_pct >= control.min_entry_hp
        && s.threat.allies > 0 && s.threat.enemies <= s.threat.allies + 1
    {
        Some(Plan::CloseThenControl)
    } else {
        None
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn gap_close_is_optional_and_has_a_per_adapter_health_floor() {
        let mut s = super::super::example();
        s.threat.enemies = 1;
        let mut c = Control { in_range: false, can_close: true, min_entry_hp: 80 };
        assert_eq!(choose(s, c), None);
        s.threat.allies = 1;
        assert_eq!(choose(s, c), Some(Plan::CloseThenControl));
        c.min_entry_hp = 81;
        assert_eq!(choose(s, c), None);
        c.in_range = true;
        assert_eq!(choose(s, c), Some(Plan::Direct));
    }
}
