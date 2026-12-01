//! A site beside (web/src/nativeweb.js): a webview of its own, a child of the page's window, laid over the place the
//! page keeps for it. A frame shows only a site that allows being framed (X-Frame-Options, frame-ancestors: Google,
//! many sign-in pages); a webview of its own shows any, signed in as the app's store has it (the page's store too).
//!
//! The page asks through its bridge (http://orbit-shell.invalid/browser-<what>?win=&id=&…, main.rs shell_request):
//!   open    url x y w h   the site there: made, or moved and shown (another url: it goes there)
//!   bounds  x y w h       moved and shown (its place moved: a resize, the panel's width, the zoom)
//!   hide                  out of sight (another tab, the panel put away, a menu or a dialog over it)
//!   close                 gone (its tab closed)
//!   nav     op            back · forward · reload · stop
//!   go      url           there (an address typed on its bar)
//!   zoom    z             its zoom (open takes z too): the site's own times the page's, kept by the page per host
//!   focus                 the keyboard into the site (⌘⇧O to it, a click on its tab)
//!   page                  the keyboard back to the page (no id: it focused something of its own, a dialog opened)
//! A site hidden gives the keyboard back to the page too: a hidden webview keeps it otherwise (a dialog over it would
//! not get its keys).
//! x y w h are the page's CSS px in its viewport, which are the window's logical points. The page is told where the
//! site went, its title and when it loads: window.deskBrowser({id, url, title, loading}). A link that would open a
//! window opens in the same webview.
//! The site sees Safari's user agent (this Mac's Safari version): WKWebView's own lacks "Version/… Safari/…", and some
//! sites (Google's sign-in) refuse what looks like an app's embedded webview.
//! Orbit's keys in the site (web/src/framekeys.js, as in a frame) come back to the page: the script asks to open
//! http://orbit-shell.invalid/browser-key?combo=… (a window: no load in the site stops), denied here, and the page
//! runs the key as from beside (window.deskSiteKey(id, combo, {text, url, title}: ⌘L's)). The keyboard stays in the site (⌘− ⌘= zoom it) unless
//! the key moves it (⌘W, ⌘P: the page asks for it, `page`).

use std::collections::HashMap;
use std::sync::Mutex;

/// Each site's WKWebView (its pointer, as a number), by its webview's label: which one has the keyboard is asked of
/// the window (focused_site).
static VIEWS: Mutex<Option<HashMap<String, usize>>> = Mutex::new(None);

/// The site of window `win` that has the keyboard (its id), if one does: the window's first responder is its WKWebView
/// or inside it. A key the site's page did not take reaches the app's menu (its document still loading: framekeys.js
/// not in it yet; a site that runs no script) and goes to the page as from the site (main.rs route). Main thread.
pub fn focused_site(app: &AppHandle, win: &str) -> Option<String> {
    let views: Vec<(String, usize)> = VIEWS.lock().ok()?.as_ref()?.iter()
        .filter(|(l, _)| l.starts_with(&format!("{win}-site-"))).map(|(l, p)| (l.clone(), *p)).collect();
    if views.is_empty() {
        return None;
    }
    let ns = app.get_window(win)?.ns_window().ok()? as *mut objc2::runtime::AnyObject;
    unsafe {
        let mut r: *mut objc2::runtime::AnyObject = objc2::msg_send![ns, firstResponder];
        while !r.is_null() {
            if let Some((l, _)) = views.iter().find(|(_, p)| *p == r as usize) {
                return Some(l[win.len() + 6..].to_string());
            }
            let view: bool = objc2::msg_send![r, respondsToSelector: objc2::sel!(superview)];
            if !view {
                break;
            }
            r = objc2::msg_send![r, superview];
        }
    }
    None
}

use tauri::webview::{NewWindowResponse, PageLoadEvent, WebviewBuilder};
use tauri::{AppHandle, LogicalPosition, LogicalSize, Manager, Url, WebviewUrl};

fn label(win: &str, id: &str) -> String {
    let id: String = id.chars().filter(|c| c.is_ascii_alphanumeric() || *c == '-' || *c == '_').take(48).collect();
    format!("{win}-site-{id}")
}

