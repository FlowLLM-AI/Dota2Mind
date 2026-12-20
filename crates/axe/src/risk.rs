//! Compare holding ground with disengaging, using only visible information.
//! The grid is a sensitivity test, not a calibrated probability of dying.
use super::combat;
use std::sync::mpsc::{self, Receiver, SyncSender};
use std::thread::{self, JoinHandle};

pub const MAX_THREADS: u32 = 8;
pub const CASES: u32 = 16 * 16 * 8 * 8;

#[derive(Clone, Copy, Debug)]
pub struct Threat {
    pub hp: u32,
    pub max_hp: u32,
    pub armor10: i32,
    pub distance: u32,
    pub dps: u32,
    pub focus: u32,
    pub recent_loss: u32,
    pub enemies: u32,
    pub allies: u32,
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Risk {
    pub hold: u32,
    pub leave: u32,
}

// Each cell varies the reaction delay, pursuit speed, focus and burst damage.
// Count cases ending below a 20% reserve. Keep the same cell for both actions.
fn simulate(t: Threat, first: u32, end: u32) -> Risk {
    let physical = |raw: u32| combat::physical(raw as f64, t.armor10 as f64 / 10., 0.);
    let focused = physical(t.focus);
    let other = physical(t.dps - t.focus);
    let reserve = t.hp as f64 - 0.20 * t.max_hp as f64;
    let gap = t.distance.saturating_sub(350) as f64;
    let incoming = (t.recent_loss as f64 - focused).max(0.);
    let mut result = Risk::default();
    for i in first..end {
        let delay = 0.15 + (i & 15) as f64 * 0.05;
        let speed = 200. + ((i >> 4) & 15) as f64 * 20.;
        let pressure = (1. + ((i >> 8) & 7) as f64) / 8.;
        let burst = ((i >> 11) & 7) as f64 / 7.;
        let exposure = (3.0 - gap / speed).max(0.);
        let pursuit = (delay + (speed - 250.).max(0.) / 150.).min(3.);
        let share = pressure / (1. + t.allies as f64 * 0.4);
        let rate = focused + other * share;
        let shock = burst * (incoming + 0.08 * t.max_hp as f64 * t.enemies.min(3) as f64);
        let stay = rate * exposure + shock;
        let leave = rate * exposure.min(pursuit) + shock * (0.5 + 0.5 * delay);
        result.hold += u32::from(stay >= reserve);
        result.leave += u32::from(leave >= reserve);
    }
    result
}

// The caller computes shard zero. No per-observation spawning, work stealing,
// unbounded queues or floating point reductions across workers.
type Worker = (SyncSender<Threat>, Receiver<Risk>, JoinHandle<()>);
pub struct Pool(Vec<Worker>);

impl Pool {
    pub fn new(threads: u32) -> Self {
        assert!((1..=MAX_THREADS).contains(&threads));
        let mut workers = Vec::new();
        for shard in 1..threads {
            let (send, jobs) = mpsc::sync_channel(1);
            let (done, results) = mpsc::sync_channel(1);
            let worker = thread::spawn(move || {
                for t in jobs {
                    let risk = simulate(t, CASES * shard / threads, CASES * (shard + 1) / threads);
                    if done.send(risk).is_err() {
                        break;
                    }
                }
            });
            workers.push((send, results, worker));
        }
        Pool(workers)
    }

    pub fn threads(&self) -> u32 {
        self.0.len() as u32 + 1
    }

    pub fn evaluate(&mut self, t: Threat) -> Risk {
        for (send, _, _) in &self.0 {
            send.send(t).expect("risk worker unavailable");
        }
        let mut total = simulate(t, 0, CASES / self.threads());
        for (_, results, _) in &self.0 {
            let partial = results.recv().expect("risk worker failed");
            total.hold += partial.hold;
            total.leave += partial.leave;
        }
        total
    }
}

impl Drop for Pool {
    fn drop(&mut self) {
        for (send, results, worker) in self.0.drain(..) {
            drop((send, results));
            let _ = worker.join();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn threat() -> Threat {
        Threat { hp: 620, max_hp: 1000, armor10: 100, distance: 440,
            dps: 350, focus: 90, recent_loss: 125, enemies: 2, allies: 1 }
    }

    #[test]
    fn every_partition_matches_single_thread_including_uneven_thirds() {
        let mut pools: Vec<_> = (1..=MAX_THREADS).map(Pool::new).collect();
        for hp in [990, 750, 620, 440, 200] {
            for distance in [50, 540, 1120] {
                let t = Threat { hp, distance, ..threat() };
                let expected = simulate(t, 0, CASES);
                assert!(expected.leave <= expected.hold && expected.hold <= CASES);
                for pool in &mut pools {
                    assert_eq!(pool.evaluate(t), expected);
                }
            }
        }
    }

    #[test]
    fn armor_and_backup_reduce_the_exposed_cases() {
        let base = simulate(threat(), 0, CASES);
        assert!(base.hold > 0 && base.hold < CASES && base.leave < base.hold);
        for safer in [Threat { armor10: 300, ..threat() }, Threat { allies: 4, ..threat() }] {
            assert!(simulate(safer, 0, CASES).hold < base.hold);
        }
    }
}
