//! Single-match two-hero experiment. Only one active plan, no shared state across games.
#[path = "../../metadata/metadata.rs"]
mod metadata;
mod facts;
mod dynamic;
mod damage;
#[path = "../../../crates/combat/src/lib.rs"]
mod combat;
mod combo;
mod shadow;
mod observations;
use facts::Mode;
mod http;
mod tactics;
mod motion;
mod adaptive;
use std::{env, io, net::TcpListener, thread, time::Duration};

// Experimental intervention after scoring. All arms use the same observations.
#[derive(Clone, Copy)]
enum Arm { Now, Later, Retreat }

impl Arm {
    fn order(self, held: bool) -> &'static str {
        match self {
            Self::Now => "blink",
            Self::Later if !held => "hold",
            Self::Later => "blink",
            Self::Retreat => "stop",
        }
    }
}

#[derive(Default)]
struct Plan {
    id: u32,
    last: [u32; 3],
    scoring: Option<facts::Facts>,
    arm: Option<Arm>,
    version: Option<u8>,
    experiment: bool,
    watch: Option<(u32, u32)>,
    sight: Option<motion::Sight>,
    support: bool,
    eta: Option<(u32, u32)>,
    held: Option<u32>,
    started: bool,
    hit: bool,
    issued: bool,
    revoked: bool,
}

impl Plan {
    fn handle(&mut self, body: &str, run: &str) -> Option<(String, u64)> {
        let prefix = format!("[1,\"{run}\",2,");
        let fields = body.strip_prefix(&prefix)?.strip_suffix(']')?;
        let mut parts = fields.split(',');
        let player = parts.next()?.parse::<usize>().ok()?;
        let seq = parts.next()?.parse::<u32>().ok()?;
        let id = parts.next()?.parse::<u32>().ok()?;
        if parts.next()? != "6" { return None; }
        let event = parts.next()?.strip_prefix('"')?.strip_suffix('"')?;
        let header = format!("{prefix}{player},{seq},{id},6,");
        let observation = if self.scoring.is_some() && event == "ready" {
            let time = parts.next()?.parse::<u32>().ok()?;
            let cd = parts.next()?.parse::<u32>().ok()?;
            if cd > 60000 || (player == 2 && cd != 0) { return None; }
            Some((time, cd))
        } else { None };
        let sight = if self.version.is_some() && player == 1 && observation.is_some() {
            Some(motion::Sight::parse(&mut parts)?)
        } else { None };
        let rounds = if self.experiment { 7 } else if self.version.is_some() { 6 } else if self.arm.is_some() { 5 } else { 3 };
        if !(1..=2).contains(&player) || !(1..=rounds).contains(&id)
            || id < self.id || id > self.id + 1 || seq <= self.last[player]
            || !body.starts_with(&header) || parts.next().is_some() { return None; }
        match (player, event) {
            (1, "ready" | "check" | "status" | "cooldown") |
            (2, "ready" | "hit" | "status") | (_, "cancel") => (),
            _ => return None,
        }
        if id != self.id {
            if event != "ready" { return None; }
            *self = Plan { id, last: self.last, scoring: self.scoring, arm: self.arm, version: self.version, experiment: self.experiment, ..Plan::default() };
        }
        self.last[player] = seq;
        if event == "cancel" { self.revoked = true; }
        let action = if self.revoked {
            "stop"
        } else {
            match (player, event) {
                (1, "ready") if self.scoring.is_some() => {
                    if observation?.0 >= self.eta.unwrap_or_default().0 {
                        self.eta = observation;
                        self.sight = sight;
                    }
                    "wait"
                }
                (2, "ready") if self.scoring.is_some() => {
                    let (now, _) = observation?;
                    match self.eta {
                        Some((sample, cd)) if !self.started && sample <= now && now - sample <= 500
                            && self.held.map_or(true, |t| sample > t && now - t >= tactics::WAIT)
                            && self.watch.map_or(true, |(_, t)| sample > t && now - t >= adaptive::STEP) => {
                            let ready = cd.saturating_sub(now - sample);
                            let facts = self.scoring?;
                            let (action, trace) = tactics::decide(ready, self.held.is_none(), facts);
                            println!("score {id} {seq} {now} {sample} {cd} {trace}");
                            let action = if let Some(version) = self.version {
                                let (v2, detail) = self.sight?.decide(ready, now-sample, self.held.is_none(), facts.damage);
                                println!("motion {id} {seq} {detail}");
                                if self.experiment {
                                    let elapsed = self.watch.map_or(0, |(start, _)| now-start);
                                    let (v3, trace) = adaptive::decide(self.sight?, ready, now-sample, elapsed, facts.damage);
                                    println!("adaptive {id} {seq} {trace}");
                                    if version == 3 { v3 } else { v2 }
                                } else if version == 2 { v2 } else { action }
                            } else {
                                self.arm.map_or(action, |a| a.order(self.held.is_some()))
                            };
                            match action {
                                "blink" => self.started = true,
                                "hold" => self.held = Some(now),
                                "watch" => self.watch = Some((self.watch.map_or(now, |v| v.0), now)),
                                _ => self.revoked = true,
                            }
                            action
                        }
                        _ => "wait",
                    }
                }
                (1, "ready") => { self.support = true; "wait" }
                (2, "ready") if self.support && !self.started => { self.started = true; "blink" }
                (2, "hit") if self.started => { self.hit = true; "ack" }
                (1, "check") if self.hit && !self.issued => { self.issued = true; "follow" }
                (1, "cooldown") if self.issued => "ack",
                (_, "status") if self.issued => "issued",
                _ => "wait",
            }
        };
        // Inject transport delay only after making the decision.
        let delay = if self.scoring.is_none() && id > 1 && action == "follow" { 105 } else { 0 };
        println!("decision {id} {player} {seq} \"{event}\" {action} {delay}");
        Some((format!("{header}\"{action}\",150]"), delay))
    }
}

