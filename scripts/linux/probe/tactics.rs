//! Fixed Axe/Bane experiment, build 27523821. Times relative to scoring, in game ms.
//! Only the estimated Brain Sap hit is valued. A tie favors the earlier attempt.
use std::io::{self, BufRead};

pub const BUILD: &str = "27523821";
const CALL: u32 = 400;
const CONTROL: u32 = 2000;
const FOLLOW: u32 = 700;
const DAMAGE: u32 = 90;
pub const WAIT: u32 = 1200;

#[derive(Debug, PartialEq)]
struct Attack {
    hit: u32,
    end: u32,
    damage: u32,
    score: i32,
}

fn attack(wait: u32, ready: u32) -> Attack {
    let call = wait + CALL;
    let end = call + CONTROL;
    let hit = ready.max(call).saturating_add(FOLLOW);
    let valid = hit < end;
    Attack { hit, end, damage: if valid { DAMAGE } else { 0 }, score: if valid { 1 } else { -1 } }
}

// This code sees neither the trial number nor subsequent receipts.
pub fn decide(ready: u32, can_wait: bool) -> (&'static str, String) {
    let now = attack(0, ready);
    let later = attack(WAIT, ready);
    let mut best = (0, "stop");
    if now.score > best.0 { best = (now.score, "blink"); }
    if can_wait && later.score > best.0 { best = (later.score, "hold"); }
    let action = best.1;
    let deferred = if can_wait {
        format!("{} {} {} {}", later.hit, later.end, later.damage, later.score)
    } else {
        "- - - -".to_owned()
    };
    let trace = format!("v1 {ready} {} {} {} {} {} {deferred} 0 {action}",
        can_wait as u8, now.hit, now.end, now.damage, now.score);
    (action, trace)
}

pub fn replay() -> io::Result<()> {
    let bad = || io::Error::new(io::ErrorKind::InvalidInput, "expected ready_ms 0|1");
    for line in io::stdin().lock().lines() {
        let line = line?;
        let mut fields = line.split_whitespace();
        let ready = fields.next().ok_or_else(bad)?.parse::<u32>().map_err(|_| bad())?;
        let can_wait = match fields.next() { Some("1") => true, Some("0") => false, _ => return Err(bad()) };
        if fields.next().is_some() { return Err(bad()); }
        println!("{}", decide(ready, can_wait).1);
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn strict_endpoints_and_wait_limit() {
        for (ms, decision) in [(0, "blink"), (1699, "blink"), (1700, "hold"),
                               (2899, "hold"), (2900, "stop"), (u32::MAX, "stop")] {
            assert_eq!(decide(ms, true).0, decision);
        }
        assert_eq!(decide(1700, false).0, "stop");
        assert_eq!(decide(1100, false).0, "blink");
        assert_eq!(attack(0, 1700).damage, 0);
        assert_eq!(attack(WAIT, 1700).damage, 90);
    }
}
