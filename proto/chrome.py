"""Which way of loading an extension works in which browser, and can a page tell."""
import asyncio, json, tempfile, subprocess
from pathlib import Path
from patchright.async_api import async_playwright
from connectonion.useful_tools.browser_tools.tab_groups import EXTENSION_DIR, EXTENSION_ARG, WORKER
PROBE = """async () => {
  const get = f => { try { return f() } catch (e) { return String(e) } };
  const reach = u => fetch(u).then(r => r.status, e => String(e));
  return {
    window: Object.getOwnPropertyNames(window).sort(), navigator: Object.getOwnPropertyNames(Navigator.prototype).sort(),
    chrome: get(() => Object.keys(window.chrome || {})), runtime: get(() => typeof chrome.runtime),
    webdriver: navigator.webdriver, plugins: [...navigator.plugins].map(p => p.name), ua: navigator.userAgent,
    inner: [innerWidth, innerHeight, outerWidth, outerHeight], dom: document.documentElement.outerHTML.length,
    scripts: performance.getEntriesByType('resource').map(r => r.name),
  } }"""
async def attempt(pw, name, exe, args, unpacked=False):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:
        out = {"case": name}
        try:
            ctx = await pw.chromium.launch_persistent_context(profile, executable_path=exe, headless=False, no_viewport=True, args=args)
        except Exception as e:
            print(json.dumps({**out, "launch": str(e)[:300]})); return None
        page = ctx.pages[0]; await page.goto("https://example.com")
        out["version"] = await page.evaluate("navigator.userAgent.match(/Chrome.[0-9.]+/)[0]")
        out["context.browser"] = ctx.browser is not None
        if unpacked:
            try:
                cdp = await (ctx.browser.new_browser_cdp_session() if ctx.browser else ctx.new_cdp_session(page))
                out["loadUnpacked"] = await cdp.send("Extensions.loadUnpacked", {"path": str(EXTENSION_DIR)})
            except Exception as e: out["loadUnpacked"] = str(e)[:300]
        await asyncio.sleep(3)
        workers = [w for w in ctx.service_workers if w.url.endswith(WORKER)]
        out["worker"] = [w.url for w in workers]
        if workers: out["tabGroups"] = await workers[0].evaluate("typeof chrome.tabGroups")
        probe = await page.evaluate(PROBE)
        if workers:
            ident = workers[0].url.rsplit("/", 1)[0]
            for f in ("co_tab_groups.js", "manifest.json"):
                out["page can fetch " + f] = await page.evaluate("u => fetch(u).then(r => r.status, e => String(e))", f"{ident}/{f}")
        subprocess.run(["import", "-window", "root", f"shots/browser-{name}.png"])
        print(json.dumps(out)); await ctx.close(); return probe
async def main():
    async with async_playwright() as pw:
        base = ["--disable-dev-shm-usage", "--enable-unsafe-swiftshader"]
        cr = pw.chromium.executable_path; ch = "/opt/google/chrome/chrome"
        without = await attempt(pw, "chromium-plain", cr, base)
        with_ = await attempt(pw, "chromium-flag", cr, base + [EXTENSION_ARG])
        print("page-visible differences:", {k: (without[k], with_[k]) for k in without if without[k] != with_[k]})
        await attempt(pw, "chrome-plain", ch, base)
        await attempt(pw, "chrome-flag", ch, base + [EXTENSION_ARG])
        await attempt(pw, "chrome-feature", ch, base + [EXTENSION_ARG, "--disable-features=DisableLoadExtensionCommandLineSwitch"])
        await attempt(pw, "chrome-unpacked", ch, base + ["--enable-unsafe-extension-debugging"], unpacked=True)
asyncio.run(main())