fn num(q: &HashMap<String, String>, k: &str) -> f64 {
    q.get(k).and_then(|v| v.parse::<f64>().ok()).filter(|v| v.is_finite()).unwrap_or(0.0).max(0.0)
}

fn js(s: &str) -> String {
    serde_json::to_string(s).unwrap_or_else(|_| "\"\"".into())
}

/// Tell the page about its site: what changed, as the fields of the object deskBrowser gets.
fn tell(app: &AppHandle, win: &str, id: &str, fields: &str) {
    if let Some(w) = app.get_webview(win) {
        let _ = w.eval(format!("window.deskBrowser && window.deskBrowser({{id: {}, {fields}}})", js(id)));
    }
}

/// $ORBIT_BROWSER_LOG: what the page asked and what the webviews did, on stderr (a check from a terminal).
fn log(what: &str) {
    if std::env::var_os("ORBIT_BROWSER_LOG").is_some() {
        eprintln!("browser: {what}");
    }
}

/// Safari's user agent, its version this Mac's Safari's (read once).
fn safari_ua() -> &'static str {
    static UA: std::sync::OnceLock<String> = std::sync::OnceLock::new();
    UA.get_or_init(|| {
        let v = std::process::Command::new("/usr/bin/defaults")
            .args(["read", "/Applications/Safari.app/Contents/Info", "CFBundleShortVersionString"])
            .output().ok().filter(|o| o.status.success())
            .map(|o| String::from_utf8_lossy(&o.stdout).trim().to_string())
            .filter(|v| !v.is_empty() && v.chars().all(|c| c.is_ascii_digit() || c == '.'))
            .unwrap_or_else(|| "18.0".into());
        format!("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/{v} Safari/605.1.15")
    })
}

fn zoom(q: &HashMap<String, String>) -> Option<f64> {
    q.get("z").and_then(|v| v.parse::<f64>().ok()).filter(|z| z.is_finite() && (0.25..=5.0).contains(z))
}

fn web_url(s: &str) -> Option<Url> {
    Url::parse(s).ok().filter(|u| u.scheme() == "http" || u.scheme() == "https")
}

