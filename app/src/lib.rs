//! The daily-tracker app: a front end for `dt`. It never touches the vault and holds no
//! business logic; it asks `dt` what to do and shows it (plan §20 rule 5).
//!
//! The views here are the ones the design gallery renders, so the approved renders check
//! the real windows.

pub mod appearance;
pub mod capture;
pub mod checkin;
pub mod clock;
pub mod controller;
pub mod draft;
pub mod dt;
pub mod editor;
pub mod fallback;
pub mod icon;
pub mod idle;
pub mod ipc;
pub mod issue;
pub mod menu;
pub mod settings;
pub mod ui;
pub mod update;
pub mod watch;

/// The ID the desktop entry, the hotkey portal and notifications all use.
pub const APP_ID: &str = "dev.dailytracker.app";
