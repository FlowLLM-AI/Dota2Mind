//! Hero-independent choices for one observation. The adapter owns wire formats,
//! ability names, action priority and submission. No game handles cross this API.
#[allow(dead_code)]
#[path = "../../combat/src/lib.rs"]
pub mod combat;
pub mod farm;
pub mod initiate;
pub mod retreat;
pub mod risk;

/// Allies exclude the acting hero. Only use information available to its team.
#[derive(Clone, Copy, Debug)]
pub struct Situation {
    pub health_pct: u32,
    pub isolated: bool,
    pub threat: risk::Threat,
}

#[cfg(test)]
fn example() -> Situation {
    Situation {
        health_pct: 80,
        isolated: false,
        threat: risk::Threat {
            hp: 800, max_hp: 1000, armor10: 50, distance: 1200, dps: 0,
            focus: 0, recent_loss: 0, enemies: 0, allies: 0,
        },
    }
}
