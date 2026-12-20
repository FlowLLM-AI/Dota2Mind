//! One stateless decision per visible observation. Same function live and offline.
#[path = "../../../scripts/linux/probe/http.rs"]
mod http;
#[allow(dead_code)]
#[path = "../../combat/src/lib.rs"]
mod combat;
mod policy;
mod risk;
use std::time::Instant;
use std::io::{self, BufRead};
use std::net::TcpListener;

// v1 wire format: run life seq hp_percent threats support recover tower
// blade call hunger last_hit can_fight creep building
fn decide(run: &str, input: &str) -> Option<String> {
    let mut fields = input.split_ascii_whitespace();
    if fields.next()? != run {
        return None;
    }
    let life = fields.next()?.parse::<u32>().ok()?;
    let seq = fields.next()?.parse::<u32>().ok()?;
    let mut values = [0u8; 12];
    for v in &mut values {
        *v = fields.next()?.parse().ok()?;
    }
    let [hp, enemies, allies, recover, tower, blade, call, hunger, last, fight, creep, push] = values;
    if fields.next().is_some() || life == 0 || seq == 0 || hp > 100
        || values[3..].iter().any(|&v| v > 1)
    {
        return None;
    }
    let action = if recover == 1 || hp <= 30 {
        "heal"
    } else if tower == 1 || (enemies > allies.saturating_add(1) && hp < 75) {
        "back"
    } else if blade == 1 {
        "blade"
    } else if call == 1 {
        "call"
    } else if hunger == 1 {
        "hunger"
    } else if last == 1 {
        "last"
    } else if fight == 1 && (hp > 60 || allies >= enemies) {
        "fight"
    } else if creep == 1 {
        "farm"
    } else if push == 1 {
        "push"
    } else {
        "lane"
    };
    Some(format!("{run} {life} {seq} {action}"))
}

fn main() -> io::Result<()> {
    let mut args = std::env::args().skip(1);
    let run = args.next().expect("match id");
    let mode = args.next().unwrap_or_else(|| "--live".into());
    let threads = args.next().map(|v| v.parse::<u32>().expect("thread count"))
        .unwrap_or(if mode == "--live" { 2 } else { 1 });
    if !(1..=4).contains(&threads) || args.next().is_some()
        || !matches!(mode.as_str(), "--live" | "--replay" | "--scores") {
        return Err(io::Error::new(io::ErrorKind::InvalidInput,
            "usage: axe RUN [--live|--replay|--scores [1..4]]"));
    }
    let mut pool = risk::Pool::new(threads);
    if mode != "--live" {
        for line in io::stdin().lock().lines() {
            let row = line?;
            let start = Instant::now();
            if let Some(d) = policy::choose(&mut pool, &run, &row) {
                let ns = start.elapsed().as_nanos();
                if mode == "--scores" {
                    let r = d.risk.unwrap_or_default();
                    println!("{} {} {} {} {ns}", d.reply, d.risk.is_some() as u8, r.hold, r.leave);
                } else {
                    println!("{}", d.reply);
                }
            } else if let Some(reply) = decide(&run, &row) {
                // V1 recordings remain reproducible, never accepted on the live endpoint.
                println!("{reply}");
            } else {
                return Err(io::Error::new(io::ErrorKind::InvalidData, "invalid observation"));
            }
        }
        return Ok(());
    }
    println!("AXE_POOL {run} {threads} {}", risk::CASES);
    for stream in TcpListener::bind("127.0.0.1:4102")?.incoming() {
        let stream = stream?;
        let Ok(body) = http::read(&stream) else { continue };
        let start = Instant::now();
        let decision = std::str::from_utf8(&body).ok()
            .and_then(|s| s.strip_prefix('"')?.strip_suffix('"'))
            .and_then(|s| policy::choose(&mut pool, &run, s));
        if let Some(d) = decision {
            let ns = start.elapsed().as_nanos();
            let r = d.risk.unwrap_or_default();
            println!("AXE_CPU {} {} {} {} {ns}", d.reply, d.risk.is_some() as u8, r.hold, r.leave);
            let _ = http::reply(stream, format!("\"{}\"",d.reply).as_bytes());
        } else {
            let _ = http::reply(stream, b"null");
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::decide;

    fn choice(row: &str) -> String {
        decide("test", &format!("test 3 10 {row}")).unwrap()
    }

    #[test]
    fn retreat_overrides_combat_until_recovered() {
        assert_eq!(choice("30 1 2 0 0 1 1 1 1 1 1 1"), "test 3 10 heal");
        assert_eq!(choice("67 0 0 1 0 0 0 0 0 0 1 1"), "test 3 10 heal");
        assert_eq!(choice("99 1 0 0 1 1 1 1 1 1 1 1"), "test 3 10 back");
        assert_eq!(choice("60 2 0 0 0 0 1 1 1 1 1 1"), "test 3 10 back");
    }

    #[test]
    fn preserve_identity_and_action_priority() {
        assert_eq!(choice("80 1 2 0 0 1 1 1 1 1 1 1"), "test 3 10 blade");
        assert_eq!(choice("80 1 2 0 0 0 1 1 1 1 1 1"), "test 3 10 call");
        assert_eq!(choice("80 1 2 0 0 0 0 1 1 1 1 1"), "test 3 10 hunger");
        assert_eq!(choice("80 1 2 0 0 0 0 0 1 1 1 1"), "test 3 10 last");
        assert_eq!(choice("80 1 2 0 0 0 0 0 0 1 1 1"), "test 3 10 fight");
        assert_eq!(choice("80 1 2 0 0 0 0 0 0 0 1 1"), "test 3 10 farm");
        assert_eq!(choice("80 1 2 0 0 0 0 0 0 0 0 1"), "test 3 10 push");
        assert_eq!(choice("80 1 2 0 0 0 0 0 0 0 0 0"), "test 3 10 lane");
    }

    #[test]
    fn reject_malformed_or_foreign_inputs() {
        let row = "test 1 1 90 0 0 0 0 0 0 0 0 0 0 0";
        assert_eq!(decide("other", row), None);
        for bad in ["test 1", &format!("{row} 0"), &row.replace("90", "101"),
                    &row.replace("90", "-1"), &row.replace("0 0", "2 2")] {
            assert_eq!(decide("test", bad), None);
        }
    }
}
