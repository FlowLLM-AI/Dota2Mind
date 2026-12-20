use super::tasks::{combat, farm, initiate, retreat, risk::{Pool, Risk, Threat}, Situation};

pub struct Decision {
    pub reply: String,
    pub risk: Option<Risk>,
}

pub fn choose(pool: &mut Pool, run: &str, row: &str) -> Option<Decision> {
    let mut iter = row.split_ascii_whitespace();
    if iter.next()? != run { return None; }
    let life = iter.next()?.parse::<u32>().ok()?;
    let seq = iter.next()?.parse::<u32>().ok()?;
    let mut v = [0i32; 26];
    for x in &mut v { *x = iter.next()?.parse().ok()?; }
    let mut flag = || match iter.next()? {
        "0" => Some(false),
        "1" => Some(true),
        _ => None,
    };
    let (wave, recently_exposed) = match v[12] {
        2 => (false, false),
        3 => (flag()?, false),
        4 => (flag()?, flag()?),
        _ => return None,
    };
    // full-T0pnEB21 #6782 reported 2521/2520 at 100%. Accept only that
    // one-point discrepancy, including when replaying an archived observation.
    if v[0] == 100 && v[14] > 0 && v[13].checked_sub(v[14]) == Some(1) {
        v[13] = v[14];
    }
    if iter.next().is_some() || seq == 0 || life == 0
        || v.iter().enumerate().any(|(i,x)| !(if i == 15 {-5000} else {0}..=1_000_000).contains(x))
        || v[0] > 100 || v[1] > 255 || v[2] > 255 || v[13] == 0 || v[13] > v[14]
        || v[18] > v[17] || v[20] > 1 || v[3..12].iter().chain(&v[23..]).any(|&n| n > 1)
    { return None; }
    let [hp, enemies, allies, recover, tower, blade, call, hunger, last, fight, creep, push,
         _, health, max_hp, _, distance, dps, focus, recent_loss, isolated, target_hp,
         damage, grave, mail, blink] = v.map(|x| x as u32);
    let s = Situation {
        health_pct: hp, isolated: isolated == 1,
        threat: Threat { hp: health, max_hp, armor10: v[15], distance,
            dps, focus, recent_loss, enemies, allies },
    };
    let mut risk = None;
    let action = if let Some(plan) = retreat::emergency(hp, recover == 1, tower == 1) {
        match plan {
            retreat::Emergency::Recover => "heal",
            retreat::Emergency::LeaveTower => "back",
        }
    } else if blade == 1 && damage > 0 &&
        combat::hit(target_hp, combat::Spell::Blade(damage), grave == 1).executed {
        "blade"
    } else {
        let assessment = retreat::assess(pool, s, recently_exposed);
        risk = assessment.risk;
        let control = initiate::Control {
            in_range: call == 1, can_close: blink == 1, min_entry_hp: 68,
        };
        if mail == 1 && (focus > 0 || recent_loss > 0 || control.in_range) && hp >= 35 {
            "mail"
        } else if assessment.withdraw {
            "back"
        } else if let Some(plan) = initiate::choose(s, control) {
            match plan {
                initiate::Plan::Direct => "call",
                initiate::Plan::CloseThenControl => "blink",
            }
        } else {
            // The hero owns cross-task priority. Only a last hit outranks harassment.
            let offers = farm::Opportunities {
                last_hit: last == 1, creep: creep == 1, building: push == 1, wave,
            };
            match farm::choose(s, offers) {
                farm::Plan::LastHit => "last",
                _ if hunger == 1 => "hunger",
                _ if fight == 1 && allies > 0 && hp >= 50 => "fight",
                farm::Plan::Clear => "farm",
                farm::Plan::ApproachWave => "wave",
                farm::Plan::Regroup => "group",
                farm::Plan::Push => "push",
                farm::Plan::Lane => "lane",
            }
        }
    };
    Some(Decision { reply: format!("{run} {life} {seq} {action}"), risk })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn pick(row: &str) -> String {
        let mut pool = Pool::new(1);
        let d = choose(&mut pool, "test", &format!("test 1 10 {row}")).unwrap();
        d.reply.split_whitespace().last().unwrap().into()
    }

    #[test]
    fn tolerate_one_extra_hit_point_at_full_health_only() {
        let row = "100 0 1 0 0 0 0 0 0 0 0 0 2 2521 2520 129 1200 0 0 95 0 0 0 0 0 0";
        assert_eq!(pick(row), "lane");
        let mut pool = Pool::new(1);
        for bad in [row.replace("2521", "2522"), row.replace("100 ", "99 "),
                    row.replace("2521 2520", "1 0"), row.replace("2521 2520", "0 0")] {
            assert!(choose(&mut pool, "test", &format!("test 10 6782 {bad}")).is_none());
        }
    }

    #[test]
    fn refuse_solo_dive_and_preserve_recovery() {
        assert_eq!(pick("99 1 0 0 0 0 1 1 0 1 0 0 2 990 1000 0 200 40 0 0 1 500 0 0 0 0"), "back");
        assert_eq!(pick("99 0 0 0 0 0 0 0 0 0 1 0 2 990 1000 0 1200 0 0 0 1 0 0 0 0 0"), "group");
        assert_eq!(pick("71 0 0 1 0 0 0 0 0 0 1 0 2 710 1000 0 1200 0 0 0 0 0 0 0 0 0"), "heal");
        assert_eq!(pick("99 1 1 0 1 0 0 0 0 0 0 0 2 990 1000 0 700 40 0 0 0 500 0 0 0 1"), "back");
    }

    #[test]
    fn compare_engagements_and_check_the_actual_threshold() {
        assert_eq!(pick("99 1 1 0 0 0 0 0 0 0 0 0 2 990 1000 0 700 40 0 0 0 500 0 0 0 1"), "blink");
        assert_eq!(pick("99 1 1 0 0 0 0 0 0 1 0 0 2 990 1000 0 200 40 40 0 0 500 0 0 1 0"), "mail");
        assert_eq!(pick("70 1 1 0 0 1 0 0 1 1 1 0 2 700 1000 0 150 40 40 0 0 275 275 1 0 0"), "blade");
        assert_eq!(pick("70 1 1 0 0 1 0 0 1 1 1 0 2 700 1000 0 150 40 40 0 0 276 275 1 0 0"), "last");
        assert_eq!(pick("70 1 1 0 0 0 0 0 1 1 1 0 2 700 1000 0 150 350 350 0 0 276 275 1 0 0"), "back");
    }

    #[test]
    fn wave_requires_a_safe_window_and_cannot_override_danger() {
        assert_eq!(pick("80 0 0 0 0 0 0 0 0 0 1 0 3 800 1000 0 1200 0 0 0 1 0 0 0 0 0 1"), "farm");
        assert_eq!(pick("80 0 0 0 0 0 0 0 0 0 0 0 3 800 1000 0 1200 0 0 0 1 0 0 0 0 0 1"), "wave");
        assert_eq!(pick("80 0 0 0 0 0 0 0 0 0 1 0 3 800 1000 0 1200 0 0 0 1 0 0 0 0 0 0"), "group");
        assert_eq!(pick("80 0 0 0 0 0 0 0 0 0 1 0 3 800 1000 0 1200 0 0 5 1 0 0 0 0 0 1"), "group");
        assert_eq!(pick("80 1 0 0 0 0 0 0 0 0 1 0 3 800 1000 0 850 40 0 0 1 0 0 0 0 0 1"), "back");
        assert_eq!(pick("80 0 0 0 1 0 0 0 0 0 1 0 3 800 1000 0 1200 0 0 0 1 0 0 0 0 0 1"), "back");
    }

    #[test]
    fn retreat_persists_across_lost_sight_but_respects_support_and_defense() {
        let clear = "100 0 0 0 0 0 0 0 1 0 1 0 4 1000 1000 0 1200 0 0 0 1 0 0 0 0 0 1 1";
        assert_eq!(pick(clear), "back");
        assert_eq!(pick("99 1 1 0 0 0 0 0 0 0 0 0 4 990 1000 0 700 40 0 0 0 500 0 0 0 1 0 1"), "blink");
        assert_eq!(pick("99 2 1 0 0 0 0 0 0 0 0 0 4 990 1000 0 700 40 0 0 0 500 0 0 0 1 0 1"), "back");
        assert_eq!(pick(&clear.replace("100 0 0", "100 0 1")), "back");
        assert_eq!(pick(&clear.replace("100 0 0", "100 0 2")), "last");
        assert_eq!(pick(&clear.replace("0 0 1 1", "0 0 1 0")), "last");
        assert_eq!(pick("30 1 0 1 0 0 0 0 0 0 0 0 4 300 1000 0 150 100 100 90 1 0 0 0 1 0 0 1"), "heal");
        assert_eq!(pick("90 1 0 0 0 0 1 0 0 0 0 0 4 900 1000 0 150 100 100 90 1 0 0 0 1 0 0 1"), "mail");
        assert_eq!(pick("90 1 0 0 0 1 0 0 0 0 0 0 4 900 1000 0 150 100 100 90 1 120 275 0 1 0 0 1"), "blade");
        let mut pool = Pool::new(1);
        for tail in ["", "0", "1 2", "2 0", "1 0 1"] {
            let row = format!("test 1 1 {} {tail}", clear.strip_suffix(" 1 1").unwrap());
            assert!(choose(&mut pool, "test", &row).is_none());
        }
    }

    #[test]
    fn reject_bad_version_and_impossible_focus() {
        let mut pool = Pool::new(2);
        let row = "test 1 10 99 1 1 0 0 0 0 0 0 0 0 0 2 990 1000 -50 700 40 0 0 0 500 0 0 0 1";
        assert!(choose(&mut pool, "test", row).is_some());
        for bad in [row.replace("2 990", "3 990"), row.replace("40 0", "40 70"),
                    row.replace("1000", "0"), row.replace("-50", "-9999"), format!("{row} 1")] {
            assert!(choose(&mut pool, "test", &bad).is_none());
        }
    }
}
