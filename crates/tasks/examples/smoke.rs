//! Scenario 32: read-only assignment from five synthetic, already acknowledged offers.
//! No game state, player commands or remote calls. Times are relative game milliseconds.
use dota2mind_tasks::{farm, initiate, retreat, risk, Situation};

#[derive(Clone, Copy)]
struct Offer {
    player: u8,
    situation: Situation,
    farm: farm::Opportunities,
    control: initiate::Control,
    smoke: bool,
    damage: bool,
    // Can cover the carry locally, independent of travel to the gank.
    can_protect: bool,
    follow: bool,
    recovering: bool,
    // None means unavailable or no confirmation. Includes travel and cast readiness.
    ready_ms: Option<u32>,
    // The cost of leaving the current task, not hero ID or position.
    cost: u32,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Duty {
    Maintain(farm::Plan),
    Protect,
    ReassessDefense,
    Retreat,
    Open(initiate::Plan),
    Follow,
    Damage,
}

#[derive(Clone, Copy)]
struct Window {
    deadline_ms: u32,
    target_visible: bool,
    base_alarm: bool,
}

#[derive(Debug, PartialEq, Eq)]
struct Proposal {
    // Indexed by economic position minus one. The player ID travels with the duty.
    team: [(u8, Duty); 5],
    smoke_owner: Option<u8>,
    reason: &'static str,
}

fn propose(pool: &mut risk::Pool, offers: [Offer; 5], window: Window) -> Proposal {
    let mut plan = Proposal {
        team: offers.map(|m| (m.player, Duty::Protect)),
        smoke_owner: None,
        reason: "no_feasible_trio",
    };
    let mut eligible = [false; 5];
    for (i, m) in offers.iter().enumerate() {
        assert!(!offers[..i].iter().any(|other| other.player == m.player),
            "duplicate player");
        let s = m.situation;
        if retreat::emergency(s.health_pct, m.recovering, false).is_some()
            || retreat::assess(pool, s, false).withdraw
        {
            plan.team[i].1 = Duty::Retreat;
            continue;
        }
        // Reserve position 1 and a bodyguard. In this fixture the fifth position
        // stays with the carry unless position 2 has agreed to take over.
        if window.base_alarm {
            plan.team[i].1 = Duty::ReassessDefense;
        } else if i != 4 || !m.can_protect {
            plan.team[i].1 = Duty::Maintain(farm::choose(s, m.farm));
        }
        eligible[i] = i != 0 && matches!(m.ready_ms, Some(t) if t <= window.deadline_ms);
    }
    if window.base_alarm || !window.target_visible {
        plan.reason = if window.base_alarm { "request_defense" } else { "lost_target" };
        return plan;
    }
    if plan.team[0].1 == Duty::Retreat {
        plan.reason = "protect_core";
        return plan;
    }
    let mut best = None;
    for (i, lead) in offers.iter().enumerate() {
        if !eligible[i] { continue; }
        let Some(control) = initiate::choose(lead.situation, lead.control) else { continue };
        for (j, second) in offers.iter().enumerate() {
            if !eligible[j] || j == i || !second.follow { continue; }
            for (k, hit) in offers.iter().enumerate() {
                if !eligible[k] || k == i || k == j || !hit.damage { continue; }
                let group = [i, j, k];
                let Some(holder) = group.iter().find(|&&p| offers[p].smoke) else { continue };
                let cover = (1..5).find(|p| !group.contains(p)).unwrap();
                if !offers[cover].can_protect || plan.team[cover].1 == Duty::Retreat { continue; }
                let rank = (
                    u64::from(lead.cost) + u64::from(second.cost) + u64::from(hit.cost),
                    lead.player, second.player, hit.player,
                );
                if best.map_or(true, |prior| rank < prior) {
                    best = Some(rank);
                    plan.team[i].1 = Duty::Open(control);
                    plan.team[j].1 = Duty::Follow;
                    plan.team[k].1 = Duty::Damage;
                    plan.team[cover].1 = Duty::Protect;
                    plan.smoke_owner = Some(offers[*holder].player);
                    plan.reason = "propose_only";
                }
            }
        }
    }
    plan
}

const WINDOW: Window = Window { deadline_ms: 5_000, target_visible: true, base_alarm: false };

fn fixture() -> [Offer; 5] {
    // This synthetic meeting already has support. Do not infer future allies from a ping.
    let s = Situation {
        health_pct: 90, isolated: false,
        threat: risk::Threat {
            hp: 900, max_hp: 1000, armor10: 60, distance: 800,
            dps: 0, focus: 0, recent_loss: 0, enemies: 0, allies: 2,
        },
    };
    let mut members = [0, 3, 2, 1, 4].map(|player| Offer {
        player, situation: s, farm: farm::Opportunities::default(),
        control: initiate::Control { in_range: false, can_close: false, min_entry_hp: 68 },
        damage: false, follow: false, smoke: false, recovering: false,
        can_protect: false, ready_ms: Some(3_000), cost: 1,
    });
    members[0].farm.creep = true;
    members[1].damage = true;
    members[2].control.can_close = true;
    members[2].follow = true;
    members[3].smoke = true;
    members[3].follow = true;
    members[4].can_protect = true;
    members
}

fn main() {
    let mut pool = risk::Pool::new(1);
    let mut offers = fixture();
    println!("ready {:?}", propose(&mut pool, offers, WINDOW));
    offers[2].control.can_close = false;
    offers[3].control.in_range = true;
    println!("swap {:?}", propose(&mut pool, offers, WINDOW));
    offers[1].ready_ms = Some(5_001);
    println!("late {:?}", propose(&mut pool, offers, WINDOW));
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn preserve_farm_and_cover_then_swap_the_opener() {
        let mut pool = risk::Pool::new(1);
        let mut m = fixture();
        let p = propose(&mut pool, m, WINDOW);
        assert_eq!(p.smoke_owner, Some(1));
        assert_eq!(p.team[0], (0, Duty::Maintain(farm::Plan::Clear)));
        assert_eq!(p.team[1], (3, Duty::Damage));
        assert_eq!(p.team[2], (2, Duty::Open(initiate::Plan::CloseThenControl)));
        assert_eq!(p.team[3], (1, Duty::Follow));
        assert_eq!(p.team[4], (4, Duty::Protect));
        m[2].control.can_close = false;
        assert_eq!(propose(&mut pool, m, WINDOW).smoke_owner, None);
        m[3].control.in_range = true;
        let swapped = propose(&mut pool, m, WINDOW);
        assert_eq!(swapped.team[2].1, Duty::Follow);
        assert_eq!(swapped.team[3].1, Duty::Open(initiate::Plan::Direct));
    }

    #[test]
    fn alternate_trio_requires_replacement_protection() {
        let mut pool = risk::Pool::new(1);
        let mut m = fixture();
        m[1].damage = false;
        m[4].damage = true;
        assert_eq!(propose(&mut pool, m, WINDOW).smoke_owner, None);
        m[1].can_protect = true;
        let p = propose(&mut pool, m, WINDOW);
        assert_eq!(p.team[1].1, Duty::Protect);
        assert_eq!(p.team[4].1, Duty::Damage);
    }

    #[test]
    fn missing_or_late_follow_up_and_real_danger_cancel_the_proposal() {
        let mut pool = risk::Pool::new(1);
        let mut m = fixture();
        for time in [None, Some(5001)] {
            m[1].ready_ms = time;
            assert_eq!(propose(&mut pool, m, WINDOW).smoke_owner, None);
        }
        m[1].ready_ms = Some(5000);
        assert!(propose(&mut pool, m, WINDOW).smoke_owner.is_some());
        m[3].smoke = false;
        assert_eq!(propose(&mut pool, m, WINDOW).smoke_owner, None);
        m[3].smoke = true;
        m[2].recovering = true;
        let p = propose(&mut pool, m, WINDOW);
        assert_eq!(p.smoke_owner, None);
        assert_eq!(p.team[2].1, Duty::Retreat);
        m[2].recovering = false;
        m[2].situation.threat.allies = 0;
        m[2].situation.threat.enemies = 2;
        assert_eq!(propose(&mut pool, m, WINDOW).team[2].1, Duty::Retreat);
    }

    #[test]
    #[should_panic(expected = "duplicate player")]
    fn never_assign_two_positions_to_one_player() {
        let mut m = fixture();
        m[1].player = m[3].player;
        propose(&mut risk::Pool::new(1), m, WINDOW);
    }

    #[test]
    fn keep_protection_and_prefer_the_lower_opportunity_cost() {
        let mut pool = risk::Pool::new(1);
        let mut m = fixture();
        m[4].damage = true;
        m[1].can_protect = true;
        m[1].cost = 100;
        assert_eq!(propose(&mut pool, m, WINDOW).team[1].1, Duty::Protect);
        m[4].cost = 101;
        assert_eq!(propose(&mut pool, m, WINDOW).team[4].1, Duty::Protect);
        m[0].recovering = true;
        let p = propose(&mut pool, m, WINDOW);
        assert_eq!(p.reason, "protect_core");
        assert_eq!(p.smoke_owner, None);
    }

    #[test]
    fn no_initiation_without_vision_or_while_defending() {
        let mut pool = risk::Pool::new(1);
        let p = propose(&mut pool, fixture(), Window { target_visible: false, ..WINDOW });
        assert_eq!(p.reason, "lost_target");
        assert_eq!(p.smoke_owner, None);
        let p = propose(&mut pool, fixture(), Window { base_alarm: true, ..WINDOW });
        assert_eq!(p.reason, "request_defense");
        assert!(p.team.iter().all(|(_, duty)| *duty == Duty::ReassessDefense));
        assert_eq!(p.smoke_owner, None);
    }
}
