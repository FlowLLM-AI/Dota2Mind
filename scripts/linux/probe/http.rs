//! Bounded HTTP/1.x POST transport for isolated loopback probes.
use std::io::{self, BufRead, BufReader, Read, Write};
use std::net::TcpStream;
use std::time::Duration;

pub fn read(stream: &TcpStream) -> io::Result<Vec<u8>> {
    let invalid = || io::Error::new(io::ErrorKind::InvalidData, "invalid POST");
    stream.set_read_timeout(Some(Duration::from_secs(2)))?;
    stream.set_write_timeout(Some(Duration::from_secs(2)))?;
    let mut reader = BufReader::new(stream.take(8192));
    let mut line = String::new();
    reader.read_line(&mut line)?;
    if !line.starts_with("POST / HTTP/1.") {
        return Err(invalid());
    }
    let mut size = None;
    loop {
        line.clear();
        if reader.read_line(&mut line)? == 0 {
            return Err(invalid());
        }
        if line == "\r\n" {
            break;
        }
        if let Some((key, value)) = line.split_once(':') {
            if key.eq_ignore_ascii_case("Content-Length") {
                if size.is_some() {
                    return Err(invalid());
                }
                size = Some(value.trim().parse::<usize>().map_err(|_| invalid())?);
            }
        }
    }
    let Some(len @ 1..=2048) = size else { return Err(invalid()) };
    let mut body = vec![0u8; len];
    reader.read_exact(&mut body)?;
    Ok(body)
}

pub fn reply(mut stream: TcpStream, body: &[u8]) -> io::Result<()> {
    let len = body.len();
    write!(stream, "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {len}\r\nConnection: close\r\n\r\n")?;
    stream.write_all(body)
}
