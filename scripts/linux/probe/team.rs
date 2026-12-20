//! One loopback endpoint per match, one fixed state owner per team.
mod http;
use std::io;
use std::net::{TcpListener, TcpStream};
use std::sync::mpsc::sync_channel;
use std::{env, thread};

#[derive(Clone, Copy)]
struct Sample {
    team: i64,
    id: i64,
    seq: i64,
    ms: i64,
    alive: bool,
    x: i64,
    y: i64,
}

fn parse(body: &[u8], run: &str) -> Option<Sample> {
    let text = std::str::from_utf8(body).ok()?;
    let data = text.strip_prefix(&format!("[1,\"{run}\","))?.strip_suffix(']')?;
    let mut fields = data.split(',');
    let mut number = || fields.next()?.parse::<i64>().ok();
    let s = Sample {
        team: number()?, id: number()?, seq: number()?, ms: number()?,
        alive: match number()? { 1 => true, 0 => false, _ => return None },
        x: number()?, y: number()?,
    };
    if fields.next().is_some() || !(0..10).contains(&s.id) || s.team != 2 + s.id / 5
        || s.seq <= 0 || s.ms < 0 || !(-20000..=20000).contains(&s.x)
        || !(-20000..=20000).contains(&s.y) {
        return None;
    }
    Some(s)
}

#[derive(Clone, Copy)]
struct Plan {
    rev: i64,
    issued: i64,
    oldest: i64,
    mask: i64,
    anchor: i64,
    x: i64,
    y: i64,
}

#[derive(Default)]
struct Team {
    slots: [Option<Sample>; 5],
    plan: Option<Plan>,
}

impl Team {
    fn update(&mut self, s: Sample) -> Option<Plan> {
        let slot = &mut self.slots[(s.id % 5) as usize];
        if let Some(prev) = slot {
            if s.seq <= prev.seq || s.ms < prev.ms {
                return None;
            }
        }
        *slot = Some(s);
        if let Some(p) = self.plan {
            if s.ms - p.issued < 200 {
                return Some(p);
            }
        }
        let issued = self.slots.iter().flatten().map(|u| u.ms).max()?;
        let mut p = Plan {
            rev: self.plan.map_or(1, |old| old.rev + 1),
            issued, oldest: issued, mask: 0, anchor: -1, x: 0, y: 0,
        };
        let eligible = self.slots.iter().flatten().filter(|u| u.alive && issued - u.ms <= 250);
        // Choose the living ally whose location minimizes total squared distance.
        // The player ID breaks ties regardless of the network arrival order.
        let mut best = (i64::MAX, i64::MAX);
        for candidate in eligible.clone() {
            p.oldest = p.oldest.min(candidate.ms);
            p.mask |= 1 << candidate.id;
            let score = eligible.clone().map(|u| {
                (u.x - candidate.x).pow(2) + (u.y - candidate.y).pow(2)
            }).sum::<i64>();
            if (score, candidate.id) < best {
                best = (score, candidate.id);
                p.anchor = candidate.id;
                p.x = candidate.x;
                p.y = candidate.y;
            }
        }
        self.plan = Some(p);
        Some(p)
    }
}

fn main() -> io::Result<()> {
    let run = env::args().nth(1).expect("run identifier");
    let listener = TcpListener::bind("127.0.0.1:4101")?;
    let mut teams = Vec::new();
    for team in [2, 3] {
        let (tx, rx) = sync_channel::<(Sample, TcpStream)>(5);
        teams.push(tx);
        let run = run.clone();
        thread::spawn(move || {
            let mut state = Team::default();
            for (s, stream) in rx {
                let Some(p) = state.update(s) else {
                    eprintln!("stale {} {}", s.id, s.seq);
                    continue;
                };
                println!("apply {team} {} {} {}", s.id, s.seq, p.rev);
                let body = format!("[1,\"{run}\",{team},{},{},{},{},{},{},{},{},{}]",
                    s.id, s.seq, p.rev, p.issued, p.oldest, p.mask, p.anchor, p.x, p.y);
                if let Err(err) = http::reply(stream, body.as_bytes()) {
                    eprintln!("reply failed: {err}");
                }
            }
        });
    }
    println!("ready {run}");
    for connection in listener.incoming() {
        let stream = connection?;
        let Some(s) = http::read(&stream).ok().and_then(|body| parse(&body, &run)) else {
            eprintln!("invalid observation");
            continue;
        };
        if teams[(s.team - 2) as usize].try_send((s, stream)).is_err() {
            eprintln!("queue unavailable {}", s.team);
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sample(id: i64, seq: i64, ms: i64, x: i64, alive: bool) -> Sample {
        Sample { team: 2, id, seq, ms, alive, x, y: 0 }
    }

    #[test]
    fn membership_and_expiry() {
        let mut team = Team::default();
        let a = sample(0, 1, 0, 0, true);
        assert_eq!(team.update(a).unwrap().mask, 1);
        assert!(team.update(a).is_none());
        let b = sample(1, 1, 199, 100, true);
        assert_eq!(team.update(b).unwrap().rev, 1);
        let p = team.update(sample(2, 1, 200, 200, true)).unwrap();
        assert_eq!((p.rev, p.mask, p.anchor, p.x), (2, 7, 1, 100));
        let p = team.update(sample(2, 2, 400, 0, false)).unwrap();
        assert_eq!((p.mask, p.anchor), (2, 1));
        let p = team.update(sample(2, 3, 600, 0, false)).unwrap();
        assert_eq!((p.mask, p.anchor), (0, -1));
    }

    #[test]
    fn tie_and_wrong_side() {
        let mut team = Team::default();
        team.update(sample(3, 1, 0, -100, true)).unwrap();
        let p = team.update(sample(1, 1, 250, 100, true)).unwrap();
        assert_eq!((p.mask, p.anchor), (10, 1));
        let msg = br#"[1,"run",3,5,1,20,1,0,0]"#;
        assert!(parse(msg, "run").is_some());
        assert!(parse(msg, "other").is_none());
        assert!(parse(br#"[1,"run",2,5,1,20,1,0,0]"#, "run").is_none());
    }
}
