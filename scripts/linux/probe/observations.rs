//! Verified snapshots and the same estimator for both local HTTP and offline replay.
use crate::{http, metadata::Metadata, tactics::BUILD};
use std::io::{self, BufRead};

pub type Estimate = fn(&Metadata<'_>, &str) -> Result<String, &'static str>;

pub fn replay(text: &str, estimate: Estimate) -> io::Result<()> {
    let invalid = |reason: &'static str| io::Error::new(io::ErrorKind::InvalidData, reason);
    let db = Metadata::parse(text, BUILD.parse().unwrap()).map_err(invalid)?;
    for line in io::stdin().lock().lines() {
        println!("{}", estimate(&db, &line?).map_err(invalid)?);
    }
    Ok(())
}

// A single listener per isolated match. Only the envelope sees the sequence number.
pub fn serve(text: &str, run: &str, estimate: Estimate) -> io::Result<()> {
    let invalid = || io::Error::new(io::ErrorKind::InvalidData, "invalid probe request");
    let db = Metadata::parse(text, BUILD.parse().unwrap()).map_err(|_| invalid())?;
    let prefix = format!("\"{run} ");
    let mut last = [0usize; 3];
    for incoming in std::net::TcpListener::bind("127.0.0.1:4101")?.incoming() {
        let socket = incoming?;
        let bytes = http::read(&socket)?;
        let line = std::str::from_utf8(&bytes).map_err(|_| invalid())?;
        let payload = line.strip_prefix(&prefix).and_then(|s| s.strip_suffix('"')).ok_or_else(invalid)?;
        let mut fields = payload.splitn(3, ' ');
        let mut num = || fields.next().and_then(|s| s.parse::<usize>().ok()).ok_or_else(invalid);
        let (actor, seq) = (num()?, num()?);
        if !(1..=2).contains(&actor) || seq != last[actor]+1 { return Err(invalid()); }
        let values = fields.next().ok_or_else(invalid)?;
        let result = estimate(&db, &format!("{actor} {values}")).map_err(|_| invalid())?;
        last[actor] = seq;
        let body = format!("{prefix}{actor} {seq} {result}\"");
        http::reply(socket, body.as_bytes())?;
    }
    Ok(())
}