fn main() -> io::Result<()> {
    let run = env::args().nth(1).expect("run identifier");
    if run == "--shadow-live" { return shadow::serve(&facts::verified_table(&Mode::Live)?); }
    let live: Option<observations::Estimate> = match env::args().nth(2).as_deref() {
        Some("--dynamic-live") => Some(dynamic::estimate),
        Some("--combo-live") => Some(combo::estimate),
        Some("--damage-live") => Some(damage::estimate),
        _ => None,
    };
    if let Some(estimate) = live {
        return observations::serve(&facts::verified_table(&Mode::Live)?, &run, estimate);
    }
    let replay: Option<observations::Estimate> = match run.as_str() {
        "--dynamic" => Some(dynamic::estimate),
        "--damage" => Some(damage::estimate),
        "--combo" => Some(combo::estimate),
        "--shadow" => Some(shadow::estimate),
        _ => None,
    };
    if let Some(estimate) = replay {
        let file = env::args_os().nth(2).map(Into::into);
        let table = facts::verified_table(&Mode::Export(file))?;
        return observations::replay(&table, estimate);
    }
    if run == "--snapshot" { println!("{}", facts::SNAPSHOT); return Ok(()); }
    if run == "--facts" {
        facts::load(Mode::Export(env::args_os().nth(2).map(Into::into)))?;
        return Ok(());
    }
    if run == "--adaptive-replay" { return adaptive::replay(facts::load(Mode::Replay)?.damage); }
    if run == "--motion-replay" { return motion::replay(facts::load(Mode::Replay)?.damage); }
    if run == "--replay" { return tactics::replay(facts::load(Mode::Replay)?); }
    let scoring = env::args().nth(2).as_deref() == Some("--tactics");
    if run == "--build" { println!("{}", tactics::BUILD); return Ok(()); }
    if scoring { assert_eq!(env::args().nth(3).as_deref(), Some(tactics::BUILD)); }
    let listener = TcpListener::bind("127.0.0.1:4101")?;
    let experiment = env::args().nth(5).as_deref() == Some("adaptive");
    let mut version = None;
    let arm = match env::args().nth(4).as_deref() {
        Some("v3") if scoring && experiment => { version = Some(3); None }
        Some("v1") if scoring && !experiment => { version = Some(1); None }
        Some("v2") if scoring => { version = Some(2); None }
        None | Some("") => None,
        Some("now") if scoring => Some(Arm::Now),
        Some("later") if scoring => Some(Arm::Later),
        Some("retreat") if scoring => Some(Arm::Retreat),
        _ => panic!("invalid comparison arm"),
    };
    let scoring = if scoring { Some(facts::load(Mode::Live)?) } else { None };
    let mut plan = Plan { scoring, arm, version, experiment, ..Plan::default() };
    println!("ready {run}");
    for socket in listener.incoming() {
        let stream = socket?;
        let body = http::read(&stream)?;
        let Some((reply, delay)) = std::str::from_utf8(&body).ok().and_then(|s| plan.handle(s, &run)) else {
            eprintln!("invalid request");
            continue;
        };
        if delay == 0 {
            http::reply(stream, reply.as_bytes())?;
        } else {
            thread::spawn(move || {
                thread::sleep(Duration::from_millis(delay));
                if let Err(e) = http::reply(stream, reply.as_bytes()) { eprintln!("reply: {e}"); }
            });
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn request(p: &mut Plan, actor: u32, seq: u32, id: u32, event: &str, expected: &str) {
        let head = format!("[1,\"match\",2,{actor},{seq},{id},6,");
        let (reply, _) = p.handle(&format!("{head}\"{event}\"]"), "match").unwrap();
        assert_eq!(reply, format!("{head}\"{expected}\",150]"));
    }

    #[test]
    fn requires_support_then_control_and_issues_once() {
        let mut p = Plan::default();
        request(&mut p, 2, 1, 1, "ready", "wait");
        request(&mut p, 1, 1, 1, "ready", "wait");
        request(&mut p, 2, 2, 1, "ready", "blink");
        request(&mut p, 1, 2, 1, "check", "wait");
        request(&mut p, 2, 3, 1, "hit", "ack");
        request(&mut p, 1, 3, 1, "check", "follow");
        request(&mut p, 1, 4, 1, "check", "wait");
        request(&mut p, 2, 4, 1, "cancel", "stop");
        request(&mut p, 1, 5, 1, "check", "stop");
        request(&mut p, 2, 5, 1, "hit", "stop");
        request(&mut p, 2, 6, 2, "ready", "wait");
        assert!(p.handle(r#"[1,"match",2,1,6,1,6,"ready"]"#, "match").is_none());
    }

    #[test]
    fn malformed_or_wrong_role_cannot_advance_plan() {
        let mut p = Plan::default();
        for body in [r#"[1,"match",2,1,1,1,6,"hit"]"#, r#"[1,"match",2,2,1,1,7,"ready"]"#,
            r#"[1,"match",2,2,1,1,6,"ready",1]"#, r#"[1,"other",2,2,1,1,6,"ready"]"#,
            r#"[1,"match",3,1,1,1,6,"ready"]"#, r#"[1,"match",2,1,1,2,6,"ready"]"#] {
            assert!(p.handle(body, "match").is_none());
        }
        assert_eq!(p.id, 0);
        request(&mut p, 1, 1, 1, "ready", "wait");
        assert!(p.handle(r#"[1,"match",2,1,1,1,6,"cancel"]"#, "match").is_none());
        assert!(!p.revoked);
    }
}

#[cfg(test)]
mod scoring_tests {
    use super::*;

    fn observed(p: &mut Plan, player: u32, seq: u32, game: u32, cd: u32, intent: &str) {
        let header = format!("[1,\"match\",2,{player},{seq},1,6,");
        let (reply, delay) = p.handle(&format!("{header}\"ready\",{game},{cd}]"), "match").unwrap();
        assert_eq!(reply, format!("{header}\"{intent}\",150]"));
        assert_eq!(delay, 0);
    }

    #[test]
    fn same_plan_changes_with_cooldown() {
        for (cd, action) in [(0, "blink"), (2300, "hold"), (4500, "stop")] {
            let mut p = Plan { scoring: Some(facts::FIXTURE), ..Plan::default() };
            observed(&mut p, 1, 1, 2000, cd, "wait");
            observed(&mut p, 2, 1, 2000, 0, action);
        }
    }

    #[test]
    fn no_stale_support_or_automatic_blink_after_hold() {
        let mut p = Plan { scoring: Some(facts::FIXTURE), ..Plan::default() };
        observed(&mut p, 2, 1, 2000, 0, "wait");
        observed(&mut p, 1, 1, 2010, 0, "wait");
        observed(&mut p, 2, 2, 2001, 0, "wait");
        observed(&mut p, 2, 3, 2511, 0, "wait");
        observed(&mut p, 1, 2, 2600, 2300, "wait");
        observed(&mut p, 2, 4, 2600, 0, "hold");
        observed(&mut p, 1, 3, 3700, 2300, "wait");
        observed(&mut p, 2, 5, 3799, 0, "wait");
        observed(&mut p, 2, 6, 3800, 0, "stop");
        observed(&mut p, 1, 4, 4000, 0, "stop");
    }
}

#[cfg(test)]
mod comparison_tests {
    use super::*;

    #[test]
    fn force_only_after_fresh_opportunity_and_keep_cancellation() {
        for (arm, expected) in [(Arm::Now, "blink"), (Arm::Later, "hold"), (Arm::Retreat, "stop")] {
            let mut p = Plan { arm: Some(arm), scoring: Some(facts::FIXTURE), ..Plan::default() };
            let mut send = |body: &str, action: &str| {
                let (reply, delay) = p.handle(body, "run").unwrap();
                assert!(reply.ends_with(&format!(",\"{action}\",150]")));
                assert_eq!(delay, 0);
            };
            send(r#"[1,"run",2,2,1,1,6,"ready",2000,0]"#, "wait");
            send(r#"[1,"run",2,1,1,1,6,"ready",2000,4500]"#, "wait");
            send(r#"[1,"run",2,2,2,1,6,"ready",2000,0]"#, expected);
            if expected == "hold" {
                send(r#"[1,"run",2,2,3,1,6,"ready",3200,0]"#, "wait");
                send(r#"[1,"run",2,1,2,1,6,"ready",3200,3300]"#, "wait");
                send(r#"[1,"run",2,2,4,1,6,"ready",3200,0]"#, "blink");
            }
            send(r#"[1,"run",2,1,3,1,6,"cancel"]"#, "stop");
            send(r#"[1,"run",2,2,5,1,6,"ready",3300,0]"#, "stop");
        }
    }
}
