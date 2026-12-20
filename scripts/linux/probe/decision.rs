//! Fixed Axe/Lycan experiment. The policy has no access to fault scheduling.
mod http;
use std::io;
use std::net::TcpListener;
use std::time::Duration;
use std::{env, process, thread};

#[derive(Debug)]
struct Observation {
    seq: u32,
    plan: u32,
    distance: u32,
    blink: bool,
    call: bool,
    danger: bool,
}

impl Observation {
    // Only the compact v1 array emitted by decision.lua. No general JSON parser.
    fn parse(body: &[u8], run: &str) -> Option<Self> {
        let text = std::str::from_utf8(body).ok()?;
        let prefix = format!("[1,\"{run}\",2,2,");
        let fields = text.strip_prefix(&prefix)?.strip_suffix(']')?;
        let mut nums = fields.split(',').map(|s| {
            let n = s.parse::<u32>().ok()?;
            (s == n.to_string()).then_some(n)
        });
        let seq = nums.next()??;
        let plan = nums.next()??;
        if seq == 0 || plan == 0 || nums.next()?? != 6 {
            return None;
        }
        let distance = nums.next()??;
        let mut flag = || match nums.next()?? {
            0 => Some(false),
            1 => Some(true),
            _ => None,
        };
        let data = Self { seq, plan, distance, blink: flag()?, call: flag()?, danger: flag()? };
        nums.next().is_none().then_some(data)
    }

    fn decide(&self) -> &'static str {
        if self.danger {
            "retreat"
        } else if self.blink && self.call && (600..=1050).contains(&self.distance) {
            "initiate"
        } else {
            "hold"
        }
    }
}

fn main() -> io::Result<()> {
    let run = env::args().nth(1).expect("run identifier");
    let listener = TcpListener::bind("127.0.0.1:4101")?;
    println!("ready {run} {}", process::id());
    for connection in listener.incoming() {
        let stream = connection?;
        let Some(obs) = http::read(&stream).ok().and_then(|b| Observation::parse(&b, &run)) else {
            eprintln!("invalid request");
            continue;
        };
        let seq = obs.seq;
        let plan = obs.plan;
        let intent = obs.decide();
        println!("request {seq} {plan} {} {intent}", obs.distance);
        if seq == 7 {
            // Close the accepted socket without a response. The launcher restarts once.
            println!("disconnect {seq}");
            process::exit(75);
        }
        // Delay writes independently so a newer decision can overtake an older one.
        let delay = match seq {
            2 => 350,
            3 | 6 => 70,
            _ => 0,
        };
        let body = format!("[1,\"{run}\",2,2,{seq},{plan},6,\"{intent}\",150]");
        thread::spawn(move || {
            thread::sleep(Duration::from_millis(delay));
            match http::reply(stream, body.as_bytes()) {
                Ok(()) => println!("reply {seq} {plan} {intent} {delay}"),
                Err(e) => eprintln!("write {seq} failed: {e}"),
            }
        });
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn policy_uses_state_not_sequence() {
        let mut o = Observation::parse(br#"[1,"run",2,2,7,5,6,800,1,1,0]"#, "run").unwrap();
        assert_eq!(o.decide(), "initiate");
        o.distance = 1201;
        assert_eq!(o.decide(), "hold");
        o.distance = 800;
        o.call = false;
        assert_eq!(o.decide(), "hold");
        o.danger = true;
        assert_eq!(o.decide(), "retreat");
    }

    #[test]
    fn rejects_foreign_and_malformed_observations() {
        for bad in ["[1,\"other\",2,2,1,1,6,800,1,1,0]", "[1,\"run\",2,2,1,1,6,800,1,1,2]",
                    "[1,\"run\",2,2,1,1,6,800,1,1,0,0]", "[]"] {
            assert!(Observation::parse(bad.as_bytes(), "run").is_none());
        }
    }
}
