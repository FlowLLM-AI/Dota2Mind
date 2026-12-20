//! Standalone smoke test for the same metadata reader used from Rust.
mod metadata;

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let args: Vec<_> = std::env::args().collect();
    let [_, path, build, kind, name, field, level] = args.as_slice() else {
        return Err("usage: query numbers.tsv BUILD KIND NAME FIELD LEVEL".into());
    };
    let text = std::fs::read_to_string(path)?;
    let db = metadata::Metadata::parse(&text, build.parse()?)?;
    eprintln!("build={} client={} sha256={}", db.build, db.client, db.digest);
    match db.at_level(kind, name, field, level.parse()?) {
        Some(value) => println!("{value}"),
        None => return Err("unknown or inapplicable field/level".into()),
    }
    Ok(())
}
