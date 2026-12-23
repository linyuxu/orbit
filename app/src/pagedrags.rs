//! Drags that start in the page (a row of the Files or Notes tree, a tab, a note) are the page's: WebKit's own drag and
//! drop, its dragover and drop events. wry takes every drag that comes over the webview for the shell's file drop
//! (Tauri's handler says yes to all), so a drag inside the page reached nothing in the app (in a browser it worked):
//! the tree's rows could not be moved. Here each drag goes by where it came from: from this app (draggingSource is
//! set), to WKWebView's methods; from another app (Finder: no source), to wry's, for the real paths (main.rs drag_drop).

use std::sync::OnceLock;

use objc2::runtime::{AnyClass, AnyObject, Bool, Imp, Sel};

/// Each method's two implementations: wry's (files from elsewhere), WebKit's (the page's own).
static IMPS: OnceLock<Vec<(Imp, Imp)>> = OnceLock::new();
const SELS: [&str; 4] = ["draggingEntered:", "draggingUpdated:", "performDragOperation:", "draggingExited:"];

fn pick(i: usize, info: *mut AnyObject) -> Imp {
    let (wry, web) = IMPS.get().expect("installed")[i];
    let source: *mut AnyObject = if info.is_null() { std::ptr::null_mut() } else { unsafe { objc2::msg_send![info, draggingSource] } };
    if source.is_null() { wry } else { web }
}

type OpFn = unsafe extern "C-unwind" fn(*mut AnyObject, Sel, *mut AnyObject) -> usize;
type BoolFn = unsafe extern "C-unwind" fn(*mut AnyObject, Sel, *mut AnyObject) -> Bool;
type VoidFn = unsafe extern "C-unwind" fn(*mut AnyObject, Sel, *mut AnyObject);

unsafe extern "C-unwind" fn entered(this: *mut AnyObject, cmd: Sel, info: *mut AnyObject) -> usize {
    unsafe { std::mem::transmute::<Imp, OpFn>(pick(0, info))(this, cmd, info) }
}
unsafe extern "C-unwind" fn updated(this: *mut AnyObject, cmd: Sel, info: *mut AnyObject) -> usize {
    unsafe { std::mem::transmute::<Imp, OpFn>(pick(1, info))(this, cmd, info) }
}
unsafe extern "C-unwind" fn perform(this: *mut AnyObject, cmd: Sel, info: *mut AnyObject) -> Bool {
    unsafe { std::mem::transmute::<Imp, BoolFn>(pick(2, info))(this, cmd, info) }
}
unsafe extern "C-unwind" fn exited(this: *mut AnyObject, cmd: Sel, info: *mut AnyObject) {
    unsafe { std::mem::transmute::<Imp, VoidFn>(pick(3, info))(this, cmd, info) }
}

/// Once a webview is made (wry's class exists then). Nothing happens if a class or a method is not there.
pub fn install() {
    if IMPS.get().is_some() { return; }
    let (Some(wry), Some(web)) = (AnyClass::get(c"WryWebView"), AnyClass::get(c"WKWebView")) else { return };
    let ours: [Imp; 4] = unsafe {
        [std::mem::transmute::<OpFn, Imp>(entered), std::mem::transmute::<OpFn, Imp>(updated),
         std::mem::transmute::<BoolFn, Imp>(perform), std::mem::transmute::<VoidFn, Imp>(exited)]
    };
    let mut pairs = Vec::new();
    let mut methods = Vec::new();
    for name in SELS {
        let sel = Sel::register(&std::ffi::CString::new(name).unwrap());
        let (Some(mw), Some(mk)) = (wry.instance_method(sel), web.instance_method(sel)) else { return };
        if mw.implementation() as usize == mk.implementation() as usize { return; }  // (wry has none of its own: nothing to route)
        pairs.push((mw.implementation(), mk.implementation()));
        methods.push(mw);
    }
    if IMPS.set(pairs).is_err() { return; }
    for (m, imp) in methods.into_iter().zip(ours) { unsafe { m.set_implementation(imp); } }
}
