//! Offline scheduling benchmark, deliberately synthetic. No game constants.
use std::sync::mpsc;
use std::thread;
use std::time::Instant;

// One sample, shared by both candidates. Time in ms, damage after mitigation.
fn attack(wait: u32, ally_ready: u32, escape: u32, shield: u32) -> i64 {
    let impact = wait + 300;
    if escape <= impact {
        return -1;
    }
    let damage = 250 + if ally_ready < impact + 2000 { 200 } else { 0 };
    if damage >= 400 + shield { 1 } else { -1 }
}

fn sample(seed: u64, id: usize) -> [i64; 2] {
    // The sample depends only on (seed, id), never on worker assignment.
    let mut z = seed.wrapping_add((id as u64).wrapping_mul(0x9E3779B97F4A7C15));
    z = (z ^ (z >> 30)).wrapping_mul(0xBF58476D1CE4E5B9);
    z = (z ^ (z >> 27)).wrapping_mul(0x94D049BB133111EB);
    z ^= z >> 31;
    let ally = (z as u32 & 0xffff) % 3001;
    let escape = ((z >> 16) as u32 & 0xffff) % 2001;
    let shield = if (z >> 32) & 7 == 0 { 75 } else { 0 };
    [0, 400].map(|wait| attack(wait, ally, escape, shield))
}

fn batch(seed: u64, from: usize, until: usize) -> [i64; 2] {
    let mut total = [0, 0];
    for i in from..until {
        let [now, wait] = sample(seed, i);
        total[0] += now;
        total[1] += wait;
    }
    total
}

// Keep the workers alive between decisions. One outstanding batch per worker.
fn benchmark(n: usize, workers: usize) -> (Vec<[i64; 2]>, Vec<u128>) {
    let (reply, results) = mpsc::channel();
    let mut jobs = Vec::new();
    let mut handles = Vec::new();
    if workers > 1 {
        for w in 0..workers {
            let (send, tasks) = mpsc::sync_channel(1);
            let out = reply.clone();
            handles.push(thread::spawn(move || {
                for seed in tasks {
                    let partial = batch(seed, w * n / workers, (w + 1) * n / workers);
                    out.send(partial).unwrap();
                }
            }));
            jobs.push(send);
        }
    }
    drop(reply);
    let mut scores = Vec::new();
    let mut times = Vec::new();
    for seed in 1..=220 {
        let start = Instant::now();
        let score = if workers == 1 {
            batch(seed, 0, n)
        } else {
            for tx in &jobs {
                tx.send(seed).unwrap();
            }
            let mut sum = [0, 0];
            for _ in &jobs {
                let [now, wait] = results.recv().unwrap();
                sum[0] += now;
                sum[1] += wait;
            }
            sum
        };
        let ns = start.elapsed().as_nanos();
        if seed > 20 {
            scores.push(score);
            times.push(ns);
        }
    }
    drop(jobs);
    for h in handles {
        h.join().unwrap();
    }
    times.sort_unstable();
    (scores, times)
}

fn main() {
    println!("samples threads p50_us p95_us first_score_now first_score_wait");
    for n in [64, 4096, 65536] {
        let mut reference = None;
        for workers in [1, 2, 4, 8] {
            let (scores, times) = benchmark(n, workers);
            assert_eq!(reference.get_or_insert_with(|| scores.clone()), &scores);
            println!("{n} {workers} {:.3} {:.3} {} {}", times[99] as f64 / 1000.0,
                     times[189] as f64 / 1000.0, scores[0][0], scores[0][1]);
        }
    }
}

#[test]
fn boundaries() {
    assert_eq!(attack(0, 2299, 301, 0), 1);
    assert_eq!(attack(0, 2300, 301, 0), -1);
    assert_eq!(attack(0, 100, 300, 0), -1);
    assert_eq!(attack(0, 100, 500, 75), -1);
    assert_eq!(attack(400, 2300, 800, 0), 1);
}
