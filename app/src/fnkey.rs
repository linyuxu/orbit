//! The fn (🌐) key, for the page: a page never sees it (no keydown in a WebView), so a local monitor of AppKit's
//! flagsChanged events (Orbit in front) tells the page in front `orbitFn(true)` as it goes down and `orbitFn(false)` as
//! it comes up; the page makes it a key of its own (dictate.js: "Fn", dictation's or the voice call's). macOS's own use
//! of it (System Settings → Keyboard → Press 🌐 key to) goes on as set: "Do Nothing" leaves it to Orbit.

use std::ptr::NonNull;
use std::sync::atomic::{AtomicBool, Ordering};

use block2::RcBlock;
use objc2::runtime::AnyObject;
use tauri::AppHandle;

const KEY_FN: u16 = 63; // kVK_Function
const FLAG_FN: usize = 1 << 23; // NSEventModifierFlagFunction
const MASK_FLAGS_CHANGED: u64 = 1 << 12; // NSEventMaskFlagsChanged

static DOWN: AtomicBool = AtomicBool::new(false);

pub fn watch(app: AppHandle) {
    let block = RcBlock::new(move |ev: NonNull<AnyObject>| -> *mut AnyObject {
        let e = ev.as_ptr();
        let code: u16 = unsafe { objc2::msg_send![e, keyCode] };
        if code == KEY_FN {
            let flags: usize = unsafe { objc2::msg_send![e, modifierFlags] };
            let down = flags & FLAG_FN != 0;
            if DOWN.swap(down, Ordering::SeqCst) != down {
                if let Some(w) = crate::front(&app) {
                    let _ = w.eval(format!("window.orbitFn && orbitFn({down})"));
                }
            }
        }
        e
    });
    let cls = objc2::class!(NSEvent);
    let _monitor: *mut AnyObject =
        unsafe { objc2::msg_send![cls, addLocalMonitorForEventsMatchingMask: MASK_FLAGS_CHANGED, handler: &*block] };
    std::mem::forget(block); // (the monitor holds it for the app's life)
}
