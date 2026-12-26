# The viewer as one web page

`life-web.html` is the whole viewer: the page and the Rust engine, compiled to WebAssembly and stored inside it. Open it in a
browser, also straight from your disk. Nothing is sent anywhere, and closing the tab ends everything.

The engine is the same source as the program's (`../src`, `../gol_engines`). Only a few places differ, all marked
`target_arch = "wasm32"`: a page has one core here, asks JavaScript for the time, and lets the browser encode MP4 files.

| File | What it is |
|---|---|
| `src/lib.rs` | the door into the engine: a request goes in, an answer comes out |
| `worker.js` | runs the engine beside the page, so the buttons keep working |
| `page.html` | the page itself |
| `build.py` | puts all of them into one file |

## Build

    rustup target add wasm32-unknown-unknown
    cargo build --release
    python3 build.py

## Limits

- One core. A web page only gets more from a server that sends special headers.
- 1 or 2 GB for the engine. A page cannot have more than 4 GB in this form.
- MP4 needs a browser with an H.264 encoder, such as Chrome or Edge. GIF works everywhere.
