//! Build 27523821. Frozen before the walking trials. Distances in map units,
//! time in game milliseconds. No trial id, destination or future observations.
use super::tactics::WAIT;
use std::io::{self, BufRead};

// Immediate arms of the four earlier triplets, cases 1/2/5, in document order.
// (snapshot -> taunt, control duration, ready & controlled -> damage, damage taken)
pub(super) const SAMPLES: [(i32, i32, i32, i32); 12] = [
    (533,2100,400,53), (500,2133,533,50), (400,2100,450,51),
    (467,2100,533,57), (500,2133,467,61), (433,2134,317,50),
    (567,2133,666,52), (600,2100,367,52), (500,2133,517,44),
    (533,2100,434,43), (467,2100,433,52), (400,2100,350,49),
];

#[derive(Clone, Copy)]
pub struct Sight {
    pub(super) span: i32,
    pub(super) before: i32,
    pub(super) distance: i32,
    pub(super) range: i32,
}

impl Sight {
    pub fn parse<'a>(parts: &mut impl Iterator<Item=&'a str>) -> Option<Self> {
        let mut field = || parts.next()?.parse::<i32>().ok();
        let s = Sight { span: field()?, before: field()?, distance: field()?, range: field()? };
        ((200..=500).contains(&s.span) && (1..=2000).contains(&s.range)
            && (0..=s.range).contains(&s.distance) && (0..=3000).contains(&s.before)).then_some(s)
    }

    // Only extrapolate increasing range. Assume the taunt arrests escape at impact.
    fn evaluate(self, ready: i32, age: i32, wait: i32, damage: i32) -> (i32, i32) {
        let mut hits = 0;
        let mut sum = 0;
        for (onset, duration, lag, cost) in SAMPLES {
            let lock = wait + onset;
            let growth = (self.distance - self.before).max(0) * (age + lock);
            let reachable = growth <= (self.range - self.distance) * self.span;
            let timely = ready.max(lock) + lag < lock + duration;
            if reachable && timely {
                hits += 1;
                sum += damage;
            }
            // Charge the full engagement cost even when follow-up fails.
            sum -= cost;
        }
        (hits, sum)
    }

    pub fn decide(self, ready: u32, age: u32, can_wait: bool, damage: i32) -> (&'static str, String) {
        let (hits, now) = self.evaluate(ready as i32, age as i32, 0, damage);
        let (later_hits, later) = self.evaluate(ready as i32, age as i32, WAIT as i32, damage);
        let action = if can_wait && later > now && later > 0 { "hold" }
            else if now > 0 { "blink" } else { "stop" };
        let deferred = if can_wait { format!("{later_hits} {later}") } else { "- -".into() };
        let trace = format!("{ready} {age} {} {} {} {} {} {hits} {now} {deferred} {action}",
                            can_wait as u8, self.span, self.before, self.distance, self.range);
        (action, trace)
    }
}

pub fn replay(damage: i32) -> io::Result<()> {
    let bad = || io::Error::new(io::ErrorKind::InvalidInput, "invalid motion input");
    for line in io::stdin().lock().lines() {
        let line = line?;
        let mut parts = line.split_whitespace();
        let mut field = || parts.next().ok_or_else(bad)?.parse::<u32>().map_err(|_| bad());
        let (ready, age, allow) = (field()?, field()?, field()?);
        let sight = Sight::parse(&mut parts).ok_or_else(bad)?;
        if ready > 60000 || age > 500 || allow > 1 || parts.next().is_some() { return Err(bad()); }
        println!("{}", sight.decide(ready, age, allow == 1, damage).1);
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::facts::FIXTURE;
    fn sight(before: i32) -> Sight {
        Sight { span: 300, before, distance: 390, range: 625 }
    }

    #[test]
    fn motion_and_cost_change_choice_without_case_numbers() {
        assert_eq!(sight(390).decide(2250, 0, true, FIXTURE.damage).0, "hold");
        assert_eq!(sight(300).decide(2250, 0, true, FIXTURE.damage).0, "stop");
        assert_eq!(sight(300).decide(1800, 0, true, FIXTURE.damage).0, "blink");
        assert_eq!(sight(390).decide(3750, 0, true, FIXTURE.damage).0, "stop");
        assert_eq!(sight(390).decide(2250, 0, false, FIXTURE.damage).0, "stop");
        assert_eq!(sight(300).decide(1800, 500, true, FIXTURE.damage).0, "stop");
    }

    #[test]
    fn bad_sight_rejected() {
        for bad in ["0 300 390 625", "300 300 700 625", "300 300 390 0", "300 x 390 625"] {
            assert!(Sight::parse(&mut bad.split_whitespace()).is_none());
        }
    }
}
