#!/usr/bin/env python3
"""Headless Chromium end-to-end smoke of the LetterBench Font proof with the
seeded adopted order face. Screenshots are evidence; no font bytes are modified."""
import sys, os
sys.path.insert(0, '/opt/pointwise-env/site-packages')
from playwright.sync_api import sync_playwright

PID = open('/workspace/work/out/app-pid.txt').read().strip()
SHOT = '/workspace/work/out/evidence/04-LetterBench工作台留痕'
os.makedirs(SHOT, exist_ok=True)

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True, args=['--no-sandbox', '--disable-dev-shm-usage'])
    page = browser.new_page(viewport={'width': 1680, 'height': 1050})
    errors = []
    page.on('console', lambda m: errors.append('CONSOLE.' + m.type + ': ' + m.text) if m.type == 'error' else None)
    page.on('pageerror', lambda e: errors.append('PAGEERROR: ' + str(e)))
    page.add_init_script(f"localStorage.setItem('letterbench.project','{PID}');")
    page.goto('http://127.0.0.1:20630/', wait_until='networkidle')
    page.wait_for_timeout(1200)
    page.click('button[data-tab="proof"]')
    page.wait_for_function(
        "() => document.querySelector('#sample-preview') && document.querySelector('#sample-preview').textContent.includes('retained TTF')",
        timeout=20000)
    page.wait_for_timeout(1200)
    preview1 = page.text_content('#sample-preview')
    face_opts = page.eval_on_selector_all('#glyph option', "els => els.map(e => e.value + ':' + e.textContent)")
    face_title = page.text_content('#face')
    print('face select value:', page.eval_on_selector('#face', 'e=>e.value'))
    print('face title:', face_title)
    print('glyph options:', face_opts)
    print('preview:', preview1)

    def render(cp, w, name):
        page.select_option('#glyph', str(cp))
        page.eval_on_selector('#weight', "el => { el.value = String(%d); el.dispatchEvent(new Event('input', {bubbles:true})); }" % w)
        page.wait_for_timeout(2200)
        stats = page.evaluate("""() => {
            const c = document.querySelector('#font-native');
            const x = c.getContext('2d');
            const d = x.getImageData(0,0,c.width,c.height).data;
            let dark = 0;
            for (let i=0;i<d.length;i+=4){ if (d[i]<120 && d[i+1]<120 && d[i+2]<120) dark++; }
            return {dark_ink_pixels: dark, preview: document.querySelector('#sample-preview').textContent,
                    weight_shown: document.querySelector('#weight-display').textContent};
        }""")
        page.screenshot(path=os.path.join(SHOT, name), full_page=True)
        print(name, stats)
        return stats

    s_e104 = render(57604, 425, 'browser-fontproof-E104-w425.png')
    page.click('#read-weight')
    try:
        page.wait_for_function("() => document.querySelector('#render-detail') && document.querySelector('#render-detail').textContent.includes('raster_components')", timeout=20000)
    except Exception as exc:
        print('inspect wait issue:', exc)
    page.wait_for_timeout(1000)
    detail = page.text_content('#render-detail')
    page.screenshot(path=os.path.join(SHOT, 'browser-fontproof-E104-inspect.png'), full_page=True)
    print('inspect detail (first 600):', detail[:600])
    s_e103 = render(57603, 100, 'browser-fontproof-E103-w100.png')
    s_e101 = render(57601, 1000, 'browser-fontproof-E101-w1000.png')
    # exercise the received-font dropdown (machine-66 receipt attached)
    recv_opts = page.eval_on_selector_all('#received option', "els => els.map(e => e.value + ':' + e.textContent)")
    print('received options:', recv_opts)
    page.select_option('#received', recv_opts[2].split(':')[0] if len(recv_opts) > 2 else recv_opts[1].split(':')[0])
    page.wait_for_timeout(2500)
    page.screenshot(path=os.path.join(SHOT, 'browser-fontproof-received-machine66.png'), full_page=True)
    print('preview after receipt select:', page.text_content('#sample-preview'))
    print('console/page errors:', errors if errors else 'none')
    browser.close()
    ok = s_e104['dark_ink_pixels'] > 1000 and s_e103['dark_ink_pixels'] > 1000 and s_e101['dark_ink_pixels'] > 500 and not any('PAGEERROR' in e for e in errors)
    print('BROWSER_SMOKE', 'PASS' if ok else 'CHECK')
