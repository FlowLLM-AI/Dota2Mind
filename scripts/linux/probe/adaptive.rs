//! Re-evaluate visible motion without learning the opponent's scripted destination.
use super::motion::{Sight, SAMPLES};
use std::io::{self, BufRead};

// Ordered as in the previous exit-after-call pairs: V1 then V2, attacks in time order.
// Sum only hits outside Call, including zero-damage exits.
const EXIT: [i32; 24] = [
    0,36,49, 0,49,49, 0,49,49, 45,31,35,
    31,50,52, 48,34,33, 36,49,48, 45,37,46,
];
pub const STEP: u32 = 200;
pub const LIMIT: u32 = 1600;

// Signed radial distance forecast. Brake and reversal share 200 ms of inertia.
// Only a local range check can authorize casting.
fn paths(s: Sight, ms: i32) -> [bool; 3] {
    let inertia = ms.min(STEP as i32);
    let delta = s.distance - s.before;
    // Bane cancels immediately on crossing the range limit. A later reversal
    // cannot restore that plan, even if the endpoint is back in range.
    if s.distance*s.span + delta*inertia > s.range*s.span { return [false; 3]; }
    [ms, inertia, 2*inertia-ms].map(|dt| {
        let predicted = s.distance*s.span + delta*dt;
        predicted.abs() <= s.range*s.span
    })
}

fn hits(s: Sight, ready: i32, age: i32, wait: i32) -> [i32; 3] {
    let mut counts = [0; 3];
    for (onset, duration, lag, _) in SAMPLES {
        let lock = wait+onset;
        if ready.max(lock)+lag < lock+duration {
            for (k, within) in paths(s, age+lock).iter().enumerate() {
                counts[k] += *within as i32;
            }
        }
    }
    counts
}

// Scores in units of 1/72 HP: 3 paths x 12 timing samples x 2.
// Reconsider only if some path could still pay for an engagement within the budget.
pub fn decide(s: Sight, ready: u32, age: u32, elapsed: u32, damage: i32) -> (&'static str, String) {
    let cost = 6*SAMPLES.iter().map(|v| v.3).sum::<i32>() + 3*EXIT.iter().sum::<i32>();
    let now = hits(s, ready as i32, age as i32, 0);
    let net = now.iter().sum::<i32>() * 2 * damage - cost;
    let mut best = -cost;
    for wait in (STEP..=LIMIT.saturating_sub(elapsed)).step_by(STEP as usize) {
        for n in hits(s, ready as i32, age as i32, wait as i32) {
            best = best.max(n * 6 * damage - cost);
        }
    }
    let action = if elapsed > LIMIT { "stop" } else if net > 0 { "blink" }
                 else if best > 0 { "watch" } else { "stop" };
    let [out, brake, reverse] = now;
    (action, format!("{elapsed} {out} {brake} {reverse} {cost} {net} {best} {action}"))
}

pub fn replay(damage: i32) -> io::Result<()> {
    let bad = || io::Error::new(io::ErrorKind::InvalidInput, "invalid V3 input");
    for line in io::stdin().lock().lines() {
        let line = line?;
        let mut fields = line.split_whitespace();
        let mut num = || fields.next().ok_or_else(bad)?.parse::<u32>().map_err(|_| bad());
        let (ready, age, elapsed) = (num()?, num()?, num()?);
        let s = Sight::parse(&mut fields).ok_or_else(bad)?;
        if ready > 60000 || age > 500 || fields.next().is_some() { return Err(bad()); }
        println!("{}", decide(s, ready, age, elapsed, damage).1);
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::facts::FIXTURE;

    fn sight(before: i32, distance: i32) -> Sight {
        Sight { span: 300, before, distance, range: 625 }
    }

    #[test]
    fn identical_start_diverges_only_after_fresh_observation() {
        let first = sight(301,378);
        assert_eq!(decide(first,2350,0,0, FIXTURE.damage).0, "watch");
        assert_eq!(decide(sight(500,500),1450,0,900, FIXTURE.damage).0, "blink");
        assert_eq!(decide(sight(535,616),1450,0,900, FIXTURE.damage).0, "stop");
        assert_eq!(decide(sight(495,430),1450,0,900, FIXTURE.damage).0, "blink");
    }

    #[test]
    fn no_budget_extension() {
        let s = sight(378,378);
        assert_eq!(decide(s,3950,0,0, FIXTURE.damage).0, "stop");
        assert_eq!(decide(s,2350,0,LIMIT, FIXTURE.damage).0, "stop");
        assert_eq!(decide(s,400,0,LIMIT+1, FIXTURE.damage).0, "stop");
        assert_eq!(decide(s,400,0,LIMIT, FIXTURE.damage).0, "blink");
    }

    #[test]
    fn reach_depends_on_direction_and_age() {
        let s = sight(301,378);
        assert_eq!(paths(s,1100), [false,true,true]);
        assert_eq!(decide(s,1780,0,0, FIXTURE.damage).0, "blink");
        assert_ne!(decide(s,1780,500,0, FIXTURE.damage).0, "blink");
    }
}
