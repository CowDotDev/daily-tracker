//! Labels for the vault's clock. `dt status` says what time it is there; the app only
//! adds the seconds that have passed since.

use std::time::Instant;

const DAYS: [&str; 7] = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MONTHS: [&str; 12] = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/// A date and time as the vault reads them.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Moment {
    pub year: i32,
    pub month: u32,
    pub day: u32,
    pub hour: u32,
    pub minute: u32,
    pub second: u32,
}

impl Moment {
    /// From `2026-03-09T14:05:00+00:00`; the offset is ignored, the wall time is what shows.
    pub fn parse(text: &str) -> Option<Self> {
        let number = |from: usize, to: usize| text.get(from..to)?.parse::<u32>().ok();
        let found = Moment {
            year: i32::try_from(number(0, 4)?).ok()?,
            month: number(5, 7)?,
            day: number(8, 10)?,
            hour: number(11, 13)?,
            minute: number(14, 16)?,
            second: number(17, 19)?,
        };
        ((1..=12).contains(&found.month) && (1..=31).contains(&found.day) && found.hour < 24).then_some(found)
    }

    fn weekday(self) -> &'static str {
        // Sakamoto's method; 0 is Sunday.
        const OFFSETS: [i32; 12] = [0, 3, 2, 5, 0, 3, 5, 1, 4, 6, 2, 4];
        let year = if self.month < 3 { self.year - 1 } else { self.year };
        let sum = year + year / 4 - year / 100 + year / 400 + OFFSETS[self.month as usize - 1] + self.day as i32;
        DAYS[sum.rem_euclid(7) as usize]
    }

    /// `Mon 9 Mar`
    pub fn day_label(self) -> String {
        format!("{} {} {}", self.weekday(), self.day, MONTHS[self.month as usize - 1])
    }

    /// `14:05`
    pub fn time_label(self) -> String {
        format!("{:02}:{:02}", self.hour, self.minute)
    }

    /// `Mon 9 Mar · 14:05`
    pub fn stamp(self) -> String {
        format!("{} · {}", self.day_label(), self.time_label())
    }

    /// The time `seconds` later, staying within the day; the next poll brings the new date.
    pub fn after(self, seconds: u64) -> Self {
        let total = u64::from(self.hour * 3600 + self.minute * 60 + self.second) + seconds;
        let total = total.min(86_399) as u32;
        Moment { hour: total / 3600, minute: total / 60 % 60, second: total % 60, ..self }
    }
}

/// The last time `dt` reported, and when it did.
#[derive(Clone, Copy, Debug)]
pub struct VaultClock {
    reported: Moment,
    at: Instant,
}

impl VaultClock {
    pub fn new(reported: Moment, at: Instant) -> Self {
        VaultClock { reported, at }
    }

    pub fn now(&self, instant: Instant) -> Moment {
        self.reported.after(instant.saturating_duration_since(self.at).as_secs())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn labels_read_like_the_design() {
        let moment = Moment::parse("2026-03-09T14:05:00+00:00").expect("a time");
        assert_eq!(moment.stamp(), "Mon 9 Mar · 14:05");
        assert_eq!(Moment::parse("2024-02-29T00:00:00").expect("leap day").day_label(), "Thu 29 Feb");
        assert_eq!(Moment::parse("today"), None);
    }

    #[test]
    fn time_moves_on_within_the_day() {
        let moment = Moment::parse("2026-03-09T23:59:30+00:00").expect("a time");
        assert_eq!(moment.after(20).time_label(), "23:59");
        assert_eq!(moment.after(3600).time_label(), "23:59");
    }
}
