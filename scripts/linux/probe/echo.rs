//! Local transport probe only. Echo a small HTTP POST body without interpreting it.
mod http;
use std::io;
use std::net::{TcpListener, TcpStream};

fn echo(stream: TcpStream) -> io::Result<()> {
    let body = http::read(&stream)?;
    http::reply(stream, &body)
}

fn main() -> io::Result<()> {
    let listener = TcpListener::bind("127.0.0.1:4101")?;
    for connection in listener.incoming() {
        if let Err(err) = connection.and_then(echo) {
            // The shell readiness check opens a connection without a POST.
            if err.kind() != io::ErrorKind::InvalidData {
                eprintln!("probe: {err}");
            }
        }
    }
    Ok(())
}
