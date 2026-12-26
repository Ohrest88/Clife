#!/usr/bin/env python3
"""Puts the compiled engine, the worker and the page together into one file: life-web.html

    rustup target add wasm32-unknown-unknown
    cargo build --release && python3 build.py
"""
import base64, pathlib
here = pathlib.Path(__file__).parent
wasm = (here / 'target/wasm32-unknown-unknown/release/life_web.wasm').read_bytes()
page = (here / 'page.html').read_text()
for mark, text in (('@@WORKER@@', (here / 'worker.js').read_text()), ('@@WASM@@', base64.b64encode(wasm).decode())):
    assert page.count(mark) == 1
    page = page.replace(mark, text)
(here / 'life-web.html').write_text(page)
print('life-web.html', len(page) // 1000, 'kB')