pub fn request(app: &AppHandle, win: &str, what: &str, q: &HashMap<String, String>) {
    let page = || {
        if let Some(p) = app.get_webview(win) {
            let _ = p.set_focus();
        }
    };
    if what == "page" {
        log("page");
        return page();
    }
    let id = q.get("id").cloned().unwrap_or_default();
    if id.is_empty() {
        return;
    }
    let lbl = label(win, &id);
    let (x, y, w, h) = (num(q, "x"), num(q, "y"), num(q, "w").max(1.0), num(q, "h").max(1.0));
    let have = app.get_webview(&lbl);
    log(&format!("{what} {lbl} x={x} y={y} w={w} h={h} have={}", have.is_some()));
    if what == "open" && have.is_none() {
        log(&format!("ua {}", safari_ua()));
    }
    match what {
        "open" => {
            let Some(url) = q.get("url").and_then(|u| web_url(u)) else { return };
            if let Some(v) = have {
                if v.url().map(|u| u != url).unwrap_or(true) && q.get("go").map(|g| g == "1").unwrap_or(false) {
                    let _ = v.navigate(url);
                }
                let _ = v.set_position(LogicalPosition::new(x, y));
                let _ = v.set_size(LogicalSize::new(w, h));
                let _ = v.show();
                return;
            }
            let Some(window) = app.get_window(win) else { return };
            let (a1, a2, a3, w1, w2, w3, i1, i2, i3) = (app.clone(), app.clone(), app.clone(), win.to_string(), win.to_string(),
                                                        win.to_string(), id.clone(), id.clone(), id.clone());
            let nav_lbl = lbl.clone();
            let builder = WebviewBuilder::new(&lbl, WebviewUrl::External(url))
                .user_agent(safari_ua())
                .initialization_script(format!("window.__ORBIT_SITE__ = true;\n{}", include_str!("../../web/src/framekeys.js")))
                .on_page_load(move |v, p| {
                    let loading = matches!(p.event(), PageLoadEvent::Started);
                    let u = v.url().map(|u| u.to_string()).unwrap_or_default();
                    log(&format!("page {} loading={loading} {u}", v.label()));
                    tell(&a1, &w1, &i1, &format!("url: {}, loading: {loading}", js(&u)));
                })
                .on_document_title_changed(move |_, title| { log(&format!("title {title}")); tell(&a2, &w2, &i2, &format!("title: {}", js(&title))) })
                .on_new_window(move |url, _| {  // (a link to a new window: this webview goes there)
                    if url.host_str() == Some("orbit-shell.invalid") {  // (one of Orbit's keys: the page runs it)
                        if url.path() == "/browser-key" {
                            let combo = url.query_pairs().find(|(k, _)| k == "combo").map(|(_, v)| v.to_string()).unwrap_or_default();
                            // (what goes with it: ⌘L's selection, the page's address and title)
                            let more: serde_json::Map<String, serde_json::Value> = url.query_pairs().filter(|(k, _)| k != "combo")
                                .map(|(k, v)| (k.to_string(), serde_json::Value::String(v.to_string()))).collect();
                            log(&format!("key {combo}"));
                            if let Some(p) = a3.get_webview(&w3) {  // (the keyboard stays: the page takes it if the key moves it)
                                let more = serde_json::to_string(&more).unwrap_or_else(|_| "{}".into());
                                let _ = p.eval(format!("window.deskSiteKey && deskSiteKey({}, {}, {more})", js(&i3), js(&combo)));
                            }
                        }
                        return NewWindowResponse::Deny;
                    }
                    if let Some(v) = a3.get_webview(&nav_lbl) {
                        if web_url(url.as_str()).is_some() {
                            let _ = v.navigate(url.clone());
                            tell(&a3, &w3, &i3, &format!("url: {}, loading: true", js(url.as_str())));
                        }
                    }
                    NewWindowResponse::Deny
                });
            match window.add_child(builder, LogicalPosition::new(x, y), LogicalSize::new(w, h)) {
                Ok(v) => {
                    log("made");
                    let l = lbl.clone();
                    let _ = v.with_webview(move |pv| {
                        if let Ok(mut m) = VIEWS.lock() {
                            m.get_or_insert_with(HashMap::new).insert(l, pv.inner() as usize);
                        }
                    });
                    if let Some(z) = zoom(q) {
                        let _ = v.set_zoom(z);
                    }
                }
                Err(e) => {
                    log(&format!("add_child failed: {e}"));
                    tell(app, win, &id, &format!("error: {}", js(&e.to_string())));
                }
            }
        }
        "bounds" => {
            if let Some(v) = have {
                let _ = v.set_position(LogicalPosition::new(x, y));
                let _ = v.set_size(LogicalSize::new(w, h));
                let _ = v.show();
            }
        }
        "hide" => {
            if let Some(v) = have {
                let _ = v.hide();
                page();
            }
        }
        "go" => {
            if let (Some(v), Some(u)) = (have, q.get("url").and_then(|u| web_url(u))) {
                let _ = v.navigate(u);
            }
        }
        "zoom" => {
            if let (Some(v), Some(z)) = (have, zoom(q)) {
                let _ = v.set_zoom(z);
            }
        }
        "focus" => {
            if let Some(v) = have {
                let _ = v.set_focus();
            }
        }
        "close" => {
            if let Ok(mut m) = VIEWS.lock() {
                if let Some(m) = m.as_mut() {
                    m.remove(&lbl);
                }
            }
            if let Some(v) = have {
                let _ = v.close();
            }
        }
        "nav" => {
            let Some(v) = have else { return };
            match q.get("op").map(String::as_str) {
                Some("back") => { let _ = v.eval("history.back()"); }
                Some("forward") => { let _ = v.eval("history.forward()"); }
                Some("reload") => { let _ = v.reload(); }
                Some("stop") => { let _ = v.eval("window.stop()"); }
                _ => {}
            }
        }
        _ => {}
    }
}
