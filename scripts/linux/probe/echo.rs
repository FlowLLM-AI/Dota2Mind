//! Local transport probe only. Echo a small HTTP POST body without interpreting it.
use std::io::{self, BufRead, BufReader, Read, Write};
use std::net::{TcpListener, TcpStream};
use std::time::Duration;

fn echo(mut stream: TcpStream) -> io::Result<()> {
    stream.set_read_timeout(Some(Duration::from_secs(2)))?;
    stream.set_write_timeout(Some(Duration::from_secs(2)))?;
    let mut reader = BufReader::new((&stream).take(8192));
    let mut line = String::new();
    reader.read_line(&mut line)?;
    if !line.starts_with("POST / HTTP/1.") {
        return Ok(());
    }
    let mut size = None;
    loop {
        line.clear();
        if reader.read_line(&mut line)? == 0 {
            return Ok(());
        }
        if line == "\r\n" {
            break;
        }
        if let Some((key, value)) = line.split_once(':') {
            if key.eq_ignore_ascii_case("Content-Length") {
                size = value.trim().parse::<usize>().ok();
            }
        }
    }
    let Some(len @ 1..=2048) = size else { return Ok(()) };
    let mut body = vec![0u8; len];
    reader.read_exact(&mut body)?;
    write!(stream, "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {len}\r\nConnection: close\r\n\r\n")?;
    stream.write_all(&body)
}

fn main() -> io::Result<()> {
    let listener = TcpListener::bind("127.0.0.1:4101")?;
    for connection in listener.incoming() {
        if let Err(err) = connection.and_then(echo) {
            eprintln!("probe: {err}");
        }
    }
    Ok(())
}
