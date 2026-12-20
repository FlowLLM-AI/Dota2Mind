//! One stateless decision per visible observation. Same function live and offline.
#[path = "../../../scripts/linux/probe/http.rs"]
mod http;
#[allow(dead_code)]
#[path = "../../combat/src/lib.rs"]
mod combat;
mod policy;
mod risk;
use std::time::Instant;
use std::io::{self, BufRead, Write};
use std::thread;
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

fn available() -> u32 {
    thread::available_parallelism()
        .map(|n| n.get() as u32)
        .unwrap_or(1)
}

fn budget(arg: &str, available: u32) -> io::Result<u32> {
    let available = available.min(risk::MAX_THREADS);
    if arg == "auto" {
        return Ok(available);
    }
    arg.parse::<u32>().ok().filter(|&n| (1..=available).contains(&n))
        .ok_or_else(|| io::Error::new(io::ErrorKind::InvalidInput,
            format!("expected auto or 1..={available} available CPUs")))
}

fn replay_one(run: &str, row: &str, pool: &mut risk::Pool, scores: bool) -> io::Result<String> {
    let start = Instant::now();
    if let Some(d) = policy::choose(pool, run, row) {
        let ns = start.elapsed().as_nanos();
        if scores {
            let r = d.risk.unwrap_or_default();
            return Ok(format!("{} {} {} {} {ns}", d.reply, d.risk.is_some() as u8, r.hold, r.leave));
        }
        return Ok(d.reply);
    }
    // V1 recordings remain reproducible, never accepted on the live endpoint.
    decide(run, row).ok_or_else(|| io::Error::new(io::ErrorKind::InvalidData, "invalid observation"))
}

// A replay has many independent observations. Divide those among CPUs instead
// of waking the whole machine for each row. Restore input order before writing.
fn replay_batch(run: &str, rows: &[String], threads: u32) -> io::Result<Vec<String>> {
    use std::sync::atomic::{AtomicUsize, Ordering};
    let cursor = AtomicUsize::new(0);
    let mut replies = vec![String::new(); rows.len()];
    let worker = || -> io::Result<Vec<(usize, String)>> {
        let mut local = risk::Pool::new(1);
        let mut out = Vec::new();
        loop {
            let i = cursor.fetch_add(1, Ordering::Relaxed);
            let Some(row) = rows.get(i) else { break };
            out.push((i, replay_one(run, row, &mut local, false)?));
        }
        Ok(out)
    };
    thread::scope(|scope| {
        let mut handles = Vec::new();
        for _ in 1..(threads as usize).min(rows.len()) {
            handles.push(thread::Builder::new().spawn_scoped(scope, &worker)?);
        }
        for (i, s) in worker()? {
            replies[i] = s;
        }
        for handle in handles {
            for (i, s) in handle.join().expect("replay worker failed")? {
                replies[i] = s;
            }
        }
        Ok(replies)
    })
}

fn main() -> io::Result<()> {
    let mut args = std::env::args().skip(1);
    let run = args.next().expect("match id");
    let cpus = available();
    if run == "--cpu-count" {
        println!("{cpus}");
        return Ok(());
    }
    if run == "--auto-threads" {
        println!("{}", budget("auto", cpus)?);
        return Ok(());
    }
    let mode = args.next().unwrap_or_else(|| "--live".into());
    let threads = budget(&args.next().unwrap_or_else(|| "auto".into()), cpus)?;
    if args.next().is_some() || !matches!(mode.as_str(), "--live" | "--replay" | "--scores") {
        return Err(io::Error::new(io::ErrorKind::InvalidInput,
            "usage: axe RUN [--live|--replay|--scores [auto|N]]"));
    }
    if mode == "--replay" {
        let mut input = io::stdin().lock().lines();
        let mut out = io::BufWriter::new(io::stdout().lock());
        loop {
            let rows = input.by_ref().take(16384).collect::<io::Result<Vec<_>>>()?;
            if rows.is_empty() { break; }
            for reply in replay_batch(&run, &rows, threads)? {
                writeln!(out, "{reply}")?;
            }
        }
        return out.flush();
    }

    let mut pool = risk::Pool::new(threads);
    if mode == "--scores" {
        for line in io::stdin().lock().lines() {
            println!("{}", replay_one(&run, &line?, &mut pool, true)?);
        }
        return Ok(());
    }
    let listener = TcpListener::bind("127.0.0.1:4102")?;
    println!("AXE_POOL {run} {threads} {}", risk::CASES);
    for stream in listener.incoming() {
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
    use super::{budget, decide, replay_batch};

    #[test]
    fn cap_matches_available_cpus() {
        for (available, expected) in [(1, 1), (3, 3), (8, 8), (128, 8)] {
            assert_eq!(budget("auto", available).unwrap(), expected);
            assert_eq!(budget("1", available).unwrap(), 1);
            assert!(budget(&(expected + 1).to_string(), available).is_err());
        }
        for invalid in ["0", "-1", "9", "128", "many"] {
            assert!(budget(invalid, 128).is_err());
        }
    }

    #[test]
    fn replay_keeps_order_with_uneven_costs() {
        let mut rows = Vec::new();
        for i in 1..=257 {
            let suffix = if i % 3 == 0 { " 2 870 1000 22 400 50 25 8 0 750 0 0 0 0" } else { "" };
            rows.push(format!("t 1 {i} 87 1 0 0 0 0 0 0 0 1 0 0{suffix}"));
        }
        let expected = replay_batch("t", &rows, 1).unwrap();
        assert_eq!(replay_batch("t", &rows, 8).unwrap(), expected);
        assert!(replay_batch("t", &["bad".to_string()], 8).is_err());
    }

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
