//! Read a verified numbers.tsv once. Lookups borrow the original text, without I/O.
use std::collections::HashMap;

type Key<'a> = (&'a str, &'a str, &'a str);

pub struct Metadata<'a> {
    pub build: u64,
    pub client: u64,
    pub digest: &'a str,
    fields: HashMap<Key<'a>, Vec<f64>>,
}

impl<'a> Metadata<'a> {
    /// Run verify.py before loading. The header pins the build and identifies the numeric table.
    pub fn parse(text: &'a str, expected_build: u64) -> Result<Self, &'static str> {
        let mut lines = text.lines();
        let header = lines.next().ok_or("missing header")?;
        let columns: Vec<_> = header.split('\t').collect();
        let ["dota2mind-v1", build, client, count, digest] = columns.as_slice() else {
            return Err("unsupported metadata format");
        };
        let build = build.parse().map_err(|_| "invalid build")?;
        let client = client.parse().map_err(|_| "invalid client")?;
        let count: usize = count.parse().map_err(|_| "invalid length")?;
        if build != expected_build || count == 0 || digest.len() != 64
            || !digest.bytes().all(|b| b.is_ascii_hexdigit())
        {
            return Err("unexpected metadata identity");
        }
        let mut fields = HashMap::new();
        for line in lines {
            let mut row = line.split('\t');
            let kind = row.next().ok_or("missing kind")?;
            let name = row.next().ok_or("missing name")?;
            let field = row.next().ok_or("missing field")?;
            let values = row.next().ok_or("missing values")?;
            if !matches!(kind, "hero" | "ability" | "item" | "unit")
                || name.is_empty() || field.is_empty() || row.next().is_some()
            {
                return Err("invalid row");
            }
            let levels = values.split(' ').map(str::parse::<f64>)
                .collect::<Result<Vec<_>, _>>().map_err(|_| "invalid number")?;
            if levels.iter().any(|x| !x.is_finite())
                || fields.insert((kind, name, field), levels).is_some()
            {
                return Err("invalid or duplicate field");
            }
        }
        if fields.len() != count {
            return Err("unexpected field count");
        }
        Ok(Self { build, client, digest, fields })
    }

    /// Raw vector. Callers decide whether an array represents levels or something else.
    pub fn values<'b>(&'b self, kind: &'b str, name: &'b str, field: &'b str) -> Option<&'b [f64]> {
        self.fields.get(&(kind, name, field)).map(Vec::as_slice)
    }

    /// One-based for level-dependent parameters. A scalar is constant at any learned level.
    pub fn at_level(&self, kind: &str, name: &str, field: &str, level: usize) -> Option<f64> {
        let i = level.checked_sub(1)?;
        match self.values(kind, name, field)? {
            [constant] => Some(*constant),
            levels => levels.get(i).copied(),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn example() -> String {
        format!("dota2mind-v1\t123\t42\t2\t{}\nability\tspell\tdamage\t0 20 30\nitem\tblink\trange\t900\n",
                "a".repeat(64))
    }

    #[test]
    fn distinguish_unknown_from_zero() {
        let text = example();
        let db = Metadata::parse(&text, 123).unwrap();
        assert_eq!(db.at_level("ability", "spell", "damage", 1), Some(0.0));
        assert_eq!(db.at_level("ability", "spell", "damage", 2), Some(20.0));
        assert_eq!(db.at_level("ability", "spell", "damage", 4), None);
        assert_eq!(db.at_level("item", "blink", "range", 0), None);
        assert_eq!(db.at_level("item", "blink", "range", 2), Some(900.0));
        assert_eq!(db.values("ability", "blink", "range"), None);
    }

    #[test]
    fn reject_wrong_build_and_corrupt_rows() {
        assert!(Metadata::parse(&example(), 124).is_err());
        for input in [example().replace("900", "NaN"), example().replace("900", ""),
                      example().replace("item\tblink\trange", "ability\tspell\tdamage"),
                      example().replace("\t2\t", "\t3\t")] {
            assert!(Metadata::parse(&input, 123).is_err());
        }
    }
}
