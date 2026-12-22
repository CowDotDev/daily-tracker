//! How long since the last keyboard or pointer input, for "skip when idle" (plan §9.1).
//! `None` means it cannot be told here, and the rule is then off.
//!
//! The macOS and Windows code has never been compiled or run.

pub use platform::Idle;

#[cfg(target_os = "linux")]
mod platform {
    use std::sync::{Arc, Mutex};
    use std::time::{Duration, Instant};

    use wayland_client::globals::{GlobalListContents, registry_queue_init};
    use wayland_client::protocol::{wl_registry, wl_seat};
    use wayland_client::{Connection, Dispatch, QueueHandle, delegate_noop};
    use wayland_protocols::ext::idle_notify::v1::client::ext_idle_notification_v1::{self, ExtIdleNotificationV1};
    use wayland_protocols::ext::idle_notify::v1::client::ext_idle_notifier_v1::ExtIdleNotifierV1;

    /// The compositor says "idle" after this long without input.
    const AFTER: Duration = Duration::from_secs(30);

    #[derive(Default)]
    struct Seen {
        supported: bool,
        since: Option<Instant>,
    }

    /// Wayland sends events and cannot be asked, so a thread keeps listening.
    #[derive(Clone)]
    pub struct Idle(Arc<Mutex<Seen>>);

    struct Listener(Arc<Mutex<Seen>>);

    impl Dispatch<ExtIdleNotificationV1, ()> for Listener {
        fn event(
            state: &mut Self,
            _: &ExtIdleNotificationV1,
            event: ext_idle_notification_v1::Event,
            _: &(),
            _: &Connection,
            _: &QueueHandle<Self>,
        ) {
            let Ok(mut seen) = state.0.lock() else { return };
            match event {
                ext_idle_notification_v1::Event::Idled => seen.since = Instant::now().checked_sub(AFTER),
                ext_idle_notification_v1::Event::Resumed => seen.since = None,
                _ => {}
            }
        }
    }

    impl Dispatch<wl_registry::WlRegistry, GlobalListContents> for Listener {
        fn event(
            _: &mut Self,
            _: &wl_registry::WlRegistry,
            _: wl_registry::Event,
            _: &GlobalListContents,
            _: &Connection,
            _: &QueueHandle<Self>,
        ) {
        }
    }

    delegate_noop!(Listener: ignore wl_seat::WlSeat);
    delegate_noop!(Listener: ExtIdleNotifierV1);

    fn listen(seen: Arc<Mutex<Seen>>) -> Result<(), Box<dyn std::error::Error>> {
        let connection = Connection::connect_to_env()?;
        let (globals, mut queue) = registry_queue_init::<Listener>(&connection)?;
        let handle = queue.handle();
        // Version 2 has the input-only notification, which ignores idle inhibitors and
        // so matches macOS and Windows.
        let notifier: ExtIdleNotifierV1 = globals.bind(&handle, 2..=2, ())?;
        let seat: wl_seat::WlSeat = globals.bind(&handle, 1..=1, ())?;
        notifier.get_input_idle_notification(AFTER.as_millis() as u32, &seat, &handle, ());
        if let Ok(mut state) = seen.lock() {
            state.supported = true;
        }
        let mut listener = Listener(seen);
        loop {
            queue.blocking_dispatch(&mut listener)?;
        }
    }

    impl Idle {
        pub fn start() -> Self {
            let seen = Arc::new(Mutex::new(Seen::default()));
            let shared = seen.clone();
            std::thread::spawn(move || {
                if listen(shared.clone()).is_err()
                    && let Ok(mut state) = shared.lock()
                {
                    state.supported = false;
                }
            });
            Idle(seen)
        }

        pub fn seconds(&self) -> Option<f64> {
            let seen = self.0.lock().ok()?;
            seen.supported.then(|| seen.since.map_or(0.0, |since| since.elapsed().as_secs_f64()))
        }
    }
}

#[cfg(target_os = "macos")]
mod platform {
    #[link(name = "CoreGraphics", kind = "framework")]
    unsafe extern "C" {
        fn CGEventSourceSecondsSinceLastEventType(state: i32, event: u32) -> f64;
    }

    #[derive(Clone)]
    pub struct Idle;

    impl Idle {
        pub fn start() -> Self {
            Idle
        }

        pub fn seconds(&self) -> Option<f64> {
            // The combined session state, and any input event.
            Some(unsafe { CGEventSourceSecondsSinceLastEventType(0, u32::MAX) })
        }
    }
}

#[cfg(windows)]
mod platform {
    #[repr(C)]
    struct LastInputInfo {
        size: u32,
        time: u32,
    }

    #[link(name = "user32")]
    unsafe extern "system" {
        fn GetLastInputInfo(info: *mut LastInputInfo) -> i32;
    }

    #[link(name = "kernel32")]
    unsafe extern "system" {
        fn GetTickCount() -> u32;
    }

    #[derive(Clone)]
    pub struct Idle;

    impl Idle {
        pub fn start() -> Self {
            Idle
        }

        pub fn seconds(&self) -> Option<f64> {
            let mut info = LastInputInfo { size: size_of::<LastInputInfo>() as u32, time: 0 };
            if unsafe { GetLastInputInfo(&mut info) } == 0 {
                return None;
            }
            Some(f64::from(unsafe { GetTickCount() }.wrapping_sub(info.time)) / 1000.0)
        }
    }
}
